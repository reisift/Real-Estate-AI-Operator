"""Offline skill execution boundaries and county-scoped SiftMap searches."""
from __future__ import annotations

import dataclasses
import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
with patch("dotenv.load_dotenv", return_value=False):
    import datasift_account as client
    from app import bus, config, datasets, jobs, runner, scope, skills
    from app.registry import load_agents
import starter_team  # noqa: E402

ADDRESS = "17 Sample Shore, Raleigh, NC"
SHIPPED = {"atlas", "diggs", "reed", "roma", "quinn"}


def account_tool(agent):
    """The agent's shared account reader, or None for a chat-only or specialist-only employee."""
    return next((t for t in skills.tools_for(agent) if t.name == "datasift_account"), None)


def setUpModule():
    starter_team.use()


class Access(unittest.TestCase):
    def setUp(self):
        self.agents = load_agents()
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("httpx.Client.send", side_effect=AssertionError("unexpected network")))

    def test_preview_write_skills_stay_on_the_turn_for_every_employee(self):
        write_tools = {
            "records_filter_presets", "siftmap_filter_presets", "account_tags", "account_lists",
            "task_presets", "siftline", "custom_fields", "account_statuses", "sequences",
            "rehab_price_book", "datasift_skip_trace", "smartskip_skip_trace",
            "directskip_skip_trace", "trestleiq_number_score",
        }
        seen = set()
        for agent in self.agents.values():
            for tool in skills.tools_for(agent):
                if tool.name in write_tools:
                    seen.add(tool.name)
                    self.assertTrue(jobs.preview_write_tool(tool), tool.name)
                    self.assertFalse(jobs.is_background_tool(tool, {"action": "tags"}))
                    self.assertFalse(jobs.is_background_tool(tool, {"action": "create", "commit": True}))
                elif tool.name == "datasift_account":
                    self.assertFalse(jobs.preview_write_tool(tool))
                    self.assertFalse(jobs.is_background_tool(tool, {"action": "lists"}))
                elif tool.skill:
                    self.assertFalse(jobs.preview_write_tool(tool), tool.name)
                    self.assertTrue(jobs.is_background_tool(tool, {"address": ADDRESS}))
        self.assertEqual(seen, write_tools)
        quinn = self.agents["quinn"]
        tags = next(t for t in skills.tools_for(quinn) if t.name == "account_tags")
        with self.assertRaisesRegex(ValueError, "direct approval"):
            jobs.scoped_args(tags, {"action": "create", "title": "Review", "commit": True}, delegated=True)
        preview = jobs.scoped_args(tags, {"action": "create", "title": "Review"}, delegated=True)
        self.assertFalse(preview["commit"])
        self.assertNotIn("confirm", preview)

    def test_the_shipped_employees_hold_the_shared_reader(self):
        for name in sorted(SHIPPED):
            with self.subTest(employee=name):
                self.assertIn("datasift-account", self.agents[name].installed_skills())

    def test_an_employee_without_the_shared_reader_is_refused_account_data(self):
        """Every employee that lacks it, plus a stand-in so this always runs something."""
        without = [a for a in self.agents.values() if account_tool(a) is None]
        without.append(dataclasses.replace(self.agents["reed"], name="casey", skills_path=ROOT / "templates" / "none"))
        with patch.object(client.Account, "_call") as wire:
            for agent in without:
                with self.subTest(employee=agent.name):
                    self.assertNotIn("datasift-account", skills.active_skills(agent))
                    worker = {"tool": "datasift_account", "skill": "datasift-account", "args": {"action": "lists"}}
                    out = jobs.run_skill_job(agent, worker)
                    self.assertFalse(out["ok"])
                    self.assertIn("no longer has that skill", out["error"])
                    read = datasets.branch(agent, {"source": "lists", "args": {}}, "Read the account.")
                    self.assertIn("not installed", datasets.read(agent, read["payload"])[0]["error"])
            wire.assert_not_called()

    def test_every_employee_with_the_reader_can_read_and_preview_but_cannot_commit(self):
        with patch.object(client.Account, "_call", return_value={"count": 3}) as wire:
            for agent in self.agents.values():
                tool = account_tool(agent)
                if tool is None:  # refused in the test above
                    continue
                self.assertNotIn("commit", tool.schema["input_schema"]["properties"])
                self.assertTrue(tool.run({"action": "lists"})["ok"])
                wire.reset_mock()
                preview = tool.run({"action": "create-filter-folder", "args": {"title": "Review"}})
                self.assertFalse(preview["result"]["commit"])
                for args in (
                    {"action": "add-note", "commit": True},
                    {"action": "change-status", "confirm": "old-code"},
                    {"action": "api-call", "args": {"method": "POST", "path": "/api/internal/list/"}, "commit": "true"},
                    {"action": "create-filter-folder", "args": '{"title":"Review","commit":true}'},
                    {"action": "map-detail", "args": {"property_id": "3", "detail_opens_per_pull": 999999}},
                ):
                    with self.subTest(employee=agent.name, action=args["action"]):
                        self.assertFalse(tool.run(args)["ok"])
                wire.assert_not_called()

    def test_delegated_reads_cover_filtered_records_but_no_charge_or_write(self):
        # Keep a reviewed allowlist. A new catalog action requires a policy decision.
        reads = {name for name, action in client.ACTIONS.items() if not action["write"]}
        self.assertEqual(jobs._READS, reads | {"help"})
        agent = self.agents["diggs"]
        tool = next(t for t in skills.tools_for(agent) if t.name == "datasift_account")
        args = {"action": "records", "args": {"filters": {"county": "Wake"}, "limit": 20}}
        branch = jobs.branch(agent, tool, args, "List matching records.", delegated=True)
        self.assertTrue(branch["payload"]["safe_retry"])
        self.assertEqual(branch["payload"]["args"], args)

    def test_delegation_validates_recipient_required_inputs_and_no_circular_calls(self):
        agent = self.agents["atlas"]
        pending = []
        delegate = skills.delegate_tool(agent, pending, ancestors=["quinn"])
        ask = {"teammate": "roma", "tool": "real_estate_comping", "inputs": {"address": ADDRESS},
               "request": "Check comps.", "expected": "ARV"}
        for change in (
            {"teammate": "atlas"}, {"teammate": "quinn"}, {"teammate": "diggs"}, {"inputs": {}},
            {"tool": "datasift_account", "inputs": {"action": "map-detail", "args": {"property_id": 3}}},
            {"tool": "datasift_account", "inputs": {"action": "api-call", "args": {"method": "POST"}}},
            {"tool": "datasift_account", "inputs": {"action": "add-note", "commit": True}},
            {"inputs": {"address": ADDRESS, "commit_map": True}},
        ):
            with self.subTest(change=change):
                _, error = skills.run_tool(delegate, ask | change)
                self.assertTrue(error)
                self.assertEqual(pending, [])
        delegate.run(ask)
        delegate.run(ask)
        self.assertEqual(len(pending), 1)
        with patch.multiple(config, MEMORY_BUS=True, MAX_HOPS=1), patch.multiple(bus, _mem_tasks=[], _mem_events=[]):
            with bus.transaction() as tx:
                parent = tx.insert("atlas", "operator_message", {"ancestors": ["quinn"]}, "discord", hop=1)
                with self.assertRaisesRegex(ValueError, "Circular"):
                    bus.insert_child(tx, parent, jobs.analysis("quinn", "Read", {}, "Facts"))
                with self.assertRaisesRegex(RuntimeError, "MAX_HOPS"):
                    bus.insert_child(tx, parent, pending[0])

    def test_worker_rechecks_installs_and_blocks_hidden_writes_and_charges(self):
        target = self.agents["roma"]
        tool = next(t for t in skills.tools_for(target) if t.name == "real_estate_comping")
        args = dict(address=ADDRESS, post_note=True, commit_note=True)
        payload = dict(tool=tool.name, skill=tool.skill, owner="atlas", operator_id="op",
                       delegated=True, args=args, approvals=["post_note", "commit_map"])
        with patch.object(skills, "tools_for", return_value=[]):
            self.assertFalse(jobs.run_skill_job(target, payload)["ok"])
        script = skills._load_module(target.skills_dir / tool.skill / "scripts" / "comps.py")

        def attempt_details(address, *, post_note, commit_note, commit_map):
            self.assertFalse(post_note or commit_note or commit_map)
            # An internal neighbor open with commit=True must still hit the client-side budget.
            return script.Account().map_detail(72, commit=True)

        with patch.object(script, "run_safely", side_effect=attempt_details) as run, \
                patch.object(script.Account, "_call") as wire:
            self.assertFalse(jobs.run_skill_job(target, payload)["ok"])
            self.assertFalse(jobs.run_skill_job(target, payload | {"args": args | {"commit_map": True}})["ok"])
            run.assert_called_once()
            wire.assert_not_called()

    def test_direct_approval_is_bound_to_one_address_skill_and_turn(self):
        target = self.agents["roma"]
        tool = next(t for t in skills.tools_for(target) if t.name == "rehab_estimator")
        values = dict(address=ADDRESS, post_note=True, commit_note=True, commit_map=True)
        request = f"Run rehab for {ADDRESS}. I approve property usage. Post the report to the message board."
        payload = dict(operator_id="op", text=request)
        self.assertCountEqual(jobs.approvals(payload, values, tool.name), ["post_note", "commit_map"])
        self.assertFalse(jobs.approvals(payload, values, "real_estate_comping"))
        for modification in ({"text": "yes"}, {"text": f"Do not {request}"}, {"text": f"What if we {request}"},
                             {"text": request.replace("Raleigh", "Durham")}, {"text": f"Run comps too. {request}"},
                             {"text": request.replace("17 Sample", "71 Sample")}, {"rerun": True},
                             {"handed_off_by": "atlas"}, {"delegated": True}, {"internal": True}, {"operator_id": ""}):
            self.assertFalse(jobs.approvals(payload | modification, values, tool.name))
        given = values.copy()
        heard = f"Run rehab on {ADDRESS}. Don't spend credits or post a note."
        self.assertTrue(runner._permission(tool, given, dict(operator_id="op", text=heard), heard, ""))
        self.assertFalse(given["post_note"] or given["commit_note"])
        job = jobs.branch(target, tool, values, request, operator=payload)
        script = skills._load_module(target.skills_dir / tool.skill / "scripts" / "rehab.py")
        findings = {"ok": True, "board_note": "Generated only.", "capex": {"roof": "unknown"},
                    "rehab_plan": "Medium", "interior_plus_capex_add_on": 41000,
                    "recommended_buffered": 43000, "note_write": {"commit": True}}
        with patch.object(script, "run_safely", return_value=findings) as run:
            direct = job["payload"] | {"operator_id": "op", "owner": "roma"}
            changed = direct | {"args": values | {"address": "71 Sample Shore, Raleigh, NC"}}
            self.assertFalse(jobs.run_skill_job(target, changed)["ok"])
            run.assert_not_called()
            result = jobs.run_skill_job(target, direct)
        self.assertTrue(run.call_args.kwargs["commit_note"])
        self.assertTrue(result["facts"]["posted_to_message_board"])
        self.assertEqual(result["facts"]["findings"]["interior_plus_capex_add_on"], 41000)
        self.assertEqual(result["facts"]["findings"]["capex"], {"roof": "unknown"})

    def test_metered_allowance_is_isolated_across_concurrent_assignments(self):
        barrier = threading.Barrier(2, timeout=3)

        def run(limit):
            account = client.Account()
            account._call = Mock(return_value={})
            with account.detail_budget(limit):
                barrier.wait()
                for number in range(1, limit + 1):
                    self.assertTrue(account.map_detail(number, commit=True)["commit"])
                with self.assertRaisesRegex(client.CRMError, "usage"):
                    account.map_detail(99, commit=True)
            return account._call.call_count

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(list(pool.map(run, [0, 2])), [0, 4])

    def test_unpersisted_pull_cannot_be_charged_again_by_correction_or_rerun(self):
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        args = {"action": "map-detail", "args": {"property_id": 72}}
        direct = "Open the SiftMap details."
        self.assertFalse(runner._permission(tool, args, {}, direct, ""))
        for data, text in (({"rerun": True}, direct), ({"correction": True}, "Use Wake instead."),
                           ({}, "Search SiftMap, don't spend credits."), ({}, "Free lookups only.")):
            with self.subTest(text=text):
                self.assertIn("No detail opened", runner._permission(tool, args, data, text, ""))
                self.assertFalse(runner._permission(tool, {"action": "map-search"}, data, text, ""))

    def test_neighborhood_picker_requires_complete_saved_inputs_and_names(self):
        offered = {"typed": ["Oak"], "neighborhoods": ["Oakwood East", "Oakwood South"]}
        query = {"ask": {"county": "Wake", "state": "NC", "neighborhood": "Oak"}, "filters": {"beds_min": 3}}

        def picker(args, result=offered):
            return jobs.neighborhood_pick({
                "payload": {"tool": "datasift_account", "args": {"action": "map-search", "args": args}},
                "result": {"evidence": {"ok": True, "facts": {"result": result}}},
            })

        valid = json.dumps({"query": json.dumps(query)})
        self.assertEqual(picker(valid)["args"]["query"], {"county": "Wake", "state": "NC", "filters": {"beds_min": 3}})
        for args in (None, "[", [], {}, {"query": "{"}, {"query": []}, {"query": {"filters": 1}}):
            self.assertIsNone(picker(args))
        for result in ({"total": 80}, {"typed": 1}, {"neighborhoods": [None]}, {"neighborhoods": "Oak"}):
            self.assertIsNone(picker(valid, offered | result))

    def test_missing_input_followups_and_weak_confirmation(self):
        prior = "Operator: Run Doors to Deal.\nYou: Which county?"
        self.assertTrue(runner.skill_was_requested("Wake County", "doors-to-deal", prior=prior))
        self.assertTrue(runner.skill_was_requested("Wake", "doors-to-deal", prior=prior))
        self.assertFalse(runner.skill_was_requested("yes", "doors-to-deal", prior=prior))
        self.assertFalse(runner.skill_was_requested("no", "doors-to-deal", prior=prior))
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        prior = "Operator: Search SiftMap for Oakwood.\nYou: Which county and state?"
        self.assertFalse(runner._voice_held(tool, "Wake, NC", prior, {"action": "map-search"}))
        self.assertTrue(runner._voice_held(tool, "Wake, NC", prior, {"action": "map-detail"}))
        self.assertFalse(runner.skill_was_requested("don't run comps", "real-estate-comping"))
        self.assertFalse(runner.skill_was_requested("yes", "real-estate-comping",
                         prior="Operator: Run comps on 17 Sample\nYou: Want to hear the assumptions?"))

    def test_voice_neighborhood_search_does_not_require_the_product_name(self):
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        prior = "Operator: Find properties in the Oakwood neighborhood.\nYou: Which county and state?"
        for heard, context in (
            ("Search the Oakwood neighborhood in Wake County, NC.", ""),
            ("Find properties in the Oakwood neighborhood in Wake County, NC.", ""),
            ("Search the Oakwood neighborhood without spending credits.", ""),
            ("Which neighborhoods match Oakwood?", ""),
            ("Search SiftMap Pro Advanced Geography for Oakwood in Wake County.", ""),
            ("Wake, NC", prior),
        ):
            with self.subTest(heard=heard):
                self.assertFalse(scope.question(heard, context))
                self.assertFalse(runner._permission(tool, {"action": "map-search"}, {"voice": True}, heard, context))
                for action in ("map-detail", "map-autocomplete"):
                    self.assertTrue(runner._permission(tool, {"action": action}, {"voice": True}, heard, context))
        pick = {"map_selection": {"query": {"neighborhood": "Oakwood East"}}}
        self.assertTrue(runner._permission(tool, {"action": "map-detail"}, pick, "Oakwood East", ""))
        for heard in ("What do you think of the Oakwood neighborhood?", "Don't search the Oakwood neighborhood.",
                      "How do I search a neighborhood?"):
            self.assertTrue(runner._voice_held(tool, heard, "", {"action": "map-search"}))

    def test_owner_can_open_price_history_but_delegated_and_private_cannot(self):
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        args = {"action": "map-detail", "args": {"property_id": [72, 73]}}
        open_ask = "Open all of those and look at the price history."
        managed = {"objective": {"required_data": ["siftmap"]}}
        self.assertFalse(runner._permission(tool, args, managed, open_ask, "", managed=True))
        prior = "Operator: Open all 168 and read the price history.\nYou: That will use property usage. Continue?"
        self.assertFalse(runner._permission(tool, args, managed, "That's fine. You can continue.", prior, managed=True))
        self.assertFalse(runner._permission(
            tool, args, managed,
            "You should be allowed to read those and give me that analysis.", "", managed=True,
        ))
        self.assertTrue(runner._permission(
            tool, args, managed, "How much will that cost?", prior, managed=True,
        ))
        self.assertTrue(runner._permission(
            tool, args, managed, "Check our account.", "", managed=True,
        ))
        self.assertTrue(runner._permission(
            tool, args, {"kind": "read_objective", "read_only": True}, open_ask, "",
        ))
        self.assertTrue(runner._permission(tool, args, {"delegated": True}, open_ask, ""))
        branch = jobs.branch(self.agents["atlas"], tool, args, open_ask, delegated=False)
        self.assertFalse(branch["payload"]["delegated"])
        self.assertFalse(branch["payload"]["safe_retry"])
        with self.assertRaisesRegex(ValueError, "unmetered"):
            jobs.branch(self.agents["atlas"], tool, args, open_ask, delegated=True)

    def test_skill_failures_are_explicit_and_exception_bodies_stay_private(self):
        tool = skills.Tool("example", "offline", {}, Mock(side_effect=RuntimeError("private provider body")))
        output, is_error = skills.run_tool(tool, {})
        self.assertTrue(is_error)
        self.assertNotIn("private provider body", output)
        for result in ({"ok": False}, {"exit_code": 4}, {"found": False}):
            tool.run = Mock(return_value=result)
            self.assertTrue(skills.run_tool(tool, {})[1])

    def test_county_then_autocomplete_then_only_the_exact_sold_properties_name(self):
        account = client.Account()
        account._finder_get = Mock(side_effect=lambda path, params: (
            {"items": [{"name": "Wake", "code": "37183"}]} if path.endswith("/counties/")
            else {"items": [{"name": name} for name in ("Oakwood South", "Oakwood East", "Lake Bend")]}
        ))
        account._call = Mock(return_value={"total_results": 15, "results": []})
        for query in ({"neighborhood": "Oakwood"}, {"filters": {"neighborhoods": '["Oakwood East"]'}},
                      {"county": "Wake", "state": "NC", "addresses": [{"type": "state", "search": "NC"}],
                       "filters": {"neighborhood": "Lake"}}):
            with self.assertRaisesRegex(client.CRMError, "county"):
                account.map_search(query)
        account._finder_get.assert_not_called()
        base = {"county": "Wake", "state": "NC", "sold_within_months": 6, "zip": "27601"}
        choices = account.map_search(base | {"neighborhood": "Oakw"})
        self.assertEqual(choices["neighborhoods"], ["Oakwood South", "Oakwood East"])
        self.assertEqual(account._finder_get.call_args.args[1], {"fips": "37183"})
        with self.assertRaisesRegex(client.CRMError, "No neighborhood"):
            account.map_search(base | {"neighborhood": "No such match"})
        account._call.assert_not_called()
        query = base | {"neighborhood": "oakwood east, NC"}
        actual = account.map_search(query)
        self.assertEqual(query["neighborhood"], "oakwood east, NC")
        self.assertEqual(actual["total"], 15)
        body = account._call.call_args.kwargs["body"]
        self.assertEqual(body["addresses"], [{"type": "county", "search": "Wake", "state": "NC"}])
        self.assertEqual(json.loads(body["filters"]["neighborhoods"]), ["Oakwood East"])
        self.assertEqual(body["filters"]["neighborhoods_mode"], "include")
        self.assertIn("extra_last_sale_date_min", body["filters"])
        self.assertIn("27601", body["filters"]["zip_codes"])

    def test_preview_write_approval_and_write_journal(self):
        from app import state
        quinn = self.agents["quinn"]
        tags = next(t for t in skills.tools_for(quinn) if t.name == "account_tags")
        with patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""), patch.dict(state._mem, {}, clear=True):
            # Preview-only instruction denies commit=True directly and in managed=True batches.
            heard = "Only preview creating a tag named Example Tag. Do not save anything."
            p1 = {"operator_id": "op", "conversation_id": "c1", "task_id": "t1", "text": heard}
            args = {"action": "create", "title": "Example Tag", "commit": True}
            self.assertTrue(runner._permission(tags, dict(args), p1, heard, ""))
            self.assertTrue(runner._permission(tags, dict(args), p1, heard, "", managed=True))
            # Record a two-item preview on turn 1.
            jobs.record_preview(p1, "account_tags", {"action": "create-folder", "title": "F1"},
                                json.dumps({"ok": True, "result": {"commit": False, "risk": "write"}}))
            jobs.record_preview(p1, "account_tags", {"action": "create", "title": "T1"},
                                json.dumps({"ok": True, "result": {"commit": False, "risk": "write"}}))
            # Same turn cannot commit; unrelated reply or changed args cannot commit.
            self.assertTrue(jobs.check_write_approval(p1, "yes", "account_tags", {"action": "create", "title": "T1", "commit": True}))
            p2 = {"operator_id": "op", "conversation_id": "c1", "task_id": "t2", "text": "yes, create them"}
            # A yes with no question behind it is not a yes to these.
            for title, action in (("F1", "create-folder"), ("T1", "create")):
                self.assertTrue(jobs.check_write_approval(p2, "yes, create them", "account_tags", {"action": action, "title": title, "commit": True}))
            p2.update(task_id="t2b", answering=asked(p1))
            self.assertTrue(jobs.check_write_approval(p2, "what time is it", "account_tags", {"action": "create", "title": "T1", "commit": True}))
            self.assertTrue(jobs.check_write_approval(p2, "yes", "account_tags", {"action": "create", "title": "T2", "commit": True}))
            # Later turn affirmative approves both unchanged items, then consuming blocks reuse.
            self.assertEqual(jobs.check_write_approval(p2, "yes, create them", "account_tags", {"action": "create-folder", "title": "F1", "commit": True}), "")
            self.assertEqual(jobs.check_write_approval(p2, "yes, create them", "account_tags", {"action": "create", "title": "T1", "commit": True}), "")
            # The journal lives on the preview: in flight, then done, and a finished result is reused.
            t1 = {"action": "create", "title": "T1", "commit": True}
            self.assertEqual(jobs.reserve_write(p2, "account_tags", t1)["status"], "reserved")
            self.assertEqual(jobs.reserve_write(p2, "account_tags", t1)["status"], "in_flight")
            jobs.finish_write(p2, "account_tags", t1, '{"ok":true}', False)
            p3 = {"operator_id": "op", "conversation_id": "c1", "task_id": "t3", "text": "yes"}
            self.assertEqual(jobs.reserve_write(p3, "account_tags", t1), {
                "status": "done", "out": '{"ok":true}', "is_error": False,
                "op": jobs.reserve_write(p3, "account_tags", t1)["op"]})


def asked(payload):
    """These tests record a preview with no turn behind it. This is the message that turn would have posted."""
    from app import state
    items = state.get(jobs._preview_scope(payload))
    state.put(jobs._preview_scope(payload), [{**i, "shown": True} for i in items])
    jobs.ask_approval(payload)
    return {**jobs.question_for(payload), "agent": ""}


class WriteApprovalGate(unittest.TestCase):
    """R03–R05 through runner._permission and runner._run_commit with a counting mock tool."""

    def setUp(self):
        from app import state
        self.state = state
        self.tags = next(t for t in skills.tools_for(load_agents()["quinn"]) if t.name == "account_tags")
        self.commits: list[dict] = []
        self.fail_after_accept = False
        patches = [patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""),
                   patch.dict(state._mem, {}, clear=True),
                   patch.object(skills, "run_tool", self._fake_tool),
                   patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                   patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def _fake_tool(self, tool, inp, attachments=None):
        if inp.get("commit"):
            self.commits.append(dict(inp))
            if self.fail_after_accept:
                raise RuntimeError("worker lost after the CRM accepted")
            return json.dumps({"ok": True, "created": inp.get("title")}), False
        return json.dumps({"ok": True, "result": {"commit": False, "risk": "write"}}), False

    def _payload(self, turn, text):
        return {"operator_id": "op", "conversation_id": "c9", "task_id": turn, "text": text}

    def preview(self, turn, *titles):
        for title in titles:
            args = {"action": "create-folder", "title": title}
            out, _ = skills.run_tool(self.tags, args)
            jobs.record_preview(self._payload(turn, "preview"), "account_tags", args, out)
        self.question = asked(self._payload(turn, "preview"))

    def commit(self, turn, heard, title):
        payload = {**self._payload(turn, heard), "answering": self.question}
        args = {"action": "create-folder", "title": title, "commit": True}
        denied = runner._permission(self.tags, dict(args), payload, heard, "")
        if denied:
            return denied
        return runner._run_commit(self.tags, dict(args), payload)

    def test_refusals_questions_and_same_turn_never_write(self):
        self.preview("t1", "Alpha")
        for turn, reply in (("t2", "Do not create it."), ("t3", "No, do not commit."), ("t4", "Can we create it later?"),
                            ("t5", "Maybe create it if the count looks right"), ("t6", "Hold off on that, wait")):
            self.assertIsInstance(self.commit(turn, reply, "Alpha"), str, reply)
        self.assertEqual(self.commits, [])
        self.assertIsInstance(self.commit("t1", "yes", "Alpha"), str)
        self.assertEqual(self.commits, [])
        out, is_error = self.commit("t7", "Yes, create it.", "Alpha")
        self.assertFalse(is_error)
        self.assertEqual([c["title"] for c in self.commits], ["Alpha"])

    def test_an_approval_stays_on_the_account_it_was_shown_for(self):
        with patch.dict("os.environ", {"DATASIFT_API_KEY": "synthetic-account-a"}) as account:
            self.preview("t1", "Alpha")
            account["DATASIFT_API_KEY"] = "synthetic-account-b"
            out, is_error = self.commit("t2", "Yes, create it.", "Alpha")
            self.assertTrue(is_error)
            self.assertIn("account changed", out)
            self.assertEqual(self.commits, [])
            self.preview("t3", "Alpha")
            self.assertFalse(self.commit("t4", "Yes, create it.", "Alpha")[1])
            self.assertNotIn("synthetic-account", json.dumps(self.state._mem, default=str))
        self.assertEqual([c["title"] for c in self.commits], ["Alpha"])

    def test_approval_binds_to_the_displayed_plan_and_named_items(self):
        self.preview("t1", "Alpha")
        self.preview("t2", "Bravo")
        reply = "Yes, create only Bravo"
        self.assertIsInstance(self.commit("t3", reply, "Alpha"), str)
        self.assertFalse(self.commit("t3", reply, "Bravo")[1])
        self.assertEqual([c["title"] for c in self.commits], ["Bravo"])
        # One plan with two actions, approved as a whole.
        self.preview("t4", "Charlie", "Delta")
        for title in ("Charlie", "Delta"):
            self.assertFalse(self.commit("t5", "yes, create both", title)[1])
        # One plan, narrowed to one item.
        self.preview("t6", "Echo", "Foxtrot")
        self.assertIsInstance(self.commit("t7", "yes, just Foxtrot", "Echo"), str)
        self.assertFalse(self.commit("t7", "yes, just Foxtrot", "Foxtrot")[1])
        self.assertEqual([c["title"] for c in self.commits], ["Bravo", "Charlie", "Delta", "Foxtrot"])

    def test_interrupted_write_never_repeats_under_a_new_task_or_race(self):
        self.preview("t1", "Alpha")
        self.fail_after_accept = True
        with self.assertRaises(RuntimeError):
            self.commit("t2", "yes", "Alpha")
        self.fail_after_accept = False
        out, is_error = self.commit("t3", "yes", "Alpha")
        self.assertTrue(is_error)
        self.assertIn("has not finished", out)
        self.assertEqual(len(self.commits), 1)
        # Two claimants race for the same approved item; one reservation wins.
        self.preview("t4", "Bravo")
        args = {"action": "create-folder", "title": "Bravo", "commit": True}
        gate = threading.Barrier(2)
        results = []

        def claim(turn):
            gate.wait()
            results.append(jobs.reserve_write(self._payload(turn, "yes"), "account_tags", args)["status"])

        workers = [threading.Thread(target=claim, args=(t,)) for t in ("t5", "t6")]
        for w in workers:
            w.start()
        for w in workers:
            w.join()
        self.assertEqual(sorted(results), ["in_flight", "reserved"])
        # A finished write is reused by the next turn, not repeated.
        self.preview("t7", "Charlie")
        self.assertFalse(self.commit("t8", "yes", "Charlie")[1])
        self.assertFalse(self.commit("t9", "yes", "Charlie")[1])
        self.assertEqual([c["title"] for c in self.commits], ["Alpha", "Charlie"])

    def test_exact_tag_matching_and_blocked_preset_plan(self):
        import importlib.util
        acct = client.Account()
        acct._cache["tag"] = [
            {"uuid": "11111111-1111-1111-1111-111111111111", "title": "Returned Mail Follow Up"},
            {"uuid": "22222222-2222-2222-2222-222222222222", "title": "Do Not Market - Retired"},
        ]
        # Interactive fuzzy resolve still works; exact=True and filter _ids_for_titles refuse near matches.
        self.assertEqual(acct.resolve("tag", "Returned Mail"), "11111111-1111-1111-1111-111111111111")
        with self.assertRaises(client.CRMError):
            acct.resolve("tag", "Returned Mail", exact=True)
        with self.assertRaises(client.CRMError):
            acct._ids_for_titles({"must_not": {"any_tags": ["Do Not Market"]}})

        spec = importlib.util.spec_from_file_location(
            "test_rp_mod", ROOT / "Skills" / "operations" / "records-filter-presets" / "scripts" / "records_presets.py"
        )
        rp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rp)

        class BlockedAcct:
            def __init__(self):
                self.writes = []
            def filter_folders(self): return []
            def filter_presets(self, folder=""): return []
            def lists(self): return []
            def _filtered(self, must): return must, {}
            def _search(self, ready): raise TimeoutError("count timed out")
            def run(self, action, args, commit=False, confirm=""):
                self.writes.append(action)
                return {"commit": commit}

        ba = BlockedAcct()
        with self.assertRaisesRegex(ValueError, "Has Phone"):
            rp._dispatch(ba, "apply", {"folder": "New Folder", "presets": [{"title": "Has Phone", "must": {"phone": 1}}]},
                         commit=True, confirm="")
        self.assertEqual(ba.writes, [])

    def test_partial_preset_apply_reports_what_landed_and_retry_creates_only_missing(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "test_rp_partial", ROOT / "Skills" / "operations" / "records-filter-presets" / "scripts" / "records_presets.py"
        )
        rp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rp)
        lib = rp._library()

        class FlakyAcct:
            def __init__(self):
                self.folders, self.presets, self.writes, self.fail = [], [], [], {}
            def filter_folders(self): return [{"title": f} for f in self.folders]
            def filter_presets(self, folder=""): return [{"title": p, "uuid": p} for p in self.presets]
            def lists(self): return []
            def _filtered(self, must): return must, {}
            def _search(self, ready): return 5, None
            def run(self, action, args, commit=False, confirm=""):
                if args.get("title") in self.fail:
                    raise self.fail[args["title"]]
                self.writes.append((action, args.get("title")))
                (self.folders if action == "create-filter-folder" else self.presets).append(args["title"])
                return {"commit": commit, "ok": True}

        plan = {"action": "apply", "commit": True, "folder": "New Folder", "presets": [
            {"title": "No Phone", "must": {"phone": 0}}, {"title": "Has Phone", "must": {"phone": 1}},
            {"title": "Two Phones", "must": {"phone": 2}}]}
        acct = FlakyAcct()
        acct.fail = {"Has Phone": lib.CRMError("save failed")}
        with patch.object(rp, "_load_env"), patch.object(lib, "Account", return_value=acct):
            out = rp.run(dict(plan))
            self.assertFalse(out["ok"])
            self.assertEqual(out["partial"]["folder"], "New Folder")
            self.assertTrue(out["partial"]["folder_created"])
            self.assertEqual(out["partial"]["created"], ["No Phone"])
            self.assertEqual(out["partial"]["failed"], "Has Phone")
            self.assertEqual(out["partial"]["reason"], "save failed")
            self.assertEqual(out["partial"]["not_attempted"], ["Two Phones"])
            acct.fail = {"Two Phones": TimeoutError("read timed out")}
            out = rp.run(dict(plan))
            self.assertEqual(out["partial"]["uncertain"], "Two Phones")
            self.assertFalse(out["partial"]["folder_created"])
            acct.fail = {}
            out = rp.run(dict(plan))
            self.assertTrue(out["ok"])
        self.assertEqual(acct.writes, [("create-filter-folder", "New Folder"), ("create-filter-preset", "No Phone"),
                                       ("create-filter-preset", "Has Phone"), ("create-filter-preset", "Two Phones")])

    def test_client_wrapped_timeout_stays_uncertain_and_rejection_stays_failed(self):
        """S11: the real client wraps transport failures in CRMError; the outcome must survive the wrap."""
        import importlib.util
        import io
        import urllib.error
        spec = importlib.util.spec_from_file_location(
            "test_rp_s11", ROOT / "Skills" / "operations" / "records-filter-presets" / "scripts" / "records_presets.py"
        )
        rp = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(rp)
        lib = rp._library()

        def transport_error(kind):
            def urlopen(req, timeout=None):
                if kind == "timeout":
                    raise urllib.error.URLError(TimeoutError("timed out"))
                if kind == "reset":
                    raise ConnectionResetError("connection reset")
                if kind == "502":
                    raise urllib.error.HTTPError(req.full_url, 502, "Bad Gateway", {}, io.BytesIO(b"bad gateway"))
                raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(b'{"title":["exists"]}'))
            return urlopen

        def wrapped(kind, method="POST"):
            acct = lib.Account()
            with patch.object(lib, "get_headers", return_value={}), patch.object(acct, "_throttle"), \
                    patch.object(lib.DEFAULT_RATE_BUDGET, "record"), patch("time.sleep"), \
                    patch("urllib.request.urlopen", transport_error(kind)):
                try:
                    acct._call(method, "/api/internal/filter-preset/", body={"title": "Has Phone"})
                except lib.CRMError as exc:
                    return exc
            self.fail("expected an error")

        for kind in ("timeout", "reset", "502"):
            exc = wrapped(kind)
            self.assertIsInstance(exc, lib.WriteUncertain, kind)
            self.assertIn("may have gone through", str(exc))
        self.assertNotIsInstance(wrapped("400"), lib.WriteUncertain)
        self.assertNotIsInstance(wrapped("timeout", method="GET"), lib.WriteUncertain)

        class Acct:
            def __init__(self):
                self.folders, self.presets, self.fail = [], [], {}
            def filter_folders(self): return [{"title": f} for f in self.folders]
            def filter_presets(self, folder=""): return [{"title": p, "uuid": p} for p in self.presets]
            def lists(self): return []
            def _filtered(self, must): return must, {}
            def _search(self, ready): return 5, None
            def run(self, action, args, commit=False, confirm=""):
                if args.get("title") in self.fail:
                    error, landed = self.fail.pop(args["title"])
                    if landed:
                        self.presets.append(args["title"])
                    raise error
                (self.folders if action == "create-filter-folder" else self.presets).append(args["title"])
                return {"commit": commit, "ok": True}

        plan = {"action": "apply", "commit": True, "folder": "New Folder", "presets": [
            {"title": "No Phone", "must": {"phone": 0}}, {"title": "Has Phone", "must": {"phone": 1}},
            {"title": "Two Phones", "must": {"phone": 2}}]}
        rejected = wrapped("400")
        acct = Acct()
        # The timeout hid a save that actually landed.
        acct.fail = {"Has Phone": (wrapped("timeout"), True)}
        with patch.object(rp, "_load_env"), patch.object(lib, "Account", return_value=acct):
            out = rp.run(dict(plan))
            partial = out["partial"]
            self.assertEqual((partial["folder_created"], partial["created"], partial["uncertain"],
                              partial["not_attempted"]), (True, ["No Phone"], "Has Phone", ["Two Phones"]))
            self.assertNotIn("failed", partial)
            self.assertIn("Check DataSift for the uncertain item", partial["next"])
            # Retry reconciles first: the landed preset is found, not created twice.
            out = rp.run(dict(plan))
            self.assertTrue(out["ok"], out)
            self.assertEqual(acct.presets, ["No Phone", "Has Phone", "Two Phones"])
            # A definitive rejection is still a failure.
            acct2 = Acct()
            acct2.fail = {"Has Phone": (rejected, False)}
            with patch.object(lib, "Account", return_value=acct2):
                partial = rp.run(dict(plan))["partial"]
            self.assertEqual(partial["failed"], "Has Phone")
            self.assertNotIn("uncertain", partial)


TAG_A, TAG_B = "aaaaaaaa-0000-0000-0000-00000000000a", "bbbbbbbb-0000-0000-0000-00000000000b"
LIST_A, LIST_B = "aaaaaaaa-1111-1111-1111-11111111111a", "bbbbbbbb-1111-1111-1111-11111111111b"


class FakeDataSift:
    """Serves tag and list indexes; records every write the real client sends."""

    def __init__(self):
        self.tags = {"Hot Leads": TAG_A, "Cold Leads": "cccccccc-0000-0000-0000-00000000000c"}
        self.lists = {"Probate": LIST_A}
        self.writes: list[tuple] = []

    def call(self, acct, method, path, *, body=None, params=None, base="api", as_get=False, pace=True):
        index = {"/api/internal/tag/": self.tags, "/api/internal/list/": self.lists}
        if method == "GET":
            if path in index:
                rows = [{"uuid": u, "title": t} for t, u in index[path].items()]
                offset = int((params or {}).get("offset") or 0)
                return {"count": len(rows), "results": rows[offset:]}
            if path in ("/api/internal/system-list/", "/api/internal/tag-folder/", "/api/internal/list-folder/"):
                return {"count": 0, "results": []}
            return {"uuid": path.rstrip("/").rsplit("/", 1)[-1]}
        self.writes.append((method, path, body))
        return {"uuid": path.rstrip("/").rsplit("/", 1)[-1], **(body or {})}


class FrozenApproval(unittest.TestCase):
    """S01: an approval covers the resolved targets and values the operator saw, not a name."""

    def setUp(self):
        from app import state
        self.quinn = load_agents()["quinn"]
        tools = {t.name: t for t in skills.tools_for(self.quinn)}
        self.tags, self.lists = tools["account_tags"], tools["account_lists"]
        self.fake = FakeDataSift()
        fake = self.fake
        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch("dotenv.load_dotenv", return_value=False),
                  patch.object(client.Account, "_call", lambda acct, method, path, **kw: fake.call(acct, method, path, **kw)),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))):
            self.enterContext(p)

    def payload(self, turn, text, operator="op"):
        return {"operator_id": operator, "conversation_id": "c-s01", "task_id": turn, "text": text}

    def preview(self, tool, turn, **args):
        out, is_error = skills.run_tool(tool, dict(args))
        self.assertFalse(is_error, out)
        jobs.record_preview(self.payload(turn, "preview"), tool.name, dict(args), out)
        self.question = asked(self.payload(turn, "preview"))
        return json.loads(out)

    def commit(self, tool, turn, heard, **args):
        args = {**args, "commit": True}
        payload = {**self.payload(turn, heard), "answering": self.question}
        denied = runner._permission(tool, dict(args), payload, heard, "")
        if denied:
            return denied
        return runner._run_commit(tool, dict(args), payload, agent=self.quinn)

    RENAME = {"action": "rename", "tag": "Hot Leads", "new_title": "Hot Leads 2026"}

    def test_unchanged_target_is_sent_once(self):
        shown = self.preview(self.tags, "t1", **self.RENAME)
        self.assertIn(TAG_A, json.dumps(shown))
        out, is_error = self.commit(self.tags, "t2", "yes", **self.RENAME)
        self.assertFalse(is_error, out)
        self.assertEqual(self.fake.writes, [("PATCH", f"/api/internal/tag/{TAG_A}/", {"title": "Hot Leads 2026"})])
        # The same approval again (a retry, a restarted worker) reuses the receipt.
        self.commit(self.tags, "t3", "yes", **self.RENAME)
        self.assertEqual(len(self.fake.writes), 1)

    def test_name_that_moves_to_another_tag_sends_nothing_and_needs_a_new_preview(self):
        self.preview(self.tags, "t1", **self.RENAME)
        self.fake.tags = {"Hot Leads": TAG_B, "Old Hot Leads": TAG_A}
        out, is_error = self.commit(self.tags, "t2", "yes", **self.RENAME)
        self.assertTrue(is_error)
        self.assertIn("no longer matches", out)
        self.assertIn(TAG_B, out)  # the new preview is shown instead
        self.assertEqual(self.fake.writes, [])
        # The old approval is gone; the operator approves the new preview on a later turn, once we've asked about it.
        self.assertIsInstance(self.commit(self.tags, "t2", "yes", **self.RENAME), str)
        self.assertIsInstance(self.commit(self.tags, "t2b", "yes, rename it", **self.RENAME), str)
        self.question = asked(self.payload("t2", "yes"))
        self.assertEqual(self.question["ops"], [json.loads(out)["approval_id"]])
        out, is_error = self.commit(self.tags, "t3", "yes, rename it", **self.RENAME)
        self.assertFalse(is_error, out)
        self.assertEqual(self.fake.writes, [("PATCH", f"/api/internal/tag/{TAG_B}/", {"title": "Hot Leads 2026"})])

    def test_client_refuses_a_send_that_resolves_differently_after_the_recheck(self):
        acct = client.Account()
        plan = acct.run("rename-tag", {"tag": "Hot Leads", "title": "X"})
        self.fake.tags = {"Hot Leads": TAG_B}
        with client.Account.approved_plans([client.plan_digest(plan)]):
            with self.assertRaises(client.StaleApproval):
                client.Account().run("rename-tag", {"tag": "Hot Leads", "title": "X"}, commit=True)
        self.assertEqual(self.fake.writes, [])

    def test_partial_group_runs_only_the_unchanged_item(self):
        lists_rename = {"action": "rename", "list": "Probate", "new_title": "Probate 2026"}
        self.preview(self.tags, "t1", **self.RENAME)
        self.preview(self.lists, "t1", **lists_rename)
        self.fake.tags = {"Hot Leads": TAG_B}
        self.assertTrue(self.commit(self.tags, "t2", "yes, do both", **self.RENAME)[1])
        self.assertFalse(self.commit(self.lists, "t2", "yes, do both", **lists_rename)[1])
        self.assertEqual(self.fake.writes, [("PATCH", f"/api/internal/list/{LIST_A}/", {"title": "Probate 2026"})])

    def test_cancel_expiry_and_revocation_send_nothing(self):
        self.preview(self.tags, "t1", **self.RENAME)
        self.assertEqual(jobs.withdraw_previews(self.payload("t2", "cancel")), 1)
        self.assertIsInstance(self.commit(self.tags, "t3", "yes", **self.RENAME), str)
        # Expired.
        self.preview(self.tags, "t4", **self.RENAME)
        from app import state
        key = jobs._preview_scope(self.payload("t4", ""))
        items = state.get(key)
        items[-1]["expires_at"] = 0
        state.put(key, items)
        self.assertIn("expired", self.commit(self.tags, "t5", "yes", **self.RENAME))
        # Revoked: the skill is taken off Quinn between approval and send.
        self.preview(self.tags, "t6", **self.RENAME)
        with patch.object(runner.skills, "tools_for", return_value=[]):
            out, is_error = self.commit(self.tags, "t7", "yes", **self.RENAME)
        self.assertTrue(is_error)
        self.assertIn("no longer has that skill", out)
        self.assertIsInstance(self.commit(self.tags, "t8", "yes", **self.RENAME), str)
        self.assertEqual(self.fake.writes, [])

    def test_every_config_tool_writes_through_the_frozen_client_path(self):
        names = {"records_filter_presets", "siftmap_filter_presets", "account_tags", "account_lists",
                 "task_presets", "siftline", "custom_fields", "account_statuses", "sequences"}
        tools = [t for t in skills.tools_for(self.quinn) if t.name in names]
        self.assertEqual({t.name for t in tools}, names)
        for tool in tools:
            source = (self.quinn.skills_dir / tool.skill / "scripts").glob("*.py")
            text = "\n".join(p.read_text(encoding="utf-8") for p in source)
            # Writes leave only through the shared client (Account.run / named methods -> _write).
            self.assertNotRegex(text, r"\.(?:_call|request|_map)\(", tool.name)
            self.assertIn("datasift_account", text, tool.name)


SEQ, FOLDER = "aaaaaaaa-2222-2222-2222-22222222222a", "aaaaaaaa-3333-3333-3333-33333333333a"


class SequenceSwitch(unittest.TestCase):
    """A sequence acts by itself, so it's created off and turned on only as its own approved change."""

    payload, preview, commit = FrozenApproval.payload, FrozenApproval.preview, FrozenApproval.commit
    CREATE = {"action": "create", "title": "Hot Lead", "trigger": "card.moved", "folder": "Leads",
              "actions": [{"action": "property-tasks-delete-all"}]}
    TURN_ON = {"action": "turn-on", "sequence": "Hot Lead"}

    def setUp(self):
        from app import state
        self.quinn = load_agents()["quinn"]
        self.tool = next(t for t in skills.tools_for(self.quinn) if t.name == "sequences")
        self.rows = []
        self.writes = []
        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch("dotenv.load_dotenv", return_value=False),
                  patch.object(client.Account, "_call", lambda acct, method, path, **kw: self.call(method, path, **kw)),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))):
            self.enterContext(p)

    def call(self, method, path, *, body=None, params=None, **_):
        if method != "GET":
            self.writes.append((method, path, body))
            if method == "POST":
                self.rows.append({"uuid": SEQ, **body})
            else:
                self.rows[0].update(body or {})
            return dict(self.rows[0])
        if path.endswith("/sequence-folder/"):
            return {"count": 1, "results": [{"uuid": FOLDER, "title": "Leads"}]}
        if path.endswith("/sequence/"):
            return {"count": len(self.rows), "results": [dict(r) for r in self.rows]}
        return dict(self.rows[0])

    def saved(self, **over):
        self.rows = [{"uuid": SEQ, "title": "Hot Lead", "trigger": "card.moved", "conditions": [],
                      "actions": [{"action": "property-tasks-delete-all"}], "is_active": False, **over}]

    def test_the_benchmark_preview_is_what_the_client_builds(self):
        """The model comparison is only worth paying for if its frozen preview could really happen."""
        import yaml
        from skill_paths import find_skill_dir
        cases = yaml.safe_load((find_skill_dir(config.REPO_ROOT, "sequences") / "ab_cases.yaml").read_text(encoding="utf-8"))
        case = next(c for c in cases["cases"] if c["name"] == "preview a sequence")
        folder, preset = case["result"]["result"]["body"]["folder"], case["result"]["result"]["body"]["actions"][0]["payload"]["task_preset"]

        def names(acct, method, path, **_):
            self.assertEqual(method, "GET")
            row = ({"uuid": folder, "title": "Lead Management"} if "sequence-folder" in path
                   else {"uuid": preset, "title": "Call New Lead"})
            return {"count": 1, "results": [row]}

        with patch.object(client.Account, "_call", names):
            out, is_error = skills.run_tool(self.tool, dict(case["args"]))
            self.assertFalse(is_error, out)
            self.assertEqual(json.loads(out) if isinstance(out, str) else out, case["result"])
            out, _ = skills.run_tool(self.tool, {k: v for k, v in case["args"].items() if k != "actions"})
            self.assertIn("at least one action", json.dumps(out))

    def test_create_is_always_off_whatever_flag_is_sent(self):
        for n, flag in enumerate(({}, {"is_active": True}, {"is_active": "true"}, {"is_active": 1}, {"is_active": False})):
            with self.subTest(flag=flag):
                self.rows, self.writes = [], []
                args = {**self.CREATE, **flag}
                shown = self.preview(self.tool, f"p{n}", **args)
                self.assertIs(shown["result"]["body"]["is_active"], False)
                self.assertEqual("switched off" in json.dumps(shown), bool(flag.get("is_active")))
                out, is_error = self.commit(self.tool, f"c{n}", "yes", **args)
                self.assertFalse(is_error, out)
                self.assertEqual([w[2]["is_active"] for w in self.writes], [False])

    def test_turning_on_needs_its_own_preview_and_its_own_yes(self):
        self.preview(self.tool, "t1", **self.CREATE)
        self.commit(self.tool, "t2", "yes, and turn it on", **self.CREATE)
        # The yes that created it never carries over to turning it on.
        self.assertIsInstance(self.commit(self.tool, "t2", "yes, and turn it on", **self.TURN_ON), str)
        self.assertEqual([w[0] for w in self.writes], ["POST"])
        shown = self.preview(self.tool, "t2", **self.TURN_ON)
        self.assertEqual(shown["result"]["acts_on"]["actions"], [{"action": "property-tasks-delete-all"}])
        self.assertIsInstance(self.commit(self.tool, "t2", "yes, and turn it on", **self.TURN_ON), str)
        out, is_error = self.commit(self.tool, "t3", "yes", **self.TURN_ON)
        self.assertFalse(is_error, out)
        self.assertEqual(self.writes[-1], ("PATCH", f"/api/internal/sequence/{SEQ}/", {"is_active": True}))

    def test_sequence_edited_after_the_preview_is_not_turned_on(self):
        self.saved()
        self.preview(self.tool, "t1", **self.TURN_ON)
        self.rows[0]["actions"] = [{"action": "delete-siftline-cards"}]
        out, is_error = self.commit(self.tool, "t2", "yes", **self.TURN_ON)
        self.assertTrue(is_error)
        self.assertIn("delete-siftline-cards", out)  # the new preview shows what it does now
        self.assertEqual(self.writes, [])

    def test_no_other_path_turns_one_on(self):
        self.saved()
        for args in ({"action": "update", "sequence": "Hot Lead", "fields": {"title": "X", "is_active": True}},
                     {"action": "update", "sequence": "Hot Lead", "title": "X", "is_active": "yes"}):
            out = self.tool.run(dict(args))
            if out["ok"]:  # the only form that previews is the switch alone
                self.assertEqual(out["result"]["body"], {"is_active": True})
            else:
                self.assertIn("its own change", out["error"])
        account = client.Account()
        path = "/api/internal/sequence"
        for method, where, body in (("POST", f"{path}/", {"title": "X", "is_active": True}),
                                    ("POST", path, {"title": "X", "is_active": "true"}),
                                    ("PUT", f"{path}/{SEQ}/", {"title": "X", "is_active": True}),
                                    ("PATCH", f"{path}/{SEQ}?a=1", {"actions": [], "is_active": 1})):
            for commit in (False, True):
                with self.subTest(method=method, path=where, commit=commit), self.assertRaises(client.CRMError):
                    account._write(method, where, body, commit=commit)
        self.assertEqual(self.writes, [])

    def test_editing_and_turning_off_still_work(self):
        self.saved(is_active=True)
        for n, args in enumerate(({"action": "turn-off", "sequence": "Hot Lead"},
                                  {"action": "update", "sequence": "Hot Lead", "fields": {"title": "Hot Lead 2"}})):
            self.preview(self.tool, f"a{n}", **args)
            out, is_error = self.commit(self.tool, f"b{n}", "yes", **args)
            self.assertFalse(is_error, out)
        self.assertEqual([w[2] for w in self.writes], [{"is_active": False}, {"title": "Hot Lead 2"}])


if __name__ == "__main__":
    unittest.main()
