"""Offline: lessons proposed in chat and decided through the delivered-question approval path.

Intake, the worker, delivery and approval are the real code on a custom team. Only the model is fake.
Set TEST_PG_URL to a disposable loopback database to repeat the same cases on Postgres.
Run: python scripts/test_lesson_chat.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "clients", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import test_shared_work as harness  # noqa: E402
from test_shared_work import response, use  # noqa: E402
from test_team_core import TOOL, CustomTeam, FakeAccount, client  # noqa: E402

from app import (brain, bus, channels, jobs, learning, lesson_access, lesson_chat, origin, registry,  # noqa: E402
                 runner, state, work)

LESSON = {"lesson": "Ask who signs before sending a second offer follow-up.",
          "why": "Second follow-ups stall when the wrong person has the offer.",
          "evidence": "Operator said 12 of 20 stalled offers had no signer named."}
FACT = "we only buy single family homes in Duval County"


class LessonChat(CustomTeam):
    def setUp(self):
        super().setUp()
        scratch = self.base / "brain"
        scratch.mkdir()
        self.enterContext(patch.object(brain, "_root", return_value=scratch))
        self.enterContext(patch.dict(os.environ, {
            "COMPANY_ID": "acme", "LEARNING_REVIEWERS": "op=Sales lead;boss=Operator",
            "LEARNING_ACTOR": "Sales lead", "DATASIFT_API_KEY": "offline-one"}))
        learning.ensure_identity(self.folder / "sage", "sage_stable", "Sales lead")
        self.n = 1000

    def _id(self):
        self.n += 1
        return str(self.n)

    def turn(self, text, *replies, who="sage", operator="op", deliver=True, **kw):
        task, = self.send(text, room=channels.room_for(who), operator=operator, uid=self._id(), **kw)
        self.assertEqual(task["task_type"], "operator_message")
        row = self.handle(who, *(replies or (response("Okay."),)))
        if deliver:
            self.post.return_value = self._id()
            self.delivered(row)
        return self.row(row)

    def result(self):
        return self.seen[-1]["messages"][-1]["content"][-1]

    def propose(self, **extra):
        row = self.turn("Propose a lesson from the offers we discussed.",
                        response(use("propose_lesson", **{**LESSON, **extra})), response("Here is one idea."))
        self.assertFalse(self.result()["is_error"], self.result())
        return row

    def agent(self, name="sage"):
        return registry.load_agents()[name]

    def kept(self, name="sage"):
        return [r["lesson"] for r in learning.approved_for(self.agent(name))]

    def facts(self):
        return [n["fact"] for n in state.get(learning.learned_key()) or []]

    def test_yes_saves_the_exact_lesson_for_that_employee(self):
        row = self.propose()
        self.assertIn(LESSON["lesson"], self.posted()[-1])
        self.assertNotIn("DataSift", row["result"]["question"]["text"])
        self.assertEqual(self.kept(), [])
        self.assertNotIn(LESSON["lesson"], learning.prompt_for(self.agent()))
        before = len(self.seen)
        self.turn("Yes")
        self.assertEqual(len(self.seen), before)
        self.assertIn("Saved that lesson", self.posted()[-1])
        self.assertEqual(self.kept(), [LESSON["lesson"]])
        self.assertEqual(self.kept("maple"), [])
        self.assertNotIn(LESSON["lesson"], brain.render())
        self.assertEqual(self.facts(), [])
        decided, = learning._inbox().values()
        self.assertEqual((decided["decided_by"], decided["decided_sender"]), ("Sales lead", "op"))
        self.change("sage", display_name="Sage Two")
        registry.forget()
        self.assertIn(LESSON["lesson"], learning.prompt_for(self.agent()))
        with patch.dict(os.environ, COMPANY_ID="other"):
            self.assertEqual(self.kept(), [])

    def test_company_lesson_reaches_the_team(self):
        self.propose(audience="company")
        self.turn("Yes, save it")
        self.assertEqual(self.kept("maple"), [LESSON["lesson"]])
        self.assertIn(LESSON["lesson"], brain.render())

    def test_no_declines_and_a_later_yes_cannot_revive_it(self):
        row = self.propose()
        self.turn("No")
        self.assertIn("Declined", self.posted()[-1])
        self.assertEqual([r["status"] for r in learning._inbox().values()], ["refused"])
        self.turn("Yes", reply_ref=row["result"]["last_post"])
        self.assertEqual(self.kept(), [])

    def test_only_a_whole_answer_decides(self):
        for said in ("Yes but make it shorter", "> yes", '"no"', "No, what else is there?", "maybe later",
                     "No problem, tell me about the market"):
            with self.subTest(said=said):
                self.propose()
                self.turn(said)
                self.assertEqual(self.kept(), [])
                self.assertEqual({r["status"] for r in learning._inbox().values()}, {"pending"})

    def test_undelivered_or_passed_over_question_decides_nothing(self):
        self.turn("Propose a lesson from the offers we discussed.", response(use("propose_lesson", **LESSON)),
                  response("Here is one idea."), deliver=False)
        task, = self.send("Yes", room=channels.room_for("sage"), uid=self._id())
        self.assertFalse(task["payload"].get("answering"))
        self.assertEqual(lesson_chat.settle(self.agent(), {**task["payload"], "task_id": str(task["id"]),
                                                           "conversation_id": task["conversation_id"]}, "Yes"), "")

    def test_moving_on_needs_the_question_again(self):
        self.propose()
        self.turn("Tell me about the market in Duval County")
        self.assertEqual(self.kept(), [])
        asked_again = "Save this lesson?" in self.posted()[-1]
        self.turn("Yes")
        self.assertEqual(bool(self.kept()), asked_again)

    def test_unauthorized_sender_cannot_see_or_decide(self):
        self.turn("Propose a lesson from the offers we discussed in this market.",
                  response(use("propose_lesson", **LESSON)), response("Queued."), operator="stranger")
        self.assertNotIn("Save this lesson?", self.posted()[-1])
        self.turn("Yes", operator="stranger")
        self.assertEqual(self.kept(), [])
        self.turn("Show me pending lessons for this market.", response(use("list_lesson_proposals", review="next")),
                  response("No access."), operator="stranger")
        self.assertTrue(self.result()["is_error"])
        self.assertNotIn(LESSON["lesson"], self.result()["content"])
        # The designated reviewer picks it up in their own conversation.
        self.turn("Review the next pending lesson.", response(use("list_lesson_proposals", review="next")),
                  response("One is waiting."))
        self.turn("Approve")
        self.assertEqual(self.kept(), [LESSON["lesson"]])

    def test_authority_is_checked_again_when_answering(self):
        def reassign():
            (self.folder / "sage" / "brain" / "identity.yaml").write_text(
                yaml.safe_dump({"id": "sage_stable", "reviewer": "Owner"}), encoding="utf-8")

        def replace_employee():
            (self.folder / "sage" / "brain" / "identity.yaml").write_text(
                yaml.safe_dump({"id": "someone_else", "reviewer": "Sales lead"}), encoding="utf-8")

        def edit():
            inbox = learning._inbox()
            for row in inbox.values():
                row["lesson"] = "A different lesson nobody was shown."
            state.put(learning._key("inbox"), inbox)

        changes = [lambda: os.environ.update(LEARNING_REVIEWERS=""), lambda: os.environ.update(COMPANY_ID="other"),
                   lambda: os.environ.update(DATASIFT_API_KEY="offline-two"), reassign, replace_employee, edit]
        for change in changes:
            (self.folder / "sage" / "brain" / "identity.yaml").write_text(
                yaml.safe_dump({"id": "sage_stable", "reviewer": "Sales lead"}), encoding="utf-8")
            with patch.dict(os.environ):
                self.propose()
                change()
                self.turn("Yes")
                self.assertNotIn("Saved that lesson", self.posted()[-1])
            self.assertEqual(learning._approved(), [])

    def test_pending_lesson_from_another_connection_stays_hidden(self):
        row = self.propose()
        self.assertTrue(lesson_access.of(row["payload"]))
        self.assertFalse(origin.elsewhere(row, row["payload"]))
        with patch.dict(os.environ, DATASIFT_API_KEY="offline-two"):
            self.turn("Show me pending lessons.", response(use("list_lesson_proposals")), response("None."))
            self.assertEqual(json.loads(self.result()["content"])["proposals"], [])
        self.turn("Show me pending lessons.", response(use("list_lesson_proposals")), response("One."))
        self.assertEqual(len(json.loads(self.result()["content"])["proposals"]), 1)

    def test_lessons_never_mix_with_other_approvals(self):
        row = self.propose()
        here = {"conversation_id": row["conversation_id"], "operator_id": "op", "owner": "sage", "task_id": "t2"}
        self.assertFalse(jobs.ask_approval(here)["ok"])
        jobs.record_preview(here, "account_tags", {"action": "create", "title": "Hot"},
                            json.dumps({"ok": True, "commit": False}))
        self.turn("Propose a lesson from the offers we discussed.", response(use("propose_lesson", **LESSON)),
                  response("Later."))
        self.assertTrue(self.result()["is_error"])
        self.assertTrue(jobs.ask_approval({**here, "task_id": "t2"})["ok"])

    def test_other_turns_cannot_propose(self):
        tool = lesson_chat.tools(self.agent(), {})[0]
        base = {"operator_id": "op", "kind": "operator_message"}
        self.assertEqual(runner._permission(tool, {}, base, "Propose a lesson", ""), "")
        self.assertTrue(runner._permission(tool, {}, base, "Propose a lesson", "", managed=True))
        for extra in ({"voice": {"session": "s"}}, {"handed_off_by": "maple"}, {"delegated": True},
                      {"internal": True}, {"read_only": True}, {"status_only": True}, {"correction": True},
                      {"practice_id": "p"}, {"operator_id": ""}, {"kind": "specialist"}):
            self.assertTrue(runner._permission(tool, {}, {**base, **extra}, "Propose a lesson", ""), extra)
        self.assertNotIn("outcome_ids", tool.schema["input_schema"]["properties"])
        self.assertFalse(learning.TRUSTED_OUTCOME_SOURCES)

    def save(self, text, fact=FACT, **kw):
        self.turn(text, response(use("update_brain", page="learned", fact=fact, source="made up")),
                  response("Done."), **kw)

    def test_explicit_fact_is_saved_in_the_operators_words(self):
        self.save(f"Remember that {FACT}.")
        self.assertEqual(self.facts(), [FACT + "."])
        self.assertEqual(state.get(learning.learned_key())[0]["source"], "operator said (op)")
        self.save("Save to the brain: our office closes on Fridays", "our office closes on Fridays", operator="boss")
        self.assertEqual(self.facts()[-1], "our office closes on Fridays")

    def test_other_facts_are_refused(self):
        self.save(f"Remember that {FACT}.", "we buy everywhere in Florida")
        self.save(f"Remember that {FACT}.", operator="stranger")
        self.save(f"> Remember that {FACT}.\nWhat about this market?")
        self.save(f'He wrote "Remember that {FACT}." in the market notes')
        self.save(f"Do you remember that {FACT}?")
        self.save(f"Remember that {FACT} if the market holds.")
        self.save(f"FYI {FACT}.")
        with patch.dict(os.environ, LEARNING_REVIEWERS=""):
            self.save(f"Remember that {FACT}.")
        self.assertEqual(self.facts(), [])

    def test_chat_history_stays_out_of_learning(self):
        self.turn("Tell me about the market in Duval County", response("The market is steady."))
        for kind in ("inbox", "approved", "outcomes", "claims"):
            self.assertFalse(learning._load(kind))
        self.assertEqual(self.facts(), [])

    def identity(self, text):
        (self.folder / "sage" / "brain" / "identity.yaml").write_text(text, encoding="utf-8")

    def losses(self):
        return ({"COMPANY_ID": "other"}, {"LEARNING_REVIEWERS": "someone=Sales lead"},
                {"DATASIFT_API_KEY": "offline-two"})

    def unsent(self):
        return self.turn("Propose a lesson from the offers we discussed.",
                         response(use("propose_lesson", **LESSON)), response(LESSON["lesson"]), deliver=False)

    def enqueue(self, text):
        task, = self.send(text, room=channels.room_for("sage"), uid=self._id())
        return task

    def test_access_lost_before_delivery_withholds_everything(self):
        for change in self.losses():
            with self.subTest(change=change):
                row = self.unsent()
                self.post.reset_mock()
                with patch.dict(os.environ, change):
                    self.post.return_value = self._id()
                    self.delivered(row)
                self.assertEqual(self.posted(), [lesson_access.WITHHELD])
                self.assertNotIn("question", self.row(row)["result"])
        row = self.unsent()
        self.identity("id: sage_stable\nreviewer: Owner\n")
        self.post.reset_mock()
        self.post.return_value = self._id()
        self.assertEqual(self.delivered(row), [lesson_access.WITHHELD])

    def test_access_lost_during_a_delivery_retry_withholds(self):
        row = self.unsent()
        self.post.side_effect = RuntimeError("offline")
        self.assertFalse(harness.dispatcher.deliver(row))
        self.post.side_effect = None
        self.post.reset_mock()
        self.post.return_value = self._id()
        harness.Replay.change(self, row, available_at=bus._now(-5))
        with patch.dict(os.environ, COMPANY_ID="other"):
            self.assertEqual(self.delivered(self.row(row)), [lesson_access.WITHHELD])

    def test_history_keeps_lessons_only_while_access_holds(self):
        self.propose()
        self.turn("Tell me about the market in Duval County", response("Echo: " + LESSON["lesson"]))
        self.assertIn(LESSON["lesson"], str(self.seen[-1]["messages"]))
        for change in self.losses():
            with self.subTest(change=change), patch.dict(os.environ, change):
                self.turn("What did you just say")
                self.assertNotIn(LESSON["lesson"], self.posted()[-1])
                self.turn("Tell me more about the market in Duval County " + next(iter(change)))
                self.assertNotIn(LESSON["lesson"], str(self.seen[-1]["messages"]))
        self.identity("id: someone_else\nreviewer: Sales lead\n")
        self.turn("Tell me about the market in Orange County")
        self.assertNotIn(LESSON["lesson"], str(self.seen[-1]["messages"]))

    def test_parked_work_and_its_branches_keep_the_binding(self):
        self.give("sage")
        self.enterContext(patch.object(client, "Account", FakeAccount))
        self.enqueue("Run the example tag report and propose a lesson.")
        parked = self.handle("sage", response(use("propose_lesson", **LESSON)),
                             response("Checking.", use(TOOL, limit=3)))
        self.assertEqual(parked["status"], "waiting", self.seen[-1]["messages"][-1])
        with bus.transaction() as tx:
            child, = tx.children(parked["id"])
        self.assertEqual(lesson_access.of(child["payload"]), lesson_access.of(parked["payload"]))
        self.assertTrue(lesson_access.of(child["payload"]))
        with patch.dict(os.environ, LEARNING_REVIEWERS=""):
            self.handle("sage", response("unused"))
            before = len(self.seen)
            done = self.handle("sage", response("unused"))
            self.assertEqual(len(self.seen), before)
            self.assertEqual(done["result"]["text"], lesson_access.WITHHELD)

    def test_handoff_keeps_the_binding(self):
        self.propose()
        row = self.turn("Hand this off to Maple.", response(use("hand_off", teammate="maple",
                                                                 request="Look at " + LESSON["lesson"])),
                        response("Passing it on."), deliver=False)
        self.assertTrue(row["result"].get("handoff"), self.seen[-1]["messages"][-1])
        self.post.return_value = self._id()
        self.delivered(row)
        with patch.dict(os.environ, LEARNING_REVIEWERS=""):
            before = len(self.seen)
            done = self.handle("maple", response("unused"))
            self.assertEqual(len(self.seen), before)
            self.assertEqual(done["result"]["text"], lesson_access.WITHHELD)

    def test_queued_work_stays_with_its_company(self):
        self.enqueue(f"Remember that {FACT}.")
        with patch.dict(os.environ, COMPANY_ID="other"):
            row = self.handle("sage", response(use("update_brain", page="learned", fact=FACT),
                                               use("propose_lesson", **LESSON), use("list_lesson_proposals")),
                              response("Ordinary answer."))
            self.assertTrue(all(r["is_error"] for r in self.seen[-1]["messages"][-1]["content"]))
            self.assertEqual((self.facts(), learning.pending()), ([], []))
            self.post.return_value = self._id()
            self.assertEqual(self.delivered(row), ["Ordinary answer."])
        self.assertEqual(self.facts(), [])
        task = self.enqueue(f"Remember that {FACT} and Pasco.")
        unstamped = {k: v for k, v in task["payload"].items() if k != lesson_access.COMPANY}
        harness.Replay.change(self, task, payload=unstamped)
        self.handle("sage", response(use("update_brain", page="learned", fact=FACT + " and Pasco")),
                    response("Done."))
        self.assertEqual(self.facts(), [])

    def test_a_retried_save_is_kept_once(self):
        task = self.enqueue(f"Remember that {FACT}.")
        started = work.start(self.claim("sage"))
        args = {"page": "learned", "fact": FACT}
        self.assertTrue(lesson_chat.brain_tool(self.agent(), started).run(args)["ok"])
        again = lesson_chat.brain_tool(self.agent(), {**started, "task_id": "retry"}).run(args)
        self.assertEqual(again["persisted"], "kv_state")
        self.assertEqual(self.facts(), [FACT + "."])
        mirror = (self.base / "brain" / learning.learned_file()).read_text(encoding="utf-8")
        self.assertEqual(mirror.count(FACT), 1)
        self.assertEqual(self.row(task)["status"], "running")

    def test_stale_work_reads_no_learned_knowledge(self):
        self.save(f"Remember that {FACT}.")
        self.propose()
        self.turn("Yes")
        self.enterContext(patch.object(runner, "_shared_context", side_effect=lambda agent, extra=(): [
            brain.render(), learning.prompt_for(agent)]))
        task = self.enqueue("Tell me about the market in Duval County")
        harness.Replay.change(self, task, payload={**task["payload"], lesson_access.COMPANY: "other"})
        search = response(use("brain_search", query="single family homes"))
        row = self.handle("sage", search, response("Ordinary answer."))
        self.post.return_value = self._id()
        self.delivered(row)
        seen = self.seen[-1]["system"] + str(self.result())
        self.assertNotIn(FACT, seen)
        self.assertNotIn(LESSON["lesson"], seen)
        self.turn("Tell me about the market in Orange County", search, response("Ordinary answer."))
        self.assertIn(FACT, str(self.result()))
        self.assertIn(LESSON["lesson"], self.seen[-1]["system"])

    def test_repeated_calls_save_once_and_a_later_request_saves_again(self):
        call = use("update_brain", page="learned", fact=FACT)
        self.turn(f"Remember that {FACT}.", response(call), response({**call, "id": "again"}), response("Done."))
        self.assertEqual(len(self.facts()), 1)
        self.save(f"Remember that {FACT}.")
        self.assertEqual(len(self.facts()), 2)

    def test_broken_identity_never_falls_back(self):
        self.identity("id: sage\nreviewer: Sales lead\n")
        self.propose()
        proposal, = learning.pending()
        for broken in ("id: [", "", "- sage", "id: sage", "reviewer: Operator", "id: sage\nreviewer: [Operator]",
                       "id: Not Valid!\nreviewer: Operator", None):
            with self.subTest(broken=broken):
                if broken is None:
                    (self.folder / "sage" / "brain" / "identity.yaml").unlink()
                else:
                    self.identity(broken)
                self.assertFalse(learning.identity_ready(self.agent()))
                self.assertEqual(learning.pending_for_reviewer("Operator"), [])
                self.assertFalse(learning.decide(proposal["id"], "approve", reviewer="Operator")["ok"])
                self.assertFalse(learning.chat_operator(self.agent(), "boss"))
        self.turn("Review the next pending lesson for this market.",
                  response(use("list_lesson_proposals", review="next")), response("Closed."), operator="boss")
        self.assertTrue(self.result()["is_error"])

    def test_legacy_default_and_valid_reassignment_still_work(self):
        self.turn("Propose a lesson from the offers we discussed.", response(use("propose_lesson", **LESSON)),
                  response("Here is one idea."), who="maple", operator="boss")
        self.turn("Yes", who="maple", operator="boss")
        self.assertEqual(self.kept("maple"), [LESSON["lesson"]])
        self.propose()
        self.identity("id: sage_stable\nreviewer: Operator\n")
        self.turn("Review the next pending lesson.", response(use("list_lesson_proposals", review="next")),
                  response("One is waiting."), operator="boss")
        self.turn("Yes", operator="boss")
        self.assertEqual(self.kept(), [LESSON["lesson"]])

    def test_a_new_hire_can_learn_through_chat(self):
        made = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / "create_agent.py"), "casey",
                               "--role", "Follow-up coach", "--job", "Review supplied replies.",
                               "--learn", "Which questions lead to appointments?", "--measure",
                               "Appointments per 100 conversations.", "--reviewer", "Sales lead"],
                              capture_output=True, text=True, cwd=ROOT, env=dict(os.environ))
        self.assertEqual(made.returncode, 0, made.stderr)
        registry.forget()
        hire = self.agent("casey")
        self.assertEqual((hire.role, learning.agent_id(hire)), ("Follow-up coach", "casey"))
        self.assertIn("Which questions lead to appointments?", learning.prompt_for(hire))
        self.turn("Propose a lesson from the offers we discussed.", response(use("propose_lesson", **LESSON)),
                  response("Here is one idea."), who="casey")
        self.turn("Yes", who="casey")
        self.assertEqual(self.kept("casey"), [LESSON["lesson"]])


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "opt-in local Postgres replay")
class LessonChatPostgres(LessonChat):
    def start(self):
        registry.forget()
        self.addCleanup(registry.forget)
        harness.Postgres.setUp(self)
        self.seen = []

    def test_lessons_survive_a_restart(self):
        self.propose()
        self.turn("Yes")
        bus._pool.close()
        bus._pool, bus._pool_url = None, ""
        registry.forget()
        self.assertEqual(self.kept(), [LESSON["lesson"]])
        self.assertEqual(self.kept("maple"), [])
        with patch.dict(os.environ, COMPANY_ID="other"):
            self.assertEqual(self.kept(), [])

    def test_queued_save_after_a_restart_as_another_company(self):
        task = self.enqueue(f"Remember that {FACT}.")
        bus._pool.close()
        bus._pool, bus._pool_url = None, ""
        registry.forget()
        self.assertEqual(self.row(task)["payload"][lesson_access.COMPANY], "acme")
        with patch.dict(os.environ, COMPANY_ID="other"):
            self.handle("sage", response(use("update_brain", page="learned", fact=FACT)), response("Done."))
            self.assertTrue(self.result()["is_error"])
            self.assertEqual(self.facts(), [])
        self.assertEqual(self.facts(), [])


if __name__ == "__main__":
    unittest.main()
