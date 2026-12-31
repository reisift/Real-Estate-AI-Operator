"""Offline: the shared core works for any team, including one with none of the starter employees.

Every employee here is copied from templates/agent, and the skill from templates/skill. The last
class replays the same consultation on the starter team plus a new hire. Intake, delegation,
delivery and permissions are the real code; only the model and the account are fake.
Run: python scripts/test_team_core.py
"""
from __future__ import annotations

import asyncio
import dataclasses
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "clients", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import datasift_account as client  # noqa: E402
import starter_team  # noqa: E402
import test_shared_work as harness  # noqa: E402
from test_shared_work import response, use  # noqa: E402

from app import (bus, channels, config, conversation, delegable, dispatcher, hello, jobs, lookups,  # noqa: E402
                 objectives, rate_queue, registry, runner, scope, skills, spend, state, usage, voice, work)
SKILL, TOOL = "example-tag-report", "biggest_tags"
ADVICE = ("Sage, ask Maple and Big Lou for advice, then bring me one short answer. A seller asked for a Friday "
          "callback, but we have two phone numbers and no next task. What would each of them check first? "
          "Use only this fictional example. No lookups, changes or outreach.")


def consult(teammate, tool="analysis", **inputs):
    return use("delegate", teammate=teammate, request="What would you check first on this lead?",
               inputs=inputs or {"case": "two phone numbers, no next task"}, tool=tool, expected="One first check.")


def hire(folder: Path, name: str, shown: str, **settings) -> Path:
    """A new employee the way guides/HOW_TO_ADD_AN_AGENT.md makes one."""
    home = folder / name
    home.mkdir(parents=True)
    data = yaml.safe_load((ROOT / "templates" / "agent" / "agent.yaml").read_text(encoding="utf-8"))
    data.update(name=name, display_name=shown, channel=f"#{name}", role=f"{shown} specialist",
                job_for_operator=f"Handles {name} work.", introduction=f"I'm {shown}.", **settings)
    (home / "agent.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    persona = (ROOT / "templates" / "agent" / "CLAUDE.md").read_text(encoding="utf-8")
    (home / "CLAUDE.md").write_text(persona.replace("Example", shown), encoding="utf-8")
    registry.forget()
    return home


def custom_skill(folder: Path, **settings) -> Path:
    """The template skill as it looks once routed. Its adapter's tool name differs from the folder."""
    shutil.copytree(ROOT / "templates" / "skill", folder)
    runbook = folder / "SKILL.md"
    text = runbook.read_text(encoding="utf-8")
    route = "model:\n  primary: anthropic:claude-sonnet-5-5\n  fallback: anthropic:claude-sonnet-5-5\n---"
    runbook.write_text(text.replace("\n---", "\n" + route, 1), encoding="utf-8")
    (folder / "config.json").write_text(json.dumps(settings or {"timezone": "America/New_York"}, indent=2),
                                        encoding="utf-8")
    return folder


def template_adapter():
    namespace = dict(vars(skills))
    source = (ROOT / "templates" / "skill" / "adapter.py.txt").read_text(encoding="utf-8")
    exec(compile(source.replace('"example_tag_report"', f'"{TOOL}"'), "adapter.py.txt", "exec"), namespace)
    return namespace["_example_tag_report"]


class FakeAccount:
    def __init__(self, *_, **__):
        pass

    def tags(self, search: str = "", **_):
        return [{"title": "Vacant", "records": 7}]


class Team(unittest.TestCase):
    """The shared replay harness's helpers, without its tests, and replies queued per turn."""

    setup_replay = harness.Replay.setup_replay
    row = harness.Replay.row
    claim = harness.Replay.claim

    def start(self):
        self.enterContext(patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""))
        self.enterContext(patch.multiple(bus, _mem_tasks=[], _mem_events=[]))
        self.enterContext(patch.object(state, "_mem", {}))
        registry.forget()
        self.addCleanup(registry.forget)
        self.setup_replay()
        self.seen: list[dict] = []

    @property
    def room(self):
        return channels.room_for(channels.load()["team"]["channels"][0])

    def send(self, text, room=None, **kw):
        return harness.Replay.send(self, text, room=room or self.room, **kw)

    def handle(self, name, *replies):
        queue = list(replies)

        def model(_models, **kwargs):
            self.seen.append({"agent": name, **deepcopy(kwargs)})
            return queue.pop(0) if len(queue) > 1 else queue[0]

        self.complete.side_effect = model
        self.agents = registry.load_agents()
        return harness.Replay.handle(self, name)

    def children(self, task):
        with bus.transaction() as tx:
            return {c["target_agent"]: c for c in tx.children(task["id"]) if c["target_agent"] != task["target_agent"]}

    def posted(self):
        return [c.args[1] for c in self.post.call_args_list]

    def delivered(self, row):
        self.assertEqual(row["status"], "ready", row.get("error") or row["status"])
        self.assertTrue(dispatcher.deliver(row))
        return self.posted()

    def round_trip(self, task, owner, helpers):
        """Both helpers answer privately, the owner sees both, and one answer is posted."""
        waiting = self.handle(owner, response(*(consult(h) for h in helpers)))
        self.assertEqual(waiting["status"], "waiting", self.seen[-1]["messages"][-1])
        self.assertEqual({n: c["task_type"] for n, c in self.children(task).items()},
                         dict.fromkeys(helpers, "specialist"))
        for h in helpers:
            self.handle(h, response(f"Fresh point from {h}."))
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.delivered(self.handle(owner, response("Combined answer."))), ["Combined answer."])
        self.assertEqual(self.post.call_args.kwargs["agent"], owner)
        for h in helpers:
            self.assertIn(f"Fresh point from {h}.", str(self.seen[-1]["messages"][-1]))
        self.post.reset_mock()


class CustomTeam(Team):
    """Three employees nobody shipped, and a team chat with no lead chosen."""

    def setUp(self):
        (ROOT / ".cache").mkdir(exist_ok=True)
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache", ignore_cleanup_errors=True)))
        self.folder = self.base / "agents"
        hire(self.folder, "sage", "Sage", next_teammate="maple")
        hire(self.folder, "maple", "Maple", detail_opens_per_pull=25)
        hire(self.folder, "lou_ops", "Big Lou", practice="seller")
        self.enterContext(starter_team.pointed_at(self.folder))
        rooms = self.base / "channels.yaml"
        rooms.write_text("team:\n  channels: [hq]\n  lead:\nshared: {}\n", encoding="utf-8")
        self.enterContext(patch.object(channels, "CHANNELS_FILE", rooms))
        self.start()
        self.enterContext(patch.dict(skills._ADAPTERS, {SKILL: template_adapter()}))
        self.enterContext(patch.dict(skills._modules, {}, clear=True))

    def give(self, name: str, **settings) -> Path:
        return custom_skill(self.folder / name / ".claude" / "skills" / SKILL, **settings)

    def change(self, name: str, **settings) -> None:
        path = self.folder / name / "agent.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        path.write_text(yaml.safe_dump({**data, **settings}, sort_keys=False), encoding="utf-8")
        registry.forget()


class Names(CustomTeam):
    def test_no_starter_employee_is_named_in_the_core(self):
        import ast
        import warnings

        starter = re.compile(r"\b(?:" + "|".join(starter_team.team()) + r")\b", re.I)
        for path in sorted((ROOT / "app").glob("*.py")):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", SyntaxWarning)
                tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = {id(n.body[0].value) for n in ast.walk(tree)
                    if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))
                    and n.body and isinstance(n.body[0], ast.Expr)}
            for node in ast.walk(tree):
                if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
                    self.assertIsNone(starter.search(node.value), f"{path.name}:{node.lineno}")

    def test_introductions_and_routing_follow_this_team(self):
        self.assertEqual(self.room.lead, "sage")
        task, = self.send("hello world")
        self.assertEqual(task["payload"]["chain_full"], ["sage", "maple", "lou_ops"])
        self.assertTrue(hello.is_hello_trigger("hello world Big Lou"))
        self.assertEqual(channels.named_members(self.room, "Big Lou, what's up?"), ["lou_ops"])
        self.assertEqual(channels.named_members(self.room, "hey @Big Lou"), ["lou_ops"])
        self.assertEqual(channels.named_members(self.room, "Sage, have @Maple check this"), ["sage"])
        self.assertEqual(channels.named_members(self.room, "Atlas, what's up?"), [])
        self.assertEqual(conversation.intent("Big Lou, pull 12 Main.", "lou_ops"), conversation.intent("Pull 12 Main"))
        self.assertTrue(scope.in_scope("tell Maple thanks"))

    def test_voice_and_cost_questions_know_this_team(self):
        self.assertEqual(voice.invitees(self.room, "Big Lou and Maple, join me in voice"), ["lou_ops", "maple"])
        self.assertEqual(set(voice.invitees(self.room, "all three of you, join me in voice")), set(self.room.members))
        task, = self.send("How much has Big Lou spent?")
        self.assertEqual((task["task_type"], task["payload"]["ledger_scope"]), ("spend", "lou_ops"))
        self.assertIn("Big Lou", spend.report([{"agent": "lou_ops", "cost_usd": 0.5, "calls": []}],
                                              "How much has Big Lou spent?"))
        try:
            from app import scribe
        except ImportError:
            return  # voice add-ons aren't installed
        self.assertIn("Big Lou", scribe.keyterms())

    def test_practice_comes_from_settings(self):
        team = registry.load_agents()
        seller = "talk with a homeowner about their house"
        self.assertIn(seller, runner.voice_messages(team["lou_ops"], "hi", "1", mode="training")[0])
        self.assertNotIn(seller, runner.voice_messages(team["sage"], "hi", "1", mode="training")[0])

    def test_an_employee_hired_later_joins_everything(self):
        hire(self.folder, "juniper", "Juniper")
        self.assertIn("juniper", self.room.members)
        self.assertIn("juniper", hello.order_for())
        self.assertIn("Juniper (Juniper specialist)", runner._unlisted("# Team"))
        task, = self.send("Juniper, get Maple's opinion on following up with a cold lead.")
        self.assertEqual((task["target_agent"], task["task_type"]), ("juniper", "operator_message"))
        self.handle("juniper", response(consult("Maple")))
        self.handle("maple", response("Call once more, then mail."))
        done = self.handle("juniper", response("Maple says call once more, then mail."))
        self.assertEqual(self.delivered(done), ["Maple says call once more, then mail."])


class Consultation(CustomTeam):
    def test_wording_that_counts_and_wording_that_doesnt(self):
        for text in (ADVICE, "Sage please consult Maple and Big Lou about this seller",
                     "Can you check with Maple and Big Lou on what they'd do? No lookups.",
                     "Get some input from Maple, Big Lou on this deal",
                     "Could you ask Maple and Big Lou what they think about our follow-up?"):
            with self.subTest(text=text):
                self.assertEqual(objectives.consulted(text, "sage"), ["maple", "lou_ops"])
                self.assertTrue(objectives.advice_only(text))
        for text in ("What if I ask Maple for advice?", "Should I ask Maple about this?", "Don't ask Maple.",
                     "What did Maple say yesterday?", "I wonder whether to ask Maple", "What would Maple do?",
                     "Ask Maple for advice. Actually, never mind."):
            with self.subTest(text=text):
                self.assertEqual(objectives.consulted(text, "sage"), [])
        self.assertFalse(objectives.advice_only("Have Maple run the example tag report."))

    def consult_both(self):
        task, = self.send(ADVICE)
        self.assertEqual((task["target_agent"], task["task_type"]), ("sage", "operator_message"))
        waiting = self.handle("sage", response(consult("maple"), consult("Big Lou")))
        self.assertEqual(waiting["status"], "waiting")
        children = self.children(task)
        self.assertEqual({n: c["task_type"] for n, c in children.items()},
                         {"maple": "specialist", "lou_ops": "specialist"})
        for child in children.values():
            self.assertEqual(child["payload"]["inputs"]["operator_said"], ADVICE)
            self.assertFalse(child["payload"].get("approvals"))
        self.handle("maple", response("Set the Friday task first."))
        self.handle("lou_ops", response("Confirm which number the seller used."))
        self.assertEqual(self.posted(), [], "something was posted before the combined answer")
        answer = "Maple would set the Friday task. Big Lou would confirm the number."
        self.assertEqual(self.delivered(self.handle("sage", response(answer))), [answer])
        self.assertEqual(self.post.call_args.kwargs["agent"], "sage")
        evidence = str(self.seen[-1]["messages"][-1])
        self.assertIn("Set the Friday task first.", evidence)
        self.assertIn("Confirm which number the seller used.", evidence)
        for call in self.seen:
            if call["agent"] != "sage":
                self.assertFalse({"delegate", "hand_off", "update_brain"} & {t.get("name") for t in call["tools"]})

    def test_one_combined_answer_in_a_clean_conversation(self):
        self.consult_both()

    def test_one_combined_answer_after_earlier_chat(self):
        talk, = self.send("Discuss how we should handle seller callbacks.")
        self.assertEqual(talk["task_type"], "team_chat")
        bus.complete(talk["id"], {"posts": [["maple", "Old take: always text."], ["lou_ops", "Old take: skip it."]]})
        earlier, = self.send("Maple, how do you handle callbacks?")
        bus.complete(earlier["id"], {"reply": "Old take: call in the morning."})
        self.consult_both()
        self.assertIn("Old take", str(self.seen[0]["messages"]))

    def test_old_chat_is_not_a_delegation(self):
        earlier, = self.send("Sage, what did Maple say about callbacks?")
        bus.complete(earlier["id"], {"reply": "Maple said to always text."})
        task, = self.send(ADVICE)
        done = self.handle("sage", response("Maple said earlier to always text."))
        self.assertEqual(len(self.seen), 2, "the owner should be sent back once to ask")
        self.assertIn("Call delegate", self.seen[1]["messages"][-1]["content"])
        posted, = self.delivered(done)
        self.assertNotIn("always text", posted)
        self.assertIn("Maple and Big Lou", posted)
        self.assertEqual(self.row(task)["payload"]["objective"]["status"], "blocked")

    def test_a_second_try_still_works(self):
        self.send(ADVICE)
        waiting = self.handle("sage", response("Here's my own view."), response(consult("maple"), consult("lou_ops")))
        self.assertEqual(waiting["status"], "waiting")

    def test_a_missing_answer_is_named(self):
        task, = self.send(ADVICE)
        self.handle("sage", response(consult("maple"), consult("lou_ops")))
        self.handle("maple", response("Set the Friday task first."))
        lost = bus.claim("lou_ops", "offline")
        with bus.transaction(bus.key(lost)) as tx:
            bus.finish(tx, tx.task(lost["id"]), "provider down")
        posted, = self.delivered(self.handle("sage", response("Maple would set the Friday task.")))
        self.assertIn("Maple would set the Friday task.", posted)
        self.assertIn("Missing: no answer came back from Big Lou.", posted)
        self.assertEqual(self.row(task)["payload"]["objective"]["status"], "partial")

    def test_advice_carries_no_live_read_write_or_spend(self):
        self.give("sage")
        self.give("maple")
        task, = self.send("Sage, ask Maple for advice on our tags.")
        with patch.object(client, "Account", side_effect=AssertionError("live read")) as live:
            waiting = self.handle("sage", response(
                use(TOOL, limit=3), consult("maple", TOOL, limit=3),
                use("hand_off", teammate="maple", request="Take this."),
                use("update_brain", fact="Tags matter."), consult("maple")), response("unused"))
        live.assert_not_called()
        self.assertEqual(waiting["status"], "waiting")
        self.assertEqual([c["task_type"] for c in self.children(task).values()], ["specialist"])
        self.assertNotIn(runner.WEB_SEARCH, self.seen[0]["tools"])

    def test_leaving_one_teammate_out_keeps_the_other(self):
        for text in ("Sage, ask Maple for advice. Do not ask Big Lou.",
                     "Sage, ask Maple for advice instead of Big Lou.",
                     "Sage, ask Maple for advice, but leave Big Lou out of it."):
            with self.subTest(text=text):
                self.assertEqual(objectives.consulted(text, "sage"), ["maple"])
        task, = self.send("Sage, ask Maple for advice on a cold lead. Do not ask Big Lou.")
        self.handle("sage", response(consult("lou_ops"), consult("maple")))
        self.assertEqual(list(self.children(task)), ["maple"])
        self.assertFalse(objectives.held("Have Maple run the example tag report. Don't ask Big Lou."))
        self.assertTrue(objectives.held("Don't ask Big Lou."))

    def test_a_consultation_can_be_cancelled(self):
        for words in ("Never mind.", "Cancel that task"):
            with self.subTest(words=words):
                task, = self.send(ADVICE, operator=words)
                self.handle("sage", response(consult("maple"), consult("lou_ops")))
                stop, = self.send(words, operator=words)
                self.assertIn("Stopped", stop["payload"]["direct_reply"])
                self.assertEqual(self.row(task)["status"], "superseded")
                self.assertIsNone(bus.claim("maple", "offline"))
                self.handle("sage", response("unused"))

    def test_a_correction_changes_who_is_asked(self):
        hire(self.folder, "juniper", "Juniper")
        self.send("Sage, ask Maple for advice on a cold lead.")
        self.handle("sage", response(consult("maple")))
        fixed, = self.send("Actually, ask Juniper instead of Maple.")
        self.assertTrue(fixed["payload"]["correction"])
        self.handle("sage", response(consult("maple"), consult("juniper", TOOL), consult("juniper")))
        self.assertEqual({n: c["task_type"] for n, c in self.children(fixed).items()}, {"juniper": "specialist"})
        self.handle("juniper", response("Call once more."))
        self.assertEqual(self.delivered(self.handle("sage", response("Juniper says call."))), ["Juniper says call."])

    def test_a_corrected_fact_keeps_the_same_teammates(self):
        self.send(ADVICE)
        self.handle("sage", response(consult("maple"), consult("lou_ops")))
        fixed, = self.send("Actually, the callback is Monday.")
        self.round_trip(fixed, "sage", ["maple", "lou_ops"])
        self.assertIn("Monday", self.children(fixed)["maple"]["payload"]["inputs"]["operator_said"])

    def test_a_teammate_added_midway_is_asked_too(self):
        task, = self.send("Sage, ask Maple for advice on a cold lead.")
        self.handle("sage", response(consult("maple")))
        self.send("Also ask Big Lou for feedback.")
        self.handle("sage", response(consult("lou_ops")))
        self.handle("maple", response("Call once more."))
        self.handle("lou_ops", response("Try mail."))
        self.handle("sage", response("Added."))
        self.assertEqual(self.delivered(self.handle("sage", response("Call, then mail."))), ["Call, then mail."])
        self.assertIn("maple", self.children(task))

    def test_a_private_channel_and_a_changed_lead(self):
        task, = self.send("Ask Maple and Big Lou for advice on a cold lead. What would they do?",
                          room=channels.room_for("sage"))
        self.round_trip(task, "sage", ["maple", "lou_ops"])
        channels.CHANNELS_FILE.write_text("team:\n  channels: [hq]\n  lead: lou_ops\n", encoding="utf-8")
        self.assertEqual(hello.order_for()[0], "lou_ops")
        task, = self.send("Ask Sage and Maple for their opinion on a cold lead.", operator="other")
        self.assertEqual(task["target_agent"], "lou_ops")
        self.round_trip(task, "lou_ops", ["sage", "maple"])


    def only(self, task, helpers, tries=("maple", "lou_ops")):
        """The owner tries everyone, only `helpers` are queued, and one answer is posted."""
        waiting = self.handle("sage", response(*(consult(h) for h in tries)), response("unused"))
        self.assertEqual(waiting["status"], "waiting", self.seen[-1]["messages"][-1])
        self.assertEqual({n: c["task_type"] for n, c in self.children(task).items()},
                         dict.fromkeys(helpers, "specialist"))
        for h in helpers:
            self.handle(h, response(f"Fresh point from {h}."))
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.delivered(self.handle("sage", response("Combined answer."))), ["Combined answer."])
        self.post.reset_mock()

    def test_a_correction_in_the_same_message_decides_who_is_asked(self):
        for i, (words, helpers) in enumerate((
                ("Actually, just Maple.", ["maple"]), ("Actually, just Big Lou.", ["lou_ops"]),
                ("Do not ask Big Lou.", ["maple"]), ("Leave Maple out.", ["lou_ops"]),
                ("", ["maple", "lou_ops"]), ("Only ask Big Lou please.", ["lou_ops"]),
                ("Actually, the callback is Monday.", ["maple", "lou_ops"]))):
            with self.subTest(words=words):
                task, = self.send(f"Sage, ask Maple and Big Lou for advice. {words}", operator=f"op{i}")
                self.only(task, helpers)

    def test_changes_of_mind_apply_in_order(self):
        both = "Ask Maple and Big Lou for advice. "
        for words, helpers in (
                ("Just Maple.", ["maple"]), ("Maple only.", ["maple"]), ("No wait, just Big Lou", ["lou_ops"]),
                ("Actually, Big Lou.", ["lou_ops"]), ("Make it Maple.", ["maple"]), ("Skip Big Lou.", ["maple"]),
                ("Drop Maple.", ["lou_ops"]), ("Actually, ask Big Lou instead.", ["lou_ops"]),
                ("Just Maple. Actually, also ask Big Lou.", ["maple", "lou_ops"]),
                ("Just Maple. Actually, never mind.", []),
                ('The seller wrote "Actually, just Maple."', ["maple", "lou_ops"])):
            with self.subTest(words=words):
                self.assertEqual(objectives.consulted(both + words, "sage"), helpers)
        self.assertEqual(objectives.excluded(both + "Actually, just Maple."), {"lou_ops"})
        self.assertEqual(objectives.consulted("Just ask Maple for advice.", "sage"), ["maple"])
        self.assertEqual(objectives.consulted('The note says "Ask Maple for advice."', "sage"), [])

    def test_a_later_message_narrows_who_is_asked(self):
        for i, (words, helpers) in enumerate((("Actually, just Big Lou.", ["lou_ops"]), ("Just Maple.", ["maple"]),
                                              ("Leave Maple out.", ["lou_ops"]))):
            with self.subTest(words=words):
                self.send("Sage, ask Maple and Big Lou for advice on a cold lead.", operator=f"op{i}")
                self.handle("sage", response(consult("maple"), consult("lou_ops")))
                fixed, = self.send(words, operator=f"op{i}")
                self.assertTrue(fixed["payload"].get("correction"))
                self.only(fixed, helpers)

    def test_narrowing_live_work_drops_the_other_teammate(self):
        self.give("maple")
        self.give("lou_ops")
        task, = self.send("Sage, have Maple and Big Lou run the example tag report. Actually, just Big Lou.")
        with patch.object(client, "Account", FakeAccount):
            self.handle("sage", response(consult("maple", TOOL, limit=3), consult("lou_ops", TOOL, limit=3)))
        self.assertEqual(list(self.children(task)), ["lou_ops"])


class Counted(CustomTeam):
    def setUp(self):
        super().setUp()
        self.give("sage")
        self.give("maple")
        self.hits: list[str] = []
        hits = self.hits

        class Counting(FakeAccount):
            def tags(self, search: str = "", **kw):
                hits.append("tags")
                return super().tags(search, **kw)

        self.enterContext(patch.object(client, "Account", Counting))

    def queued(self, task):
        with bus.transaction() as tx:
            return [c for c in tx.children(task["id"])]


class NoLookups(Counted):
    def test_wording(self):
        for text in ("No account access.", "Without accessing our account", "Don't access the CRM.",
                     "no access to my DataSift account", "Stay out of the account.", "No lookups",
                     "Don't pull anything", "You can't use the CRM.", 'He said "no account access".'):
            with self.subTest(text=text):
                self.assertTrue(lookups.refused(text))
        for text in ("Don't touch the CRM.", "No changes to DataSift.", "No paid pulls.", "Free data only.",
                     "Don't spend credits.", "Get every address without opening details",
                     "I have no account access today", "Find leads with no lookups",
                     "The seller can't access the account.", "Run the example tag report for our account."):
            with self.subTest(text=text):
                self.assertFalse(lookups.refused(text))

    def test_consultation_stays_available_without_account_access(self):
        task, = self.send("Sage, ask Maple what to check on our tags. No account access.")
        self.assertTrue(task["payload"]["no_lookups"])
        waiting = self.handle("sage", response(consult("maple", TOOL, limit=3), use(TOOL, limit=3)),
                              response(consult("maple")))
        self.assertEqual(waiting["status"], "waiting")
        child, = self.queued(task)
        self.assertEqual((child["target_agent"], child["task_type"]), ("maple", "specialist"))
        self.assertTrue(child["payload"]["no_lookups"])
        self.handle("maple", response("Check for duplicate tags."))
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.delivered(self.handle("sage", response("Maple says check duplicates."))),
                         ["Maple says check duplicates."])
        self.assertEqual(self.hits, [])

    def test_the_direct_agent_cant_look_anything_up(self):
        task, = self.send("Run the example tag report. No account access.", room=channels.room_for("sage"))
        done = self.handle("sage", response(
            use(TOOL, limit=3), consult("maple", TOOL, limit=3), consult("maple", "read_objective", board="x"),
            use("hand_off", teammate="maple", request="Run the report."), use("update_brain", fact="x")),
            response("I kept off the account."))
        self.assertEqual(self.queued(task), [])
        self.assertNotIn(runner.WEB_SEARCH, self.seen[0]["tools"])
        self.assertEqual(self.delivered(done), ["I kept off the account."])
        self.assertEqual(self.hits, [])

    def test_every_tool_is_refused_on_every_kind_of_turn(self):
        turns = ({"operator_id": "op"}, {"operator_id": "op", "handed_off_by": "maple", "delegated": True},
                 {"kind": "read_objective", "read_only": True}, {"kind": "assignment_add", "internal": True},
                 {"correction": True, "original": "No account access."}, {"rerun": True},
                 {"additions": ["No lookups."]}, {"voice": True})
        tools = [skills.Tool(n, "", {}, None) for n in ("plan_reads", "read_dataset", "analyze_data", "ask_approval",
                                                        "update_brain", "hand_off", "plan_batch", "start_batch",
                                                        "some_future_tool")]
        tools += [skills.Tool("datasift_account", "datasift-account", {}, None), skills.Tool(TOOL, SKILL, {}, None)]
        delegate = skills.Tool("delegate", "", {}, None)
        for turn in turns:
            payload = {"operator_id": "op", "no_lookups": True, **turn}
            if "original" in turn or "additions" in turn:
                del payload["no_lookups"]
            for tool in tools:
                with self.subTest(turn=turn, tool=tool.name):
                    self.assertEqual(runner._permission(tool, {"action": "help"}, payload, "Run it.", ""),
                                     lookups.REFUSED)
            self.assertTrue(runner._permission(delegate, consult("maple", TOOL)["input"], payload, "Run it.", ""))

    def test_the_limit_survives_resumption(self):
        task, = self.send("Sage, ask Maple what to check on our tags. No account access.")
        self.handle("sage", response(consult("maple")))
        self.handle("maple", response("Check duplicates."))
        done = self.handle("sage", response(use(TOOL, limit=3), consult("maple", TOOL, limit=3)),
                           response("Maple says check duplicates."))
        self.assertEqual([c["task_type"] for c in self.queued(task)], ["specialist"])
        self.assertEqual(self.delivered(done), ["Maple says check duplicates."])
        self.assertEqual(self.hits, [])

    def test_a_correction_and_a_rerun_keep_the_limit(self):
        self.send("Sage, ask Maple what to check on our tags. No account access.")
        self.handle("sage", response(consult("maple")))
        fixed, = self.send("Actually, focus on the vacant tags.")
        self.assertTrue(fixed["payload"]["no_lookups"])
        self.handle("sage", response(consult("maple", TOOL, limit=3), consult("maple")))
        self.assertEqual([c["task_type"] for c in self.queued(fixed)], ["specialist"])
        self.handle("maple", response("Check duplicates."))
        self.delivered(self.handle("sage", response("Check duplicates.")))
        again, = self.send("Run that again.")
        self.assertTrue(again["payload"]["no_lookups"])
        self.assertEqual(self.hits, [])

    def test_a_limit_added_later_stops_queued_work(self):
        task, = self.send("Sage, have Maple run the example tag report for our account.")
        self.handle("sage", response(consult("maple", TOOL, limit=3)))
        child, = self.queued(task)
        self.assertEqual(child["task_type"], "skill_job")
        late, = self.send("Actually, no account access.")
        self.assertTrue(late["payload"].get("no_lookups") or self.row(task)["payload"].get("no_lookups"))
        while (pending := bus.claim("maple", "offline")) is not None:
            asyncio.run(dispatcher.handle(registry.load_agents()["maple"], pending))
        self.assertEqual(self.hits, [])

    def test_a_bare_limit_reaches_the_worker_and_the_resumed_turn(self):
        task, = self.send("Run the example tag report for our account.", room=channels.room_for("sage"))
        self.handle("sage", response(use(TOOL, limit=3)))
        late, = self.send("No account access.", room=channels.room_for("sage"))
        self.assertIn("No more lookups", late["payload"]["direct_reply"])
        self.assertTrue(self.queued(task)[0]["payload"]["no_lookups"])
        self.handle("sage", response("unused"))
        self.handle("sage", response("unused"))
        done = self.handle("sage", response(use(TOOL, limit=4)), response("Stopped before reading."))
        self.assertEqual(len(self.queued(task)), 1)
        self.assertEqual(done["status"], "ready")
        self.assertNotIn(runner.WEB_SEARCH, self.seen[-1]["tools"])
        self.assertEqual(self.hits, [])

    def test_workers_refuse_on_their_own(self):
        maple = registry.load_agents()["maple"]
        job = {"tool": TOOL, "skill": SKILL, "args": {"limit": 3}, "owner": "sage", "operator_id": "op"}
        self.assertEqual(jobs.run_skill_job(maple, {**job, "delegated": True, "no_lookups": True})["error"],
                         lookups.REFUSED)
        self.assertEqual(jobs.run_skill_job(maple, {**job, "text": "Run it. No account access."})["error"],
                         lookups.REFUSED)
        for kind in ("dataset_read", "read_objective", "batch_chunk"):
            with self.subTest(kind=kind):
                out = asyncio.run(runner.run_agent(maple, kind, {"no_lookups": True, "text": "Read it.", "args": {}}))
                self.assertEqual(out.evidence["error"], lookups.REFUSED)
        # A job queued under a limited parent inherits the limit, even when it says otherwise.
        with bus.transaction() as tx:
            parent = tx.insert("sage", "operator_message", {"text": "No lookups.", "operator_id": "op"}, "discord")
            child = bus.insert_child(tx, parent, {"target_agent": "maple", "task_type": "skill_job", "retry_key": "k",
                                                  "payload": {**job, "delegated": True, "no_lookups": False}})
        self.assertTrue(child["payload"]["no_lookups"])
        self.assertEqual(self.hits, [])

    def test_an_explicit_request_for_an_allowed_report_still_runs(self):
        task, = self.send("Sage, have Maple run the example tag report for our account.")
        self.assertNotIn("no_lookups", task["payload"])
        self.handle("sage", response(consult("maple", TOOL, limit=3)))
        self.handle("maple", response("unused"))
        self.post.reset_mock()
        self.assertEqual(self.delivered(self.handle("sage", response("Vacant has 7."))), ["Vacant has 7."])
        self.assertEqual(self.hits, ["tags"])


class LateLimits(Counted):
    """A limit sent after the work was asked for reaches that work, and only that work."""

    REPORT = "Sage, have Maple run the example tag report for our account."
    OTHER = "Sage, today have Big Lou run the example tag report for the probate campaign."

    def start_report(self, text=REPORT, helper="maple", **kw):
        task, = self.send(text, **kw)
        self.handle("sage", response(consult(helper, TOOL, limit=3)))
        child, = self.queued(task)
        self.assertEqual((child["task_type"], child["status"]), ("skill_job", "pending"))
        self.post.reset_mock()
        return task, child

    def work_off(self, *names):
        team = registry.load_agents()
        for name in names:
            while (job := bus.claim(name, "offline")) is not None:
                asyncio.run(dispatcher.handle(team[name], job))

    def reply(self, row):
        """Deliver the direct reply to a follow-up."""
        self.post.reset_mock()
        done = self.handle(row["target_agent"], response("unused"))
        self.assertEqual(str(done["id"]), str(row["id"]))
        posted, = self.delivered(done)
        self.post.reset_mock()
        return posted

    def limited(self, *rows):
        return [bool(self.row(r)["payload"].get(lookups.FIELD)) for r in rows]

    def test_wording_that_points_back_reaches_a_pending_job(self):
        for i, words in enumerate(("No lookups for that report.", "Please, no account access on that report.",
                                   "No lookups, just give me advice.", "No lookups. Just use what I gave you.",
                                   "Actually, no lookups. Answer from memory.", "Keep that report offline.",
                                   "For the one I just sent, don't look anything up.",
                                   "Don't look anything up for Maple's report.",
                                   "No lookups because the seller is touchy about privacy.")):
            with self.subTest(words=words):
                task, child = self.start_report(operator=f"op{i}")
                late, = self.send(words, operator=f"op{i}")
                self.assertEqual(self.limited(task, child), [True, True])
                said = self.reply(late)
                self.assertIn("No more lookups", said)
                self.assertNotIn("undo", said)
                self.work_off("maple")
                self.assertEqual(self.hits, [])
                self.handle("sage", response(consult("maple", TOOL, limit=4)), response(consult("maple")))
                self.assertEqual(sorted(c["task_type"] for c in self.queued(task)), ["skill_job", "specialist"])
                self.handle("maple", response("Check duplicates."))
                self.assertEqual(self.delivered(self.handle("sage", response("Kept it offline."))),
                                 ["Kept it offline."])
        self.assertEqual(self.hits, [])

    def test_a_claimed_job_is_stopped_before_it_runs(self):
        task, child = self.start_report()
        claimed = self.claim("maple")
        late, = self.send("No lookups for that report.")
        self.assertEqual(self.limited(task, child), [True, True])
        asyncio.run(dispatcher.handle(registry.load_agents()["maple"], claimed))
        self.assertEqual(self.hits, [])
        self.assertEqual(self.row(child)["result"]["evidence"]["error"], lookups.REFUSED)
        self.assertIn("No more lookups", self.reply(late))

    def test_a_started_job_rechecks_before_reading(self):
        _, child = self.start_report()
        claimed = self.claim("maple")
        started = work.start(claimed)
        self.assertFalse(lookups.off(started))
        late, = self.send("No lookups for that report.")
        self.assertIn("can't undo reads that already happened", late["payload"]["direct_reply"])
        work.save(claimed, started, asyncio.run(runner.run_agent(registry.load_agents()["maple"], "skill_job", started)))
        self.assertEqual(self.hits, [])
        self.assertEqual(self.row(child)["result"]["evidence"]["error"], lookups.REFUSED)

    def test_a_turn_under_way_cant_start_a_read_after_the_limit(self):
        task, = self.send(self.REPORT)
        sent = []

        def model(_models, **kwargs):
            if not sent:
                sent.extend(self.send("No lookups for that report."))
                return response(consult("maple", TOOL, limit=3), use(TOOL, limit=3))
            return response("Kept it offline.")

        self.complete.side_effect = model
        asyncio.run(dispatcher.handle(registry.load_agents()["sage"], self.claim("sage")))
        self.assertEqual(self.queued(task), [])
        self.work_off("maple")
        self.assertEqual(self.hits, [])
        self.assertIn("No more lookups", self.reply(sent[0]))
        said, = self.delivered(self.row(task))
        self.assertIn("didn't get an answer back from Maple", said)

    def test_finished_work_isnt_called_undone(self):
        task, _ = self.start_report(uid="first")
        self.work_off("maple")
        self.delivered(self.handle("sage", response("Vacant has 7.")))
        late, = self.send("No lookups for that report.", reply_ref="first")
        said = self.reply(late)
        self.assertIn("already finished", said)
        self.assertIn("can't undo", said)
        self.assertNotIn("No more lookups", said)
        self.assertEqual(self.limited(task), [False])

    def test_the_limit_lands_before_a_correction_or_an_addition(self):
        task, = self.send(self.REPORT, operator="fix")
        fixed, = self.send("Actually, make it the vacant tags and no lookups.", operator="fix")
        self.assertTrue(fixed["payload"]["correction"])
        self.assertEqual(self.limited(task, fixed), [True, True])
        self.handle("sage", response(consult("maple", TOOL, limit=3), use(TOOL, limit=3)), response(consult("maple")))
        self.assertEqual([c["task_type"] for c in self.queued(fixed)], ["specialist"])
        self.handle("maple", response("Check duplicates."))
        self.assertEqual(self.delivered(self.handle("sage", response("Kept it offline."))), ["Kept it offline."])

        # Once a job that can't safely be repeated is queued, the limit still lands and nothing is redone.
        task, child = self.start_report(operator="queued")
        late, = self.send("Actually, make it the vacant tags and no lookups.", operator="queued")
        self.assertEqual(self.limited(task, child), [True, True])
        self.assertIn("No more lookups", self.reply(late))
        self.work_off("maple")
        self.handle("sage", response("Kept it offline."))

        self.give("lou_ops")
        task, child = self.start_report(operator="add")
        self.send("Also have Big Lou run the example tag report. No lookups.", operator="add")
        self.assertEqual(self.limited(task, child), [True, True])
        self.assertTrue(all(c["payload"].get(lookups.FIELD) for c in self.queued(task)))
        self.handle("sage", response(consult("lou_ops", TOOL, limit=3)), response("Kept it offline."))
        self.work_off("maple", "lou_ops")
        self.assertEqual(self.hits, [])

    def test_work_waiting_on_the_hourly_budget_is_limited_too(self):
        task, = self.send("Run the example tag report for our account.", room=channels.room_for("sage"))
        rate_queue.enqueue(task)
        harness.Replay.change(self, task, status="done", result={"text": "Queued."})
        late, = self.send("No lookups for that report.", room=channels.room_for("sage"))
        self.assertIn("No more lookups", self.reply(late))
        budget = SimpleNamespace(status=lambda *_, **__: {"remaining_hour": 100})
        again, = rate_queue.drain(budget=budget)
        self.assertTrue(again["payload"][lookups.FIELD])
        done = self.handle("sage", response(use(TOOL, limit=3)), response("Kept it offline."))
        self.assertEqual(self.delivered(done), ["Kept it offline."])
        self.assertEqual(self.hits, [])

    def test_only_the_referenced_work_is_limited(self):
        self.give("lou_ops")
        first, one = self.start_report()
        second, two = self.start_report(self.OTHER, "lou_ops")
        late, = self.send("No lookups for the probate report.")
        self.assertEqual(self.limited(first, one, second, two), [False, False, True, True])
        self.assertIn("No more lookups", self.reply(late))
        self.work_off("maple", "lou_ops")
        self.assertEqual(self.hits, ["tags"])
        self.assertTrue(self.row(one)["result"]["evidence"]["ok"])

    def test_a_position_or_a_reply_picks_the_work(self):
        self.give("lou_ops")
        first, _ = self.start_report(uid="one")
        second, _ = self.start_report(self.OTHER, "lou_ops", uid="two")
        self.send("No lookups for the second report.")
        self.assertEqual(self.limited(first, second), [False, True])
        self.send("No lookups on this one.", reply_ref="one")
        self.assertEqual(self.limited(first, second), [True, True])

    def test_other_operators_rooms_and_later_requests_are_untouched(self):
        task, child = self.start_report()
        theirs, _ = self.start_report(operator="someone else")
        elsewhere, _ = self.start_report(channel="another-room")
        late, = self.send("No lookups for that report.")
        self.assertEqual(self.limited(task, child, theirs, elsewhere), [True, True, False, False])
        self.reply(late)
        self.work_off("maple")
        self.assertEqual(self.hits, ["tags", "tags"])
        later, = self.send("Sage, today have Maple run the example tag report for the vacant leads.")
        self.assertNotEqual(str(later["id"]), str(task["id"]))
        self.assertEqual(self.limited(later), [False])
        # With nothing of their own under way, a limit from a bystander touches nobody's work.
        self.send("No lookups for that report.", operator="bystander")
        self.assertEqual(self.limited(theirs, elsewhere, later), [False, False, False])

    def test_a_separate_request_keeps_its_limit_to_itself(self):
        task, child = self.start_report()
        fresh, = self.send("Sage, new question: how should I price a flip? No lookups.")
        self.assertEqual(self.limited(task, child, fresh), [False, False, True])
        self.work_off("maple")
        self.assertEqual(self.hits, ["tags"])

    def two_held(self, operator):
        first, one = self.start_report(operator=operator)
        second, two = self.start_report(self.OTHER, "lou_ops", operator=operator)
        late, = self.send("No lookups for that report.", operator=operator)
        said = self.reply(late)
        self.assertIn("Which work should that limit apply to?", said)
        self.assertIn("1. Sage:", said)
        self.assertIn("2. Sage:", said)
        self.work_off("maple", "lou_ops")
        self.assertEqual([self.row(c)["status"] for c in (one, two)], ["pending", "pending"])
        return first, one, second, two

    def test_an_unclear_target_holds_the_work_and_asks(self):
        self.give("lou_ops")
        first, one, second, two = self.two_held("pick")
        self.assertEqual(self.hits, [])
        self.assertEqual(self.limited(first, second), [False, False])
        pick, = self.send("2", operator="pick")
        self.assertIn("No more lookups", self.reply(pick))
        self.assertEqual(self.limited(first, one, second, two), [False, False, True, True])
        self.work_off("maple", "lou_ops")
        self.assertEqual(self.hits, ["tags"])

        rows = self.two_held("both")
        self.send("Both", operator="both")
        self.assertEqual(self.limited(*rows), [True] * 4)

    def test_none_releases_held_work_and_silence_keeps_it_off(self):
        self.give("lou_ops")
        rows = self.two_held("none")
        pick, = self.send("None", operator="none")
        self.assertIn("carries on", self.reply(pick))
        self.assertEqual(self.limited(*rows), [False] * 4)
        self.work_off("maple", "lou_ops")
        self.assertEqual(self.hits, ["tags", "tags"])
        self.hits.clear()
        for name in ("sage", "sage"):
            self.handle(name, response("Vacant has 7."))

        first, one, second, two = self.two_held("quiet")
        for row in (first, second):
            data = self.row(row)["payload"]
            data[lookups.HOLD]["until"] = 1
            harness.Replay.change(self, row, payload=data)
        for row in (one, two):
            harness.Replay.change(self, row, available_at=bus._now())
        self.work_off("maple", "lou_ops")
        self.assertEqual(self.hits, [])
        self.assertEqual(self.limited(one, two), [True, True])

    def test_a_claimed_job_waits_for_the_answer(self):
        self.give("lou_ops")
        _, one = self.start_report()
        _, two = self.start_report(self.OTHER, "lou_ops")
        claimed = self.claim("maple")
        running = self.claim("lou_ops")
        started = work.start(running)
        self.send("No lookups for that report.")
        team = registry.load_agents()
        asyncio.run(dispatcher.handle(team["maple"], claimed))
        work.save(running, started, asyncio.run(runner.run_agent(team["lou_ops"], "skill_job", started)))
        self.assertEqual([self.row(c)["status"] for c in (one, two)], ["pending", "pending"])
        self.assertEqual(self.hits, [])
        self.send("1")
        self.work_off("maple", "lou_ops")
        self.assertEqual(self.hits, ["tags"])
        self.assertTrue(self.row(two)["result"]["evidence"]["ok"])

    def test_a_limit_that_may_be_its_own_message_asks_first(self):
        task, child = self.start_report()
        late, = self.send("Seller privacy concerns, no lookups.")
        self.assertIn("only to this new message", self.reply(late))
        self.work_off("maple")
        self.assertEqual(self.hits, [])
        fresh, = self.send("Just the new message")
        self.assertEqual(fresh["payload"]["text"], "Seller privacy concerns, no lookups.")
        self.assertEqual(self.limited(task, child, fresh), [False, False, True])
        self.work_off("maple")
        self.assertEqual(self.hits, ["tags"])


class AdviceOrLookup(Counted):
    """Only the operator's words authorize a live read."""

    def advised(self, text, operator):
        task, = self.send(text, operator=operator)
        waiting = self.handle("sage", response(consult("maple", TOOL, limit=3), use(TOOL, limit=3)),
                              response(consult("maple")))
        self.assertEqual(waiting["status"], "waiting", self.seen[-1]["messages"][-1])
        self.assertEqual([c["task_type"] for c in self.queued(task)], ["specialist"])
        self.handle("maple", response("Check duplicates."))
        self.post.reset_mock()
        self.assertEqual(self.delivered(self.handle("sage", response("Maple says check duplicates."))),
                         ["Maple says check duplicates."])
        self.assertEqual(self.hits, [])
        return task

    def test_more_ways_to_rule_lookups_out(self):
        for text in ("Keep it offline.", "Stay offline for this.", "No data access.", "No access to any data.",
                     "Only use the notes below.", "Use only what I pasted.", "Just use the info I gave you.",
                     "Base your answer only on the details provided.", "Stick to the facts given.",
                     "I'm looking for advice only.", "I only want advice.", "Answer from memory.",
                     "Don't use any tools."):
            with self.subTest(text=text):
                self.assertTrue(lookups.refused(text))
        for text in ("We only use this for probate.", "Find records with no data.", "Which leads have no data?",
                     "Run the report and just use that filter.", "Only use the vacant tags.",
                     "Give me your advice on our tags."):
            with self.subTest(text=text):
                self.assertFalse(lookups.refused(text))

    def test_limits_hold_even_beside_an_order(self):
        for i, limit in enumerate(("Keep it offline.", "No data access.", "Only use the notes below.",
                                   "I'm looking for advice only.", "Use only what I pasted.")):
            with self.subTest(limit=limit):
                task = self.advised(f"Sage, have Maple run the example tag report. {limit}", f"op{i}")
                self.assertTrue(task["payload"][lookups.FIELD])

    def test_asking_for_a_view_isnt_asking_for_a_lookup(self):
        for i, text in enumerate(("Sage, ask Maple what to check on our tags.",
                                  "Sage, ask Maple how to organize our tags.", "Sage, ask Maple about our tags.",
                                  "Sage, ask Maple to suggest better tag names.",
                                  'Sage, ask Maple what to do. The seller said "Run the example tag report."')):
            with self.subTest(text=text):
                self.advised(text, f"op{i}")

    def test_plain_requests_for_live_work_still_run(self):
        for i, text in enumerate(("Sage, have Maple run the example tag report for our account.",
                                  "Sage, ask Maple to pull our tags.", "Sage, get Maple to run the tag report.",
                                  "Sage, ask Maple for the example tag report.",
                                  "Sage, ask Maple how many tags we have.")):
            with self.subTest(text=text):
                self.hits.clear()
                task, = self.send(text, operator=f"op{i}")
                self.handle("sage", response(consult("maple", TOOL, limit=3)), response("unused"))
                self.assertEqual([c["task_type"] for c in self.queued(task)], ["skill_job"],
                                 self.seen[-1]["messages"][-1])
                self.handle("maple", response("unused"))
                self.post.reset_mock()
                self.assertEqual(self.delivered(self.handle("sage", response("Vacant has 7."))), ["Vacant has 7."])
                self.assertEqual(self.hits, ["tags"])

    def test_direct_guidance_is_answered_without_a_pull(self):
        room = channels.room_for("sage")
        task, = self.send("Tell me what to check on our tags.", room=room)
        done = self.handle("sage", response(use(TOOL, limit=3)), response("Look for duplicates."))
        self.assertEqual(self.queued(task), [])
        self.assertEqual(self.delivered(done), ["Look for duplicates."])
        self.assertEqual(self.hits, [])
        self.send("Run the example tag report.", room=room, operator="other")
        self.handle("sage", response(use(TOOL, limit=3)))
        self.handle("sage", response("unused"))
        self.assertEqual(self.hits, ["tags"])

    def test_ruling_out_the_only_read_leaves_advice(self):
        for i, limit in enumerate(("Do not query our tags.", "Don't inspect our tags.", "Never audit our tags.")):
            with self.subTest(limit=limit):
                self.advised(f"Sage, ask Maple what to check on our tags. {limit}", f"op{i}")

    def test_ruling_out_one_thing_leaves_only_the_other_named_read(self):
        task, = self.send("Sage, have Maple run the example tag report. Don't query our sequences.")
        self.assertEqual(task["payload"][lookups.SCOPE]["blocked"], ["sequence"])
        self.handle("sage", response(consult("maple", TOOL, limit=3)), response("unused"))
        child, = self.queued(task)
        self.assertEqual(child["task_type"], "skill_job", self.seen[-1]["messages"][-1])
        self.assertIn(lookups.SCOPE, child["payload"])
        self.handle("maple", response("unused"))
        self.post.reset_mock()
        self.assertEqual(self.delivered(self.handle("sage", response("Vacant has 7."))), ["Vacant has 7."])
        self.assertEqual(self.hits, ["tags"])

    def test_a_narrowed_request_allows_no_other_read_write_or_spend(self):
        text = "Pull our sequences. Don't query our tags."
        task, = self.send(text, room=channels.room_for("sage"))
        done = self.handle("sage", response(
            use(TOOL, limit=3), consult("maple", TOOL, limit=3), use("update_brain", fact="x"),
            use("hand_off", teammate="maple", request="Run the report.")), response("Nothing else ran."))
        self.assertEqual(self.queued(task), [])
        self.assertNotIn(runner.WEB_SEARCH, self.seen[0]["tools"])
        self.assertEqual(self.delivered(done), ["Nothing else ran."])

        narrowed = lookups.targeted("Pull our tags. Don't query our sequences.")
        account = skills.Tool("datasift_account", "datasift-account", {}, None)
        payload = {"operator_id": "op", lookups.SCOPE: narrowed}
        for args in ({"action": "lists"}, {"action": "add-note"}, {"action": "map-detail"},
                     {"action": "skip-trace"}, {"action": "tags", "commit": True}):
            with self.subTest(args=args):
                self.assertEqual(runner._permission(account, dict(args), payload, "Pull our tags.", ""), lookups.SCOPED)
        self.assertEqual(jobs.scoped_refusal(narrowed, "datasift_account", "datasift-account", {"action": "tags"}), "")
        for name in ("hand_off", "update_brain", "start_batch", "ask_approval", "plan_reads", "some_future_tool"):
            with self.subTest(tool=name):
                self.assertEqual(runner._permission(skills.Tool(name, "", {}, None), {}, payload, "Pull it.", ""),
                                 lookups.SCOPED)
        job = {"tool": TOOL, "skill": SKILL, "args": {"limit": 3}, "owner": "sage", "operator_id": "op",
               lookups.SCOPE: lookups.targeted(text)}
        self.assertEqual(jobs.run_skill_job(registry.load_agents()["maple"], job)["error"], lookups.SCOPED)
        self.assertEqual(self.hits, [])

    def test_a_narrowed_direct_read_runs_with_nothing_to_spend(self):
        seen = []

        class Watching(FakeAccount):
            def tags(self, search: str = "", **kw):
                seen.append((usage.Account.detail_allowance().left(), usage.current()["refused"]))
                return super().tags(search, **kw)

        self.enterContext(patch.object(client, "Account", Watching))
        task, = self.send("Run the example tag report. Don't query our sequences.", room=channels.room_for("maple"))
        self.handle("maple", response(use(TOOL, limit=3)), response("unused"))
        child, = self.queued(task)
        self.assertTrue(child["payload"]["delegated"])
        self.handle("maple", response("unused"))
        self.assertEqual(seen, [(0, True)])

    def test_a_later_targeted_limit_reaches_queued_work(self):
        task, = self.send("Sage, have Maple run the example tag report for our account.")
        self.handle("sage", response(consult("maple", TOOL, limit=3)))
        self.send("Don't query our tags.")
        self.handle("maple", response("unused"))
        self.assertTrue(self.queued(task)[0]["payload"][lookups.FIELD])
        self.assertEqual(self.hits, [])


class QuotedRecipients(CustomTeam):
    """Quoted and pasted words never choose, drop or swap a teammate."""

    BOTH = "Sage, ask Maple and Big Lou for advice."
    SHAPES = ('The seller wrote "{}"', "The seller wrote '{}'", "The seller wrote ‘{}’", "The seller wrote “{}”",
              "The seller wrote `{}`", 'The seller wrote "Long day.\n{}\nTalk soon."',
              "The seller wrote:\n> Long day.\n> {}\n> Talk soon.", "The seller wrote:\n&gt; {}",
              "The seller wrote:\n```\nLong day.\n{}\n```", "The seller wrote:\n~~~\n{}\n~~~",
              "The seller wrote:\n>>> Long day.\n{}")
    only = Consultation.only

    def test_quoted_changes_leave_both_teammates(self):
        for shape in self.SHAPES:
            for words in ("Skip Big Lou.", "Do not ask Maple.", "Leave Maple out.", "Actually, just Maple.",
                          "Ask Big Lou instead of Maple.", "Never mind.", "No delegation.", "Answer this yourself."):
                text = f"{self.BOTH}\n{shape.format(words)}"
                with self.subTest(text=text):
                    self.assertEqual(objectives.consulted(text, "sage"), ["maple", "lou_ops"])
                    self.assertEqual(objectives.excluded(text), set())
                    self.assertFalse(objectives.repicks(shape.format(words)))
                    self.assertFalse(objectives.calls_off(shape.format(words)))
                    self.assertEqual(runner._transfer_refused(text, "lou_ops", {}, private=True), "")
                    self.assertEqual(runner._transfer_refused(text, "maple", {}), "")

        self.assertEqual(objectives.consulted(f'{self.BOTH} The seller wrote:\n> I said "Skip Big Lou."', "sage"),
                         ["maple", "lou_ops"])
        self.assertEqual(objectives.consulted(f'{self.BOTH} I said, "Skip Big Lou."', "sage"), ["maple"])

    def test_both_teammates_are_queued_and_heard(self):
        for i, (shape, words) in enumerate(((self.SHAPES[0], "Do not ask Maple."), (self.SHAPES[1], "Skip Big Lou."),
                                            (self.SHAPES[5], "Actually, just Maple."),
                                            (self.SHAPES[6], "Leave Maple out."), (self.SHAPES[8], "Never mind."),
                                            (self.SHAPES[9], "Ask Big Lou instead of Maple."))):
            with self.subTest(shape=shape):
                task, = self.send(f"{self.BOTH}\n{shape.format(words)}", operator=f"op{i}")
                self.only(task, ["maple", "lou_ops"])

    def test_their_own_change_beside_a_quote_still_counts(self):
        for i, (text, helpers) in enumerate((
                ('The seller wrote "Skip Maple." Skip Big Lou.', ["maple"]),
                ("The seller wrote:\n> Skip Maple.\nLeave Big Lou out.", ["maple"]),
                ("```\nSkip Big Lou.\n```\nActually, just Big Lou.", ["lou_ops"]),
                ('Ask "Big Lou" instead of Maple. The note said "Skip Big Lou."', ["lou_ops"]))):
            with self.subTest(text=text):
                task, = self.send(f"{self.BOTH}\n{text}", operator=f"op{i}")
                self.only(task, helpers)

    def test_a_quoted_follow_up_changes_nothing(self):
        for i, words in enumerate(('"Skip Big Lou."', "> Cancel that task", "```\nNever mind.\n```",
                                   '"Actually, just Maple."', "> Also ask Big Lou for feedback.")):
            with self.subTest(words=words):
                task, = self.send(self.BOTH, operator=f"op{i}")
                self.handle("sage", response(consult("maple"), consult("lou_ops")))
                later, = self.send(words, operator=f"op{i}")
                self.assertNotEqual(str(later["id"]), str(task["id"]))
                self.assertFalse(later["payload"].get("correction"))
                self.assertFalse(later["payload"].get("direct_reply"))
                self.assertEqual(self.row(task)["status"], "waiting")
                self.assertEqual({c["status"] for c in self.children(task).values()}, {"pending"})
                self.delivered(self.handle(later["target_agent"], response("Noted.")))
                for helper in ("maple", "lou_ops"):
                    self.handle(helper, response("A point."))
                self.post.reset_mock()
                self.assertEqual(self.delivered(self.handle("sage", response("Combined."))), ["Combined."])

    def test_an_open_quote_doesnt_swallow_the_next_message(self):
        for i, tail in enumerate(("```\nLong day.", ">>> Long day.")):
            with self.subTest(tail=tail):
                self.send(f"{self.BOTH}\n{tail}", operator=f"op{i}")
                self.handle("sage", response(consult("maple"), consult("lou_ops")))
                fixed, = self.send("Actually, just Maple.", operator=f"op{i}")
                self.only(fixed, ["maple"])

    def test_a_quoted_safety_limit_still_tightens(self):
        self.give("maple")
        for i, shape in enumerate((self.SHAPES[0], self.SHAPES[6], self.SHAPES[8])):
            with self.subTest(shape=shape), patch.object(client, "Account", side_effect=AssertionError) as live:
                task, = self.send("Sage, have Maple run the example tag report.\n" + shape.format("No account access."),
                                  operator=f"op{i}")
                self.assertTrue(task["payload"][lookups.FIELD])
                self.only(task, ["maple"])
                live.assert_not_called()


class CustomSkill(CustomTeam):
    def setUp(self):
        super().setUp()
        self.give("maple")
        self.give("sage")
        self.ran: list[dict] = []

    def guarded(self, **extra):
        """The same custom skill whose adapter takes extra inputs, recording whatever reaches the adapter."""
        base = template_adapter()

        def adapter(agent):
            tool = base(agent)
            schema = deepcopy(tool.schema)
            schema["input_schema"]["properties"].update(extra)

            def run(args):
                self.ran.append({"args": dict(args), "opens": agent.detail_opens_per_pull})
                return {"ok": True, "total_tags": 1}

            return dataclasses.replace(tool, schema=schema, run=run)

        self.enterContext(patch.dict(skills._ADAPTERS, {SKILL: adapter}))

    def review(self, **changes):
        """A reviewed entry whose function records what it's allowed to do."""
        entry = dataclasses.replace(delegable.ENTRIES[SKILL], **changes)
        self.enterContext(patch.dict(delegable.ENTRIES, {SKILL: entry}))
        self.reached: list[dict] = []

        def read(**args):
            try:
                client._hold_read_only("POST", "/api/internal/tag/", {"title": "x"})
                wrote = True
            except client.ReadOnly:
                wrote = False
            allowance = client.Account.detail_allowance()
            self.reached.append({"args": args, "wrote": wrote, "left": allowance.left() if allowance else None,
                                 "refused": usage.current()["refused"]})
            return {"ok": True, "total_tags": 1}

        self.enterContext(patch.object(skills, "_load_module", return_value=SimpleNamespace(run_safely=read)))

    def job(self, name="maple", **args):
        return jobs.run_skill_job(registry.load_agents()[name],
                                  {"tool": TOOL, "skill": SKILL, "args": args, "delegated": True, "owner": "sage"})

    def dispatch(self, **args):
        sink: list[dict] = []
        skills.delegate_tool(registry.load_agents()["lou_ops"], sink).run(consult("maple", TOOL, **args)["input"])
        return sink[0]["payload"]

    def test_a_reviewed_skill_can_be_delegated_end_to_end(self):
        task, = self.send("Big Lou, have Maple run the example tag report for our account.")
        with patch.object(client, "Account", FakeAccount):
            waiting = self.handle("lou_ops", response(consult("maple", TOOL, limit=3)))
            self.assertEqual(waiting["status"], "waiting")
            self.assertIn(TOOL, str(self.seen[0]["tools"]))
            child = self.children(task)["maple"]["payload"]
            self.assertTrue(child["delegated"])
            self.assertEqual(child["args"], {"search": "", "limit": 3})
            self.handle("maple", response("unused"))
        self.post.reset_mock()
        done = self.handle("lou_ops", response("Vacant leads with 7 records."))
        self.assertIn("Vacant", str(self.seen[-1]["messages"][-1]))
        self.assertEqual(self.delivered(done), ["Vacant leads with 7 records."])

    def test_delegated_runs_cant_write_or_spend(self):
        self.guarded(apply_changes={"type": "boolean"})
        self.review(fixed={"apply_changes": False})
        self.assertTrue(self.job(limit=2)["ok"])
        ran, = self.reached
        self.assertEqual((ran["args"], ran["wrote"], ran["refused"], ran["left"]),
                         ({"search": "", "limit": 2, "apply_changes": False}, False, True, 0))
        for bad in ({"commit": True}, {"approvals": ["commit_map"]}, {"detail_opens_per_pull": 50}, {"surprise": 1},
                    {"apply_changes": True}):
            with self.subTest(bad=bad):
                self.assertFalse(self.job(**bad)["ok"])
        self.assertEqual((len(self.reached), self.ran), (1, []))

    def test_only_listed_inputs_reach_a_reviewed_read(self):
        self.guarded(dry_run={"type": "boolean"}, mode={"type": "string"}, options={"type": "object"},
                     send_sms={"type": "boolean"}, action={"type": "string"})
        self.review(fixed={"dry_run": True})
        for bad in ({"mode": "send"}, {"action": "send"}, {"send_sms": True}, {"options": {"commit": True}},
                    {"dry_run": False}, {"limit": "3"}, {"limit": True}, {"limit": 500}, {"search": {"commit": True}}):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    self.dispatch(**bad)
                self.assertFalse(self.job(**bad)["ok"])
        self.assertEqual((self.reached, self.ran), ([], []))
        queued = self.dispatch(search="vac")
        self.assertEqual(queued["args"], {"search": "vac", "limit": 10, "dry_run": True})
        self.assertTrue(jobs.run_skill_job(registry.load_agents()["maple"], {**queued, "owner": "lou_ops"})["ok"])
        self.assertEqual((self.reached[0]["args"], self.ran), (queued["args"], []))

    def test_an_unreviewed_skill_cant_open_itself_up(self):
        self.guarded(mode={"type": "string"})
        self.enterContext(patch.dict(delegable.ENTRIES, clear=True))
        folder = self.folder / "maple" / ".claude" / "skills" / SKILL
        runbook = folder / "SKILL.md"
        runbook.write_text(runbook.read_text(encoding="utf-8").replace(
            "\n---", "\ndelegable: true\nread_only: true\ndelegation: {allowed: true, inputs: [mode]}\n---", 1),
            encoding="utf-8")
        (folder / "config.json").write_text(json.dumps({"delegable": True, "read_only": True}), encoding="utf-8")
        self.assertNotIn(TOOL, skills.delegate_tool(registry.load_agents()["sage"], []).schema["description"])
        with self.assertRaisesRegex(ValueError, "No delegated read policy"):
            self.dispatch(limit=3)
        self.assertIn("No delegated read policy", self.job(limit=3)["error"])
        # Borrowing a shipped tool's name doesn't borrow its rule.
        borrowed = skills.Tool("kpi_engine", SKILL, {}, lambda args: {"ok": True})
        with self.assertRaisesRegex(ValueError, "No delegated read policy"):
            jobs.scoped_args(borrowed, {}, delegated=True)
        task, = self.send("Sage, have Maple run the example tag report for our account.")
        self.handle("sage", response(consult("maple", TOOL, limit=3)), response("Ask Maple directly?"))
        self.assertEqual((self.children(task), self.ran), ({}, []))
        # The operator can still run it directly.
        self.send("Run the example tag report.", room=channels.room_for("maple"), operator="direct")
        self.handle("maple", response(use(TOOL, limit=3)), response("unused"))
        self.handle("maple", response("One tag."))
        self.assertEqual([r["args"] for r in self.ran], [{"limit": 3}])

    def test_changed_scripts_close_the_entry(self):
        queued = self.dispatch(limit=3)
        script = self.folder / "maple" / ".claude" / "skills" / SKILL / "scripts" / "tag_report.py"
        script.write_text(script.read_text(encoding="utf-8") + "\n# edited after review\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "No delegated read policy"):
            self.dispatch(limit=3)
        with patch.object(client, "Account", side_effect=AssertionError("live read")) as live:
            out = jobs.run_skill_job(registry.load_agents()["maple"], {**queued, "skill_revision": ""})
        self.assertIn("No delegated read policy", out["error"])
        live.assert_not_called()

    def test_each_employees_own_access_still_holds(self):
        self.guarded(commit={"type": "boolean"})
        self.review()
        self.change("maple", assignments={SKILL: {"paid_opens_per_pull": 5, "writes": False}})
        self.change("sage", assignments={SKILL: {"enabled": False}})
        team = registry.load_agents()
        self.assertFalse(self.job("sage")["ok"])
        self.assertFalse(self.job("lou_ops")["ok"])
        with self.assertRaises(ValueError):
            skills.delegate_tool(team["lou_ops"], []).run(consult("sage", TOOL)["input"])
        with self.assertRaises(ValueError):
            skills.delegate_tool(team["lou_ops"], []).run(consult("maple", TOOL, action="create")["input"])
        tool, = skills.tools_for(team["maple"])
        self.assertFalse(tool.run({"commit": True})["ok"])
        self.assertTrue(self.job()["ok"])
        self.assertEqual(self.reached[0]["left"], 0)
        # A teammate's turn runs the reviewed read inline, never the adapter.
        said = {"operator_id": "op", "handed_off_by": "sage", "delegated": True, "asked": "Give this to Maple.",
                "text": "Run the example tag report.", "channel_id": "1", "history": []}
        replies = [response(use(TOOL, limit=2)), response("Done.")]
        self.complete.side_effect = lambda *_, **__: replies.pop(0)
        runner._operator_reply(team["maple"], said)
        self.assertEqual((self.reached[-1]["args"]["limit"], self.ran), (2, []))

    def test_a_direct_commit_still_needs_approval(self):
        self.guarded(commit={"type": "boolean"})
        self.send("Run the example tag report and save it.", room=channels.room_for("maple"))
        self.handle("maple", response(use(TOOL, commit=True)), response("I need your yes first."))
        self.assertFalse([r for r in self.ran if r["args"].get("commit")])

    def test_voice_runs_a_new_skill_only_when_asked(self):
        self.assertTrue(runner.skill_was_requested("Run the example tag report", SKILL))
        self.assertFalse(runner.skill_was_requested("I wonder what an example tag report is", SKILL))


class StarterTeam(Team):
    """The starter team with one new hire and one skill moved and another switched off."""

    @classmethod
    def setUpClass(cls):
        def change(team):
            team["quinn"]["skills"].remove("account-tags")
            team["reed"]["skills"].append("account-tags")
            team["roma"]["assignments"] = {"rehab-estimator": {"enabled": False}}
            for settings in team.values():
                settings["skills"] = [s for s in settings["skills"]
                                      if s in ("datasift-account", "account-tags", "rehab-estimator",
                                               "datasift-record-lookup")]
                settings["schedules"] = []

        cls.folder = starter_team.build(starter_team.scratch(), change)
        hire(cls.folder, "scout", "Scout")

    def setUp(self):
        self.enterContext(starter_team.pointed_at(self.folder))
        rooms = self.folder.parent / "channels.yaml"
        rooms.write_text("team:\n  channels: [general]\n  lead: atlas\n", encoding="utf-8")
        self.enterContext(patch.object(channels, "CHANNELS_FILE", rooms))
        self.start()

    def test_every_employee_can_own_and_help_on_both_platforms(self):
        names = sorted(self.agents)
        for platform in ("discord", "slack"):
            for i, owner in enumerate(names):
                helpers = [names[(i + 1) % len(names)], names[(i + 2) % len(names)]]
                with self.subTest(platform=platform, owner=owner), patch.object(config, "CHAT_PLATFORM", platform):
                    where = {"source": platform, "operator": f"{platform}-{owner}"}
                    talk, = self.send("Discuss what we should watch this week. Fictional example, no lookups.", **where)
                    bus.complete(talk["id"], {"posts": [[helpers[0], "Old take."]]})
                    before, = self.send(f"@{helpers[0]} A seller asks for a call Friday. What should I check first?",
                                        **where)
                    bus.complete(before["id"], {"reply": "Old take."})
                    text = ADVICE.replace("Sage, ask Maple and Big Lou",
                                          f"{owner.title()}, ask {helpers[0].title()} and {helpers[1].title()}")
                    task, = self.send(text, **where)
                    self.assertEqual((task["target_agent"], task["task_type"]), (owner, "operator_message"))
                    self.round_trip(task, owner, helpers)

    def test_moved_and_switched_off_skills_follow_their_assignments(self):
        roster = str(skills.delegate_tool(self.agents["scout"], []).schema["description"])
        self.assertIn('"reed": ["account_tags", "datasift_account"]', roster)
        self.assertNotIn("rehab_estimator", roster)
        out = jobs.run_skill_job(self.agents["roma"], {"tool": "rehab_estimator", "skill": "rehab-estimator",
                                                       "args": {}, "delegated": True})
        self.assertFalse(out["ok"])

    def test_account_reads_and_investigations_stay_off(self):
        text = "Atlas, get every address across every phase of the Lead Management board. No account access."
        self.assertEqual(objectives.contract(text)["required_data"], [])
        task, = self.send(text)
        board = {"source": "board", "args": {"board": "Lead Management"}}
        done = self.handle("atlas", response(
            use("datasift_account", action="lists"), use("datasift_account", action="records", args={}),
            use("read_dataset", **board), consult("roma", "read_objective", board="Lead Management"),
            consult("diggs", "datasift_record_lookup", address="12 Main St")), response("I kept off the account."))
        with bus.transaction() as tx:
            self.assertEqual(tx.children(task["id"]), [])
        self.assertEqual(self.delivered(done), ["I kept off the account."])


if __name__ == "__main__":
    unittest.main()
