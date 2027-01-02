"""Offline replay of the installed trace tools, approvals, timers and private writes."""
import json
import os
import unittest
from unittest.mock import patch

import starter_team
import test_handoffs
from test_multi_skip import Account, SID, uid, ds
from app import bus, jobs, registry, runner, skills, state, trace_chat as tc
import trace_tags


def setUpModule():
    starter_team.use()


class Records(Account):
    def __init__(self):
        super().__init__()
        self.notes = []
        address = dict(street="10 Test St", city="Test", state="FL", zip5="32501")
        self.detail.update(uuid=uid(1), address=address)
        self.detail["owner"].update(first_name="Ana", last_name="Example", address=address, phones=[], total_phones=0)

    def resolve(self, kind, name, *, exact=False):
        if name == self.saved["uuid"]:
            return name
        return super().resolve(kind, name, exact=exact)

    def _get(self, path, params=None, **kw):
        if path.endswith("/message/"):
            return dict(results=self.notes)
        if path.endswith("/addon/"):
            return []
        return json.loads(json.dumps(self.detail))

    def _call(self, method, path, *, body=None, **kwargs):
        if method == "GET":
            return self._get(path)
        if path.endswith("/skip-trace/"):
            return super()._call(method, path, body=body, **kwargs)
        owner = self.detail["owner"]
        if path.endswith("/upsert-phones/"):
            owner["phones"].extend(body["phones"])
            owner["total_phones"] = len(owner["phones"])
        elif path.endswith("/add-phone-tag/"):
            for phone in body:
                p = next(p for p in owner["phones"] if p["number"] == phone["number"])
                p["tags"].extend(phone["tags"])
        elif path.endswith("/add-tags/"):
            self.detail["tags"].append(body["tags"])
        elif path.endswith("/message/"):
            self.notes.append(body)
        else:
            raise AssertionError(path)
        return {}



class Tracing(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, DATASIFT_API_KEY="offline", SKIP_TRACE_OPERATORS="admin",
            SMARTSKIP_KEY="offline", DIRECTSKIP_API_KEY="offline", TRESTLE_API_KEY="offline",
            SMARTSKIP_USD_PER_SEARCH="0.15", DIRECTSKIP_USD_PER_SEARCH="0.15", TRESTLE_USD_PER_PHONE="0.015"))
        self.enterContext(patch.object(bus, "_use_memory", return_value=True))
        self.enterContext(patch.dict(state._mem, clear=True))
        self.api = Records()
        self.api._read_back = lambda *a, **kw: {}
        self.enterContext(patch.object(trace_tags, "TraceAccount", return_value=self.api))
        self.enterContext(patch.object(ds, "Account", wraps=ds.Account))
        ds.Account.return_value = self.api
        self.agent = registry.load_agents()["diggs"]
        self.payload = dict(operator_id="admin", channel_id="room", conversation_id="same", owner=self.agent.name,
                            platform="discord", first_message_id="100", task_id="100")
        self.bare = skills.tools_for(self.agent)
        self.tools = {t.skill: t for t in tc.bind(self.bare, self.payload)}
        self.assertTrue(set(tc.SKILLS) <= self.tools.keys())
        self.params = dict(preset="Pilot", action="run")

    def order(self, name, action="run"):
        args = {**self.params, "action": action}
        tool = self.tools[name]
        self.assertFalse(jobs.is_background_tool(tool, args))
        out, err = skills.run_tool(tool, args)
        self.assertFalse(err, out)
        plan = json.loads(out)
        self.assertIn("confirm_code", plan)
        self.assertNotIn("202555", out)
        self.assertNotIn("Ana", out)
        self.assertNotIn("Test St", out)
        approved = dict(args, confirm=plan["confirm_code"], commit=True)
        self.assertFalse(tool.run(approved)["ok"])
        with ds.Account.approved_plans([ds.plan_digest(plan)]):
            result = tool.run(approved)
        self.assertIn("state", result)
        return result

    def advance(self):
        k, = state.keys(tc.PREFIX)
        with patch("app.trace_chat.time.time", return_value=state.get(k)["next"] + 1):
            tc.tick()
        return state.get(k)["state"]

    def test_native_delivered_code_once(self):
        t = self.tools[tc.NATIVE]
        out, error = skills.run_tool(t, self.params)
        self.assertFalse(error, out)
        plan = json.loads(out)
        jobs.record_preview(self.payload, t.name, self.params, out)
        ask = jobs.ask_approval(self.payload)
        self.assertIn("Expected $0", ask["question"])
        reply = "Yes, code " + plan["confirm_code"]
        self.assertIn(reply, ask["question"])
        with bus.transaction() as tx:
            jobs.delivered(tx, dict(id="100", target_agent=self.agent.name, conversation_id="same",
                payload=self.payload, result=dict(last_post="101", question=jobs.question_for(self.payload))))
        p = dict(self.payload, task_id="102", first_message_id="102", text=reply)
        args = dict(self.params, confirm=plan["confirm_code"], commit=True)
        self.assertFalse(runner._permission(t, args, p, reply, []))
        self.assertFalse(jobs.check_write_approval(p, reply, t.name, args))
        for _ in range(2):
            result, err = runner._run_commit(t, args, p, agent=self.agent)
            self.assertFalse(err, result)
            self.assertEqual(json.loads(result)["state"], "pending")
        self.assertEqual(len(self.api.sent), 1)
        monitor = tc._script(self.agent, tc.NATIVE, "trace_monitor")
        with patch.object(monitor, "poll_native", return_value=dict(complete=False, state="pending", next_check=123)):
            self.assertEqual(self.advance(), "pending")
        self.assertEqual(len(self.api.sent), 1)

    def test_private_combined(self):
        phone = "2025550111"
        smart = tc._script(self.agent, tc.SMART)
        with patch.object(smart, "SmartSkip") as client:
            remote = client.return_value
            remote.submit.side_effect = lambda req, **kw: dict(id=SID, client_reference=req["client_reference"])
            self.assertEqual(self.order(tc.SMART)["state"], "pending")
            ref = remote.submit.call_args.args[0]["client_reference"]
            remote.search.return_value = dict(id=SID, client_reference=ref, status="completed",
                results_deleted=False, outcome="match", results=[dict(name=dict(first="Ana", last="Example"),
                phones=[dict(number=phone)], phone_count=1, relatives=[], associates=[])])
            self.assertEqual(self.advance(), "ready")
            self.assertEqual(remote.submit.call_count, 1)
        direct = tc._script(self.agent, tc.DIRECT)

        def search(req, **kw):
            return dict(status=dict(error=""), result_code=dict(result_code="CI"),
                input=dict(custom_field1=req["client_reference"]),
                contacts=[dict(names=[dict(firstname="Ana", lastname="Example")],
                               phones=[dict(phonenumber=phone)], relatives=[])])
        with patch.object(direct.directskip, "search", side_effect=search):
            self.assertEqual(self.order(tc.DIRECT)["state"], "ready")
        score = tc._script(self.agent, tc.SCORE)
        with patch.object(score.trestle_iq, "score", return_value=dict(activity_score=88, line_type="MOBILE")) as call:
            self.assertEqual(self.order(tc.SCORE)["state"], "pending")
            self.assertEqual(self.advance(), "ready")
            self.assertEqual(call.call_count, 1)
        self.assertFalse(self.api.notes)
        self.assertTrue(self.order(tc.SCORE, "save")["verified"])
        self.assertEqual(len(self.api.notes), 1)
        self.assertEqual(set(self.api.detail["tags"]), {"SmartSkip Skipped", "DirectSkip Skipped", "TrestleIQ Scored"})
        self.assertTrue({"SmartSkip", "DirectSkip", "Dial First"} <= set(self.api.detail["owner"]["phones"][0]["tags"]))
        self.assertNotIn(phone, json.dumps(state.get(state.keys(tc.PREFIX)[0])))

    def test_native_result_tags_after_approval_only(self):
        import throttle
        self.assertEqual(self.order(tc.NATIVE)["state"], "pending")
        phone = "2025550111"
        scope = dict(provider="DataSift", account=throttle.account_id(), property=uid(1), owner=uid(2), activity=uid(500))
        result = dict(complete=True, items=[dict(trace_scope=scope, outcome="hit", numbers=[phone])])
        monitor = tc._script(self.agent, tc.NATIVE, "trace_monitor")
        with patch.object(monitor, "poll_native", return_value=result):
            self.assertEqual(self.advance(), "ready")
        owner = self.api.detail["owner"]
        owner.update(phones=[dict(number=phone, tags=[])], total_phones=1, skiptraced=True)
        self.assertFalse(self.api.detail["tags"])
        with patch.object(tc._script(self.agent, tc.NATIVE), "_completed", return_value="completed"):
            self.assertTrue(self.order(tc.NATIVE, "save")["native_labels_saved"])
        self.assertIn("REISift Skipped", self.api.detail["tags"])
        self.assertEqual(owner["phones"][0]["tags"], ["DataSift"])
        self.assertEqual(len(self.api.sent), 1)

    def test_standalone_scoring_existing_labels_and_no_duplicate_spend(self):
        owner = self.api.detail["owner"]
        owner.update(phones=[dict(number="2025550111", tags=["Dial Second"]),
                             dict(number="2025550112", tags=["SmartSkip"])], total_phones=2)
        score = tc._script(self.agent, tc.SCORE)
        with patch.object(score.trestle_iq, "score", return_value=dict(activity_score=84, line_type="MOBILE")) as call:
            self.assertEqual(self.order(tc.SCORE)["state"], "pending")
            self.assertEqual(self.advance(), "ready")
            self.assertEqual(call.call_count, 1)
            self.assertEqual(call.call_args.args[0], "2025550112")
        self.assertTrue(self.order(tc.SCORE, "save")["verified"])
        self.assertEqual(owner["phones"][0]["tags"], ["Dial Second"])
        self.assertEqual(owner["phones"][1]["tags"], ["SmartSkip", "Dial First"])
        self.assertEqual(self.api.detail["tags"], ["TrestleIQ Scored"])

    def test_changed_rate_or_owner_holds_delayed_scoring(self):
        owner = self.api.detail["owner"]
        owner.update(phones=[dict(number="2025550111", tags=[])], total_phones=1)
        self.order(tc.SCORE)
        score = tc._script(self.agent, tc.SCORE)
        with patch.object(score.trestle_iq, "score") as call:
            with patch.dict(os.environ, TRESTLE_USD_PER_PHONE="0.05"):
                self.assertEqual(self.advance(), "pending")
            owner["uuid"] = uid(4)
            self.assertEqual(self.advance(), "reconcile")
            call.assert_not_called()

    def test_refuse_mixed_approval_and_untyped_code(self):
        for name in (tc.SMART, tc.DIRECT):
            tool = self.tools[name]
            out, err = skills.run_tool(tool, self.params)
            self.assertFalse(err, out)
            jobs.record_preview(self.payload, tool.name, self.params, out)
        self.assertFalse(jobs.ask_approval(self.payload)["ok"])
        p = dict(self.payload, task_id="103", first_message_id="103")
        args = dict(self.params, commit=True, confirm=json.loads(out)["confirm_code"])
        self.assertTrue(jobs.check_write_approval(p, "yes", tool.name, args))
        self.assertFalse(state.keys(tc.PREFIX))

    def test_unauthorized_and_changed_owner(self):
        for override in [dict(operator_id="other"), dict(voice=True), dict(delegated=True), dict(no_lookups=True)]:
            tool = next(t for t in tc.bind(self.bare, {**self.payload, **override}) if t.skill == tc.NATIVE)
            self.assertFalse(tool.run(self.params)["ok"])
        tool = self.tools[tc.NATIVE]
        plan = tool.run(self.params)
        self.api.detail["owner"]["uuid"] = uid(3)
        with ds.Account.approved_plans([ds.plan_digest(plan)]):
            self.assertFalse(tool.run(dict(self.params, commit=True, confirm=plan["confirm_code"]))["ok"])
        self.assertFalse(self.api.sent)


class ChatFlow(unittest.TestCase):
    # Run the actual intake, model loop, approval delivery and second turn.
    setup_replay, send, row, change, claim, handle, say, answer, setUp = (
        getattr(test_handoffs.Handoffs, name)
        for name in ("setup_replay", "send", "row", "change", "claim", "handle", "say", "answer", "setUp")
    )

    def run_chat(self, source):
        from app.channels import Room
        from test_shared_work import use
        from app import config
        self.enterContext(patch.dict(os.environ, SKIP_TRACE_OPERATORS="op", DATASIFT_API_KEY="offline"))
        self.enterContext(patch.object(config, "CHAT_PLATFORM", source))
        api = Records()
        self.enterContext(patch.object(trace_tags, "TraceAccount", return_value=api))
        room = Room("agent", "diggs", ("diggs",))
        self.post.return_value = "201"
        self.send("Diggs, preview a DataSift skip trace for my preset Pilot.",
                  source=source, channel=self.channel, room=room, uid="200")
        tool = "datasift_skip_trace"
        args = dict(action="run", preset="Pilot")
        result = self.answer("diggs", use(tool, **args), use("ask_approval"), "Here is the preview.")
        self.assertFalse(api.sent)
        entry, = [v for k, values in state._mem.items() if k.startswith("write_preview:") for v in values]
        code = entry["confirm_code"]
        self.assertIn(code, result["result"]["text"])
        self.send("Yes, code " + code, source=source, channel=self.channel, room=room, uid="202")
        self.answer("diggs", use(tool, **args, commit=True, confirm=code), "I checked.")
        self.assertEqual(len(api.sent), 1)

    def test_discord(self):
        self.run_chat("discord")

    def test_slack(self):
        self.run_chat("slack")


if __name__ == "__main__":
    unittest.main()
