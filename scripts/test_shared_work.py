"""Offline operator replays. Set TEST_PG_URL to a disposable loopback database to repeat on Postgres."""
from __future__ import annotations

import asyncio
import csv
import io
import json
import os
import re
import socket
import sys
import threading
import time
import unittest
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stdout, suppress
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
with patch("dotenv.load_dotenv", return_value=False):
    from app import bus, chat, config, conversation, dispatcher, inbox, jobs, llm, main, rooms, runner, skills, speech, state, work
    from app.channels import Room
    from app.registry import load_agents
    from scripts import test_objectives as example
import starter_team  # noqa: E402

TEAM = Room("team", "general", ("atlas", "roma", "diggs", "reed", "quinn"))
PRIVATE = Room("agent", "atlas", ("atlas",))
CHANNEL = "123456789012345678"
DATE = "How far back are you looking?"
REPEATED = "What date range are you using?"
ADDRESS = "17 Sample Shore, Raleigh, NC"


def response(*blocks):
    content = [{"type": "text", "text": b} if isinstance(b, str) else b for b in blocks]
    stop = "tool_use" if any(b["type"] == "tool_use" for b in content) else "end_turn"
    return llm.LLMResponse(content, stop, config.model_spec(), 100, 45, 0.001, 0.05)


def use(name, **inputs):
    return {"type": "tool_use", "name": name, "input": inputs, "id": uuid.uuid4().hex}


def ask_specialist(teammate, tool, **inputs):
    return {
        "type": "tool_use", "name": "delegate", "id": f"branch_{teammate}",
        "input": {"teammate": teammate, "request": f"Check {ADDRESS}", "inputs": inputs,
                  "tool": tool, "expected": "Source, value and any gaps."},
    }


def setUpModule():
    starter_team.use()


class Replay:
    """Exercise actual intake, claims, worker, tool continuation and outbox on either bus."""

    def setup_replay(self):
        self.agents = load_agents()
        self.enterContext(patch.multiple(config, ANTHROPIC_API_KEY="offline", OPENROUTER_API_KEY="offline",
                                         CHAT_PLATFORM="discord", CHAT_DEBOUNCE_SECONDS=0))
        self.enterContext(patch("httpx.Client.send", side_effect=AssertionError("unexpected network")))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        self.post = self.enterContext(patch.object(chat, "post_message", return_value="post-id"))
        self.files = self.enterContext(patch.object(chat, "post_files"))
        self.receipt = self.enterContext(patch.object(chat, "receipt"))
        self.enterContext(patch.object(runner.brain, "opened_note", return_value=""))
        self.enterContext(patch.object(runner, "_shared_context", return_value=[]))
        self.complete = self.enterContext(patch.object(llm, "complete_with_fallback"))

    def send(self, text, *, channel=CHANNEL, operator="op", uid=None, link=None, room=PRIVATE,
             delay=0, source="discord", thread=None, reply_ref=None):
        uid = uid or uuid.uuid4().hex
        return inbox.dispatch(room, channel, [(uid, text)], operator_id=operator, delay=delay,
                              source="voice" if link else source, voice=link, thread=thread, reply_ref=reply_ref,
                              reply_to=None if link else thread or uid)

    def row(self, task):
        with bus.transaction() as tx:
            return tx.task(task["id"], lock=False)

    def change(self, task, **kwargs):
        with bus.transaction(bus.key(task)) as tx:
            row = tx.task(task["id"])
            row.update(**kwargs)
            tx.save(row)

    def claim(self, name="atlas"):
        task = bus.claim(name, "offline")
        self.assertIsNotNone(task, f"nothing pending for {name}")
        return task

    def handle(self, name="atlas"):
        task = self.claim(name)
        asyncio.run(dispatcher.handle(self.agents[name], task))
        return self.row(task)

    def run_once(self, task, sentence):
        claimed = self.claim(task["target_agent"])
        self.assertEqual(str(task["id"]), str(claimed["id"]))
        started = work.start(claimed)
        self.assertIsNotNone(started)
        work.save(claimed, started, runner.RunResult(text=sentence))

    def simulate_account(self):
        fixture = example.AccountFixture()
        client = example.library(self.agents["atlas"])
        self.enterContext(patch.object(client.Account, "request", side_effect=fixture.request))
        return fixture

    def start_investigation(self, link=None):
        fixture = self.simulate_account()
        task, = self.send(example.DUVAL, link=link)
        self.complete.return_value = response(
            use("plan_reads", objective="Rank lead ZIPs against county investor activity.",
                required_data=["board", "sold-zips"], operations=["filter", "rank", "join"],
                completion_criteria="Cover every phase and account for every qualifying property."),
            use("delegate", **example.PRIVATE), use("read_dataset", **example.SOLD),
        )
        parked = self.handle()
        self.assertEqual(parked["status"], "waiting")
        self.assertEqual(parked["payload"]["objective"]["status"], "open")
        self.assertFalse(fixture.calls)
        self.assertFalse(self.complete.call_args.kwargs["voice"])
        self.assertEqual(self.complete.call_args.kwargs["max_tokens"], config.WORK_MAX_TOKENS)
        with bus.transaction() as tx:
            branches = tx.children(task["id"])
        self.assertCountEqual([(c["target_agent"], c["task_type"], c["status"]) for c in branches],
                              [("atlas", "dataset_read", "pending"), ("roma", "read_objective", "pending")])
        self.assertFalse(self.send(example.DUVAL, link=link))
        return task, fixture

    def finish_board(self):
        self.complete.side_effect = [
            response(use("brain_search", query="SiftLine"), use("datasift_reference"),
                     use("datasift_account", action="help", args={"area": "SiftLine"}),
                     use("datasift_account", action="api-search", args={"words": "siftline card"})),
            response(use("brain_read", path="datasift/features/siftline/index"),
                     use("read_dataset", **example.BOARD)),
        ]
        helper = self.handle("roma")
        self.assertEqual(helper["status"], "waiting")
        tools = {t["name"] for t in self.complete.call_args.kwargs["tools"]}
        self.assertTrue({"plan_reads", "read_dataset", "analyze_data", "datasift_account"} <= tools)
        self.assertFalse({"update_brain", "delegate", "hand_off", "web_search", "real_estate_comping"} & tools)
        self.assertIn("column_uuid", str(self.complete.call_args.kwargs["messages"]))
        board = self.handle("roma")
        self.assertEqual(board["task_type"], "dataset_read")
        self.assertEqual(board["status"], "done")
        self.complete.side_effect = None
        self.complete.return_value = response("Here is the board.")
        helper = self.handle("roma")
        self.assertEqual(helper["status"], "done")
        self.assertFalse(helper["result"].get("files"))
        self.assertNotIn("777 Fixture Lane", str(self.complete.call_args.kwargs["messages"]))
        self.assertFalse(dispatcher.deliver(helper))
        self.assertEqual([c.args[1] for c in self.post.call_args_list], [work.ASSIGNMENT_FALLBACK])
        self.post.reset_mock()
        self.files.assert_not_called()
        return board, helper

    def test_voice_investigation_interruptions_and_one_verified_delivery(self):
        link = rooms.join("room", "atlas", CHANNEL, "op")
        task, fixture = self.start_investigation(link)
        board, helper = self.finish_board()
        brief = rooms.beat(link)["playing"]
        self.assertEqual(brief["text"], work.ASSIGNMENT_FALLBACK)
        rooms.played(link, brief, brief["text"])
        self.assertTrue(helper["result"]["evidence"]["ok"])
        self.assertEqual(board["result"]["dataset"]["coverage"]["pages"], 12)
        self.assertEqual(self.row(task)["status"], "waiting")
        self.assertNotIn("777 Fixture Lane", str(bus.memory_snapshot()))
        for text, key, answer in (
            ("Are you still checking Sold Properties?", "status_only", "Yes, the market read is pending."),
            ("What did Roma say?", "status_only", "She checked all ten phases."),
            ("Actually, say ZIPs digit by digit.", "feedback_only", "I saved your feedback."),
        ):
            question, = self.send(text, link=link)
            self.assertEqual(question["thread_id"], task["thread_id"])
            self.assertTrue(question["payload"][key])
            self.assertFalse(self.send(text, link=link))
            self.complete.return_value = response(answer)
            ready = self.handle()
            sent = self.complete.call_args.kwargs
            self.assertTrue(sent["voice"])
            self.assertLess(sent["max_tokens"], config.WORK_MAX_TOKENS)
            self.assertIn("phases_checked", str(sent["messages"]))
            self.assertNotIn("777 Fixture Lane", str(sent["messages"]))
            self.assertEqual([t["name"] for t in sent["tools"]], [] if key == "status_only" else ["update_brain"])
            self.assertTrue(dispatcher.deliver(ready))
            audio = rooms.beat(link)["playing"]
            self.assertNotIn("I saved", audio["text"])
            rooms.played(link, audio, audio["text"])
            self.assertEqual(self.row(task)["status"], "waiting")
        self.assertFalse(fixture.conversions)
        self.assertEqual(self.handle()["task_type"], "dataset_read")
        self.assertEqual(len(fixture.conversions), 40)
        self.assertEqual(self.row(task)["status"], "pending")
        if bus._pool is not None and not bus._use_memory():
            bus._pool.close()
            bus._pool = None
        self.complete.side_effect = [
            llm.LLMError("Unfinished response (max_tokens)", failed=[response("").usage()]),
            response("I got all the data. Done."),  # no calculation yet: must be held
            response(use("analyze_data", **example.JOIN)), response("ZIP 32239 ranked first."),  # wrong
        ]
        ready = self.handle()
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(ready["payload"]["objective"]["status"], "verified")
        self.assertEqual(len(ready["result"]["calls"]), 5)
        self.assertEqual(sum(bool(c.get("failed")) for c in ready["result"]["calls"]), 1)
        self.assertEqual(self.complete.call_args_list[-3].kwargs["max_tokens"], 2 * config.WORK_MAX_TOKENS)
        for call in self.complete.call_args_list:
            self.assertEqual(call.args[0], [config.model_spec()])
        messages = str(self.complete.call_args.kwargs["messages"])
        self.assertIn("Completion check still needs", messages)
        self.assertIn("presentation_feedback", messages)
        calc = ready["result"]["evidence"]["facts"]["calculation"]
        self.assertEqual((calc["ranked_against"], calc["matched"], calc["excluded"]), (39, 4, 2))
        self.assertIn("May 2026 through Oct 2026", ready["result"]["reply"])
        self.assertIn("ZIP 32239 ranks 39 with 1 investor transaction", ready["result"]["reply"])
        self.assertNotIn("ranked first", ready["result"]["reply"])
        self.assertFalse(self.send(example.DUVAL, link=link))
        self.assertTrue(dispatcher.deliver(ready))
        self.assertFalse(dispatcher.deliver(task))
        self.assertEqual(self.post.call_args.args[1], ready["result"]["text"])
        self.files.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs["agent"], "atlas")
        self.assertEqual(self.files.call_args.kwargs["agent"], "atlas")
        rows = list(csv.DictReader(io.StringIO(self.files.call_args.args[1][0]["content"])))
        self.assertEqual([r["rank"] for r in rows], ["1", "2", "2", "39"])
        self.assertEqual(rows[-1]["zip"], "32239")
        self.assertEqual(rows[-1]["investor_transactions"], "1")
        self.assertEqual(len(fixture.conversions), 40)
        self.assertEqual(sum(p.endswith("/card/") for p, _, _ in fixture.calls), 12)
        audio = rooms.beat(link)["playing"]
        self.assertIn("ZIP 32201", self.post.call_args.args[1])
        self.assertIn("ZIP three two two zero one", audio["text"])
        self.assertEqual(audio["text"], speech.apply_feedback(self.post.call_args.args[1], ready["payload"]["feedback"]))
        rooms.played(link, audio, audio["text"])
        self.assertNotIn("777 Fixture Lane", str(bus.memory_snapshot()))
        self.send("Which window did we use?", link=link)
        follow = work.start(self.claim())
        self.assertEqual(follow["verified"][-1]["calculation"]["ranked_against"], 39)
        self.assertNotIn("777 Fixture Lane", str(follow))
        for other in ({"operator": "other"}, {"channel": "another"}, {"thread": "different"}):
            self.send("Which window did we use?", **other)
            isolated = work.start(self.claim())
            self.assertFalse(isolated["verified"])
            self.assertNotIn("Duval", str(isolated))

    def test_clarification_resumes_same_scope_with_private_evidence_and_fresh_delivery(self):
        fixture = self.simulate_account()
        task, = self.send(
            "Ask Roma for addresses across every phase of the Lead Management board, then rank each lead "
            "by ZIP against Duval County in Sold Properties by investor transactions over the last six months."
        )
        self.complete.return_value = response(use("delegate", **example.PRIVATE))
        self.assertEqual(self.handle()["status"], "waiting")
        self.finish_board()
        self.complete.return_value = response("Which state is Duval County in?")
        paused = self.handle()
        self.assertEqual(paused["payload"]["objective"]["awaiting"], "state")
        self.assertTrue(dispatcher.deliver(paused))
        self.assertFalse(fixture.conversions)
        self.files.assert_not_called()
        unrelated, = self.send("Florida.", operator="another")
        self.assertNotIn("clarification_of", unrelated["payload"])
        self.run_once(unrelated, "Separate operator.")
        continued, = self.send("Florida.")
        self.assertNotEqual(str(continued["id"]), str(task["id"]))
        self.assertEqual(str(continued["thread_id"]), str(task["thread_id"]))
        self.assertEqual(continued["payload"]["objective"]["state"], "FL")
        self.assertFalse(self.send("Florida."))
        with bus.transaction() as tx:
            self.assertEqual(len(conversation.dependencies(tx, continued)), 1)
            for key, value in (("thread_id", uuid.uuid4()), ("target_agent", "diggs"), ("conversation_id", "other")):
                self.assertFalse(conversation.dependencies(tx, {**continued, key: value}))
        self.complete.return_value = response(use("read_dataset", **example.SOLD))
        self.assertEqual(self.handle()["status"], "waiting")
        self.assertIn("phases_checked", str(self.complete.call_args.kwargs["messages"]))
        self.assertEqual(self.handle()["task_type"], "dataset_read")
        self.complete.side_effect = [response(use("analyze_data", **example.JOIN)), response("Here you go.")]
        ready = self.handle()
        self.assertEqual(ready["payload"]["objective"]["status"], "verified")
        self.assertTrue(dispatcher.deliver(ready))
        self.assertEqual(self.post.call_count, 3)
        self.files.assert_called_once()
        self.assertEqual(sum(p.endswith("/card/") for p, _, _ in fixture.calls), 12)
        self.assertEqual(len(fixture.conversions), 40)

    def test_replay_during_work_uses_the_last_answer_not_a_status_pull(self):
        date, = self.send(DATE)
        self.run_once(date, "Six months.")
        self.assertTrue(dispatcher.deliver(date))
        active, = self.send("Read every address on the Intake board.")
        self.assertTrue(active["payload"]["assignment"])
        replay, = self.send("What did you say?")
        self.assertEqual(replay["payload"]["direct_reply"], "Six months.")
        self.assertFalse(replay["payload"].get("status_only"))
        self.assertEqual(self.row(active)["status"], "pending")

    def test_read_batch_is_restricted_even_before_the_model_supplies_its_plan(self):
        fixture = self.simulate_account()
        request, = self.send("Check our account and open the SiftMap property details.")
        self.complete.return_value = response(
            use("datasift_account", action="map-detail", args={"property_id": 72}),
            use("datasift_account", action="add-note", args={"record": "sample", "text": "No."}),
            use("plan_reads", objective="Review tasks", required_data=["tasks"], completion_criteria="All pages"),
            use("read_dataset", source="tasks", args={}),
        )
        waiting = self.handle()
        self.assertEqual(waiting["status"], "waiting")
        with bus.transaction() as tx:
            children = tx.children(request["id"])
        self.assertEqual([c["task_type"] for c in children], ["skill_job", "dataset_read"])
        self.assertEqual(children[0]["payload"]["args"]["action"], "map-detail")
        self.assertFalse(children[0]["payload"]["delegated"])
        self.assertEqual(sum(bool(b.get("is_error")) for b in waiting["payload"]["checkpoint"]["tail"][-1]["content"]), 1)
        self.assertFalse(fixture.calls)

    def test_market_revision_reuses_private_board_and_fences_stale_children_and_controller(self):
        task, fixture = self.start_investigation()
        board, _ = self.finish_board()
        stale = self.claim()
        start = work.start(stale)
        revised, = self.send("Actually use the last three months instead.")
        self.assertEqual(str(revised["id"]), str(task["id"]))
        self.assertEqual(self.row(stale)["status"], "superseded")
        self.assertEqual(self.row(board)["status"], "done")
        self.assertFalse(work.save(stale, start, runner.RunResult(text="Stale.")))
        self.complete.return_value = response(use("read_dataset", source="sold-zips", args={"county": "Duval", "state": "FL"}))
        self.assertEqual(self.handle()["status"], "waiting")
        self.assertIn("phases_checked", str(self.complete.call_args.kwargs["messages"]))
        three = self.handle()
        self.assertEqual(three["result"]["dataset"]["scope"]["months"], fixture.dates[-3:])
        old_controller = self.claim()
        old_data = work.start(old_controller)
        self.send("Use 6 months instead.")
        self.assertFalse(work.save(old_controller, old_data, runner.RunResult(
            text="Old reply", calls=[response("").usage()], turns=1,
        )))
        self.assertEqual(self.row(three)["status"], "superseded")
        self.assertEqual(self.row(task)["status"], "pending")
        self.assertEqual(self.handle()["status"], "waiting")
        replacement = self.handle()
        self.assertNotEqual(replacement["retry_key"], stale["retry_key"])
        self.assertEqual(replacement["result"]["dataset"]["scope"]["months"], fixture.dates[-6:])
        self.complete.side_effect = [response(use("analyze_data", **example.JOIN)), response("Ready.")]
        ready = self.handle()
        self.assertEqual(ready["payload"]["objective"]["status"], "verified")
        self.assertEqual(ready["payload"]["scope_version"], 2)
        self.assertEqual(len(ready["result"]["calls"]), 6)
        self.assertTrue(dispatcher.deliver(task))
        self.assertEqual(sum(p.endswith("/card/") for p, _, _ in fixture.calls), 12)
        self.assertNotIn("Old reply", self.post.call_args.args[1])
        self.post.assert_called_once()

    def test_incomplete_delegated_source_is_a_blocker_not_a_verified_result(self):
        task, fixture = self.start_investigation()
        fixture.omit_page = True
        _, helper = self.finish_board()
        self.assertEqual(helper["payload"]["objective"]["status"], "blocked")
        self.assertFalse(helper["result"]["evidence"]["ok"])
        self.handle()
        self.complete.return_value = response("We ranked everyone first.")
        ready = self.handle()
        self.assertEqual(ready["payload"]["objective"]["status"], "blocked")
        self.assertFalse(ready["result"]["evidence"]["ok"])
        self.assertTrue(dispatcher.deliver(task))
        self.assertIn("missing page", self.post.call_args.args[1])
        self.assertNotIn("ranked everyone", self.post.call_args.args[1])
        self.files.assert_not_called()
        self.assertEqual(self.row(task)["status"], "done")  # delivery succeeded, investigation didn't
        inspected = main.thread_status(str(task["thread_id"]))["tasks"]
        owner = next(t for t in inspected if str(t["id"]) == str(task["id"]))
        self.assertEqual((owner["status"], owner["outcome"]), ("done", "blocked"))
        self.assertTrue(all(t["result_preview"] is None for t in inspected if t is not owner))

    def test_unrelated_assignment_and_failed_synthesis_retain_source_proof(self):
        fixture = self.simulate_account()
        for operator, state in (("one", "verified"), ("two", "blocked")):
            task, = self.send("Group all open tasks by title and rank by count.", operator=operator)
            self.complete.return_value = response(use("read_dataset", source="tasks", args={}))
            self.assertEqual(self.handle()["status"], "waiting")
            self.assertEqual(self.handle()["status"], "done")
            if state == "verified":
                self.complete.side_effect = [
                    response(use("analyze_data", dataset="tasks", where={"completed": False},
                                 group_by="title", rank_by="count")), response("There are fifty visits."),
                ]
            else:
                self.complete.side_effect = llm.LLMError("private provider error")
            ready = self.handle()
            self.complete.side_effect = None
            self.assertEqual(ready["payload"]["objective"]["status"], state)
            self.assertTrue(dispatcher.deliver(task))
            result = self.row(task)["result"]
            self.assertEqual(result["evidence"]["facts"]["datasets"][0]["row_count"], 5)
            if state == "verified":
                self.assertIn("Visit: 2", result["reply"])
                self.assertNotIn("fifty", result["reply"])
            else:
                self.assertFalse(result["evidence"]["ok"])
                self.assertNotIn("private provider", str(result))
            self.files.assert_not_called()
        self.assertEqual(len(fixture.calls), 6)

    def test_retry_and_paraphrase_registration_is_atomic(self):
        assignment, = self.send("Pull the Wake County data.")
        self.run_once(assignment, "Task report")

        # Simultaneous listener processes, user rephrases and gateway retries.
        def ask(i):
            return self.send(DATE if i % 2 else REPEATED, uid=str(i % 6), delay=4)

        with ThreadPoolExecutor(max_workers=6) as pool:
            intake = list(pool.map(ask, range(18)))
        self.assertEqual(sum(map(len, intake)), 1)
        question = next(rows[0] for rows in intake if rows)
        self.assertFalse(dispatcher.deliver(assignment))  # even during debounce
        self.assertIsNone(bus.claim("atlas", "too_early"))
        self.change(question, available_at=bus._now(-1))
        claimed = self.claim()
        started = work.start(claimed)
        self.assertEqual(str(claimed["thread_id"]), str(assignment["thread_id"]))
        self.assertFalse(self.send(REPEATED))
        with patch("app.dispatcher.time.time", return_value=time.time() + 2):
            with ThreadPoolExecutor(max_workers=4) as pool:
                list(pool.map(dispatcher.receipt, [question] * 4))
        self.receipt.assert_called_once()
        work.save(claimed, started, runner.RunResult(text="Six months."))
        dispatcher.receipt(question)
        self.receipt.assert_called_once()
        self.assertFalse(self.send(DATE))
        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(dispatcher.deliver, [question] * 4)), 1)
        self.change(assignment, available_at=bus._now(-1))
        self.assertTrue(dispatcher.deliver(assignment))
        self.assertEqual([c.args[1] for c in self.post.call_args_list], ["Six months.", "Task report"])
        self.assertFalse(self.send(DATE, uid="1"))  # completed event retry
        self.assertTrue(self.send(DATE))  # intentional new ask after delivery

    def test_receipt_and_first_answer_have_separate_timings(self):
        task, = self.send("Atlas, which county?")
        start = bus.timestamp(task["created_at"])
        with patch("app.dispatcher.time.time", return_value=start + 0.99):
            dispatcher.receipt(task)
        self.receipt.assert_not_called()
        with patch("app.dispatcher.time.time", return_value=start + 1.08):
            dispatcher.receipt(task)
            dispatcher.receipt(task)
        with patch("app.dispatcher.time.time", return_value=start + 2.35):
            self.run_once(task, "Wake.")
            self.assertTrue(dispatcher.deliver(task))
        self.receipt.assert_called_once()
        with bus.transaction() as tx:
            events = tx.conn.execute("select kind,detail from events where task_id=%s", (task["id"],)).fetchall() \
                if tx.conn else bus.memory_snapshot()["events"]
        times = {e["kind"]: round(e["detail"]["seconds"], 2) for e in events if "seconds" in e["detail"]}
        self.assertEqual(times, {"receipt": 1.08, "ready": 2.35, "delivered": 2.35})

    def test_replay_follows_delivery_not_creation_and_voice_dedup_outlives_history(self):
        link = rooms.join("voice-room", "atlas", CHANNEL, "op")
        rooms.chat_copies("voice-room", "op", CHANNEL, "on")
        report, = self.send("Pull the Wake County sales.", link=link)
        self.run_once(report, "Nine sales in Wake.")
        question, = self.send(DATE, link=link)
        self.run_once(question, "Six months.")
        self.assertTrue(dispatcher.deliver(question))
        self.assertTrue(dispatcher.deliver(report))
        with patch.object(config, "CHAT_HISTORY_MESSAGES", 1):
            self.assertFalse(self.send(REPEATED))
            replay, = self.send("Say that again", link=link)
            self.assertEqual(replay["payload"]["direct_reply"], "Nine sales in Wake.")
            with bus.transaction() as tx:
                history, _ = conversation.context(tx, replay)
            self.assertEqual(history[-1]["content"], "Nine sales in Wake.")
            self.handle()
            self.complete.assert_not_called()
            self.assertTrue(dispatcher.deliver(replay))
        self.assertEqual([p.args[1] for p in self.post.call_args_list],
                         ["Six months.", "Nine sales in Wake.", "Nine sales in Wake."])

    def test_voice_only_delivery_is_atomic_and_copies_follow_the_live_conversation(self):
        atlas = rooms.join("v", "atlas", CHANNEL, "op")
        first, = self.send(DATE, link=atlas)
        self.run_once(first, "Six months.")
        with ThreadPoolExecutor(max_workers=3) as pool:
            self.assertEqual(sum(pool.map(dispatcher.deliver, [first] * 3)), 1)
        self.post.assert_not_called()
        self.assertEqual(self.row(first)["status"], "done")
        self.assertFalse(self.send(REPEATED, link=atlas))
        item = rooms.beat(atlas)["playing"]
        self.assertEqual(item["text"], "Six months.")
        rooms.played(atlas, item, item["text"])
        self.assertIsNone(rooms.beat(atlas)["playing"])
        self.assertEqual(self.row(first)["result"]["spoken"], "Six months.")

        second, = self.send("Which county?", link=atlas)
        self.run_once(second, "Wake.")
        rooms.chat_copies("v", "op", CHANNEL, "on")
        self.assertTrue(dispatcher.deliver(second))
        item = rooms.beat(atlas)["playing"]
        rooms.played(atlas, item, item["text"])
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.args[:2], (CHANNEL, "Wake."))

        roma = rooms.join("v", "roma", CHANNEL, "op")
        other = rooms.join("v", "diggs", "other-thread", "op")
        rooms.leave(atlas)
        for who, operator, channel, answer in (
            (roma, "op", CHANNEL, "Oakwood."),
            (roma, "guest", "v", "Guest answer."),
            (other, "op", "other-thread", "Separate answer."),
        ):
            task, = self.send("Which neighborhood?", link=who, operator=operator, room=TEAM, channel=channel)
            self.run_once(task, answer)
            self.assertTrue(dispatcher.deliver(task))
            item = rooms.beat(who)["playing"]
            self.assertEqual(item["text"], answer)
            rooms.played(who, item, answer)
        self.assertEqual([p.args[1] for p in self.post.call_args_list], ["Wake.", "Oakwood."])

        last, = self.send("What do we have here?", link=roma, room=TEAM)
        self.run_once(last, "A good starting point.")
        rooms.chat_copies("v", "op", CHANNEL, "off")
        self.assertTrue(dispatcher.deliver(last))
        self.assertEqual(rooms.beat(roma)["playing"]["text"], "A good starting point.")
        self.assertEqual(self.post.call_count, 2)
        self.assertFalse(bus.due(bus.OPEN))

    def test_a_stopped_run_explains_itself_in_text_and_voice_only_points_there(self):
        self.assertIn("Atlas stopped because my answer ran past the model's reply length limit",
                      work.explain(llm.LLMError("All models failed — anthropic:x: Unfinished response (max_tokens)"),
                                   "Atlas", 900))
        self.assertIn("out of credits", work.explain(llm.LLMError("Anthropic HTTP 400 (out of credits)"), "Atlas", 900))
        self.assertIn("15-minute time limit", work.explain(TimeoutError(), "Atlas", 900))
        self.assertIn("unexpected error (KeyError)", work.explain(KeyError("secret body"), "Atlas", 900))
        self.assertNotIn("secret body", work.explain(KeyError("secret body"), "Atlas", 900))

        link = rooms.join("v", "atlas", CHANNEL, "op")
        stopped, = self.send("Average lists per record?", link=link)
        claimed = self.claim()
        why = "I stopped because I used all 12 of my tool steps for one answer."
        work.save(claimed, work.start(claimed), runner.RunResult(text=why, reply=why, text_only=True))
        self.assertTrue(dispatcher.deliver(stopped))
        self.assertEqual(self.post.call_args.args[:2], (CHANNEL, why))
        item = rooms.beat(link)["playing"]
        self.assertEqual(item["text"], work.SPOKEN_FAILURE)
        rooms.played(link, item, item["text"])

        crashed, = self.send("And the median?", link=link)
        claimed = self.claim()
        work.start(claimed)
        message = work.explain(TimeoutError(), "Atlas", 180)
        work.failed(claimed, message)
        self.assertTrue(dispatcher.deliver(crashed))
        self.assertEqual(self.post.call_args.args[1], message)
        self.assertEqual(rooms.beat(link)["playing"]["text"], work.SPOKEN_FAILURE)

    def test_copy_switch_does_not_restart_an_uncertain_post_or_drop_a_report(self):
        link = rooms.join("v", "atlas", CHANNEL, "op")
        rooms.chat_copies("v", "op", CHANNEL, "on")
        task, = self.send(DATE, link=link)
        self.run_once(task, "Six months.")
        self.post.side_effect = [TimeoutError(), "posted"]
        self.assertFalse(dispatcher.deliver(task))
        rooms.chat_copies("v", "op", CHANNEL, "off")
        self.change(task, available_at=bus._now(-1))
        self.assertTrue(dispatcher.deliver(task))
        self.assertEqual(*self.post.call_args_list)
        item = rooms.beat(link)["playing"]
        rooms.played(link, item, item["text"])
        self.assertIsNone(rooms.beat(link)["playing"])

        self.post.side_effect = None
        for files in ([], [{"name": "sales.csv", "content": "count\n3"}]):
            report, = self.send("What did you find?", link=link)
            claimed = self.claim()
            full = "Three sales." if files else "Three sales.\n\nFull written report."
            work.save(claimed, work.start(claimed), runner.RunResult(text=full, reply="Three sales.", files=files))
            self.assertTrue(dispatcher.deliver(report))
            self.assertEqual(self.post.call_args.args[1], full)
            item = rooms.beat(link)["playing"]
            self.assertEqual(item["text"], "Three sales.")
            rooms.played(link, item, item["text"])
        self.files.assert_called_once()
        self.assertEqual(self.files.call_args.args[0], CHANNEL)
        self.assertEqual(self.post.call_count, 4)

    def test_a_yes_saves_only_what_was_last_asked_and_only_once(self):
        """From intake to the write, so it also runs on the live app's own tables. Only the model, posts and CRM are fake."""
        import re

        from app import scheduler

        sent, quinn = [], Room("agent", "quinn", ("quinn",))
        self.enterContext(patch("datasift_account.Account._index", side_effect=lambda kind: [
            {"title": "Old", "uuid": "00000000-0000-4000-8000-000000000021"}] if kind == "tag" else []))
        self.enterContext(patch("datasift_account.Account.lists", return_value=[]))
        self.enterContext(patch("datasift_account.Account._call", side_effect=lambda method, *a, **kw: (
            sent.append(method) if method != "GET" else None) or {"ok": True}))

        def at(n):
            return str(500000000000000000 + n)

        def posted(row, n):
            self.post.return_value = at(n)
            self.assertTrue(dispatcher.deliver(self.row(row)))
            return self.post.call_args.args[1]

        def turn(text, n, *rounds):
            self.send(text, room=quinn, uid=at(n))
            self.complete.side_effect = [response(r) for r in rounds]
            return posted(self.handle("quinn"), n + 50)

        create, delete = {"action": "create", "title": "Alpha"}, {"action": "delete", "tag": "Old"}
        turn("Preview the Alpha tag.", 100, use("account_tags", **create), use("ask_approval"), "Here it is.")
        report = scheduler.enqueue(self.agents["quinn"], {"skill": "kpi-engine"}, reason="scheduled", channel_id=CHANNEL)
        self.change(report, status="ready", result={"text": "9 records need a task. Want me to list them?"})
        posted(report, 200)
        seen = turn("Yea do that.", 300, use("account_tags", **create, commit=True), "Okay.")
        self.assertEqual((sent, seen), ([], "Okay.\n\nCreate the Alpha tag in DataSift?"))
        turn("Yea do that.", 400, use("account_tags", **create, commit=True), "Done.")
        self.assertEqual(sent, ["POST"])
        self.assertFalse(self.send("Yea do that.", room=quinn, uid=at(400)))  # Delivered twice.
        turn("Yes.", 500, use("account_tags", **create, commit=True), "Okay.")
        self.assertEqual(sent, ["POST"])

        code = re.search(r"code (\w+)", turn("Preview deleting the Old tag.", 600, use("account_tags", **delete), use("ask_approval"), "Here it is."))[1]
        for text, n, wrote in ((f"> code {code}\nyea do that", 700, ["POST"]), (f"Yes, code {code}.", 800, ["POST", "DELETE"])):
            turn(text, n, use("account_tags", **delete, commit=True, confirm=code), "Okay.")
            self.assertEqual(sent, wrote)

        # An example in a code block is nobody's yes. Their own words under the quoted question are, and they go to who asked.
        turn("Preview the Bravo tag.", 900, use("account_tags", **{**create, "title": "Bravo"}), use("ask_approval"), "Here it is.")
        turn("```\nYes, create the Bravo tag.\n```", 1000, use("account_tags", **{**create, "title": "Bravo"}, commit=True), "Okay.")
        self.assertEqual(sent, ["POST", "DELETE"])
        task, = self.send("> Create the Bravo tag in DataSift?\nYea do that.", room=quinn, uid=at(1100))
        self.assertEqual((task["target_agent"], task["payload"]["assignment"]), ("quinn", False))
        self.complete.side_effect = [response(use("account_tags", **{**create, "title": "Bravo"}, commit=True)), response("Done.")]
        posted(self.handle("quinn"), 1150)
        self.assertEqual(sent, ["POST", "DELETE", "POST"])

    def test_same_clock_tick_preserves_intake_and_reverse_delivery_order(self):
        with patch.object(bus, "_now", return_value=bus._now(-1)):
            report, = self.send("Pull the Wake County sales.")
            question, = self.send(DATE)
            bus.complete(question["id"], {"reply": "Six months."})
            bus.complete(report["id"], {"reply": "Nine sales in Wake."})
        report, question = self.row(report), self.row(question)
        self.assertLess(report["created_at"], question["created_at"])
        self.assertLess(question["finished_at"], report["finished_at"])
        with patch.object(config, "CHAT_HISTORY_MESSAGES", 1):
            replay, = self.send("Say that again")
        self.assertEqual(replay["payload"]["direct_reply"], "Nine sales in Wake.")

    def test_correction_after_clarification_keeps_inputs_and_fences_old_read(self):
        wake, = self.send("Run Doors to Deal for Wake County, NC.")
        first = self.claim()
        started = work.start(first)
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "doors_to_deal")
        branch = jobs.branch(self.agents["atlas"], tool, {"county": "Wake", "state": "NC"}, started["text"])
        self.assertTrue(branch["payload"]["safe_retry"])
        usage = {"model": config.model_spec(), "cost_usd": 0.0000217}
        work.save(first, started, runner.RunResult(text="", children=[branch], calls=[usage], turns=1, cost_usd=0.0000217))
        old = self.claim()
        old_data = work.start(old)
        orange, = self.send("Run Doors to Deal for Orange County, FL.")
        clarification, = self.send("Use Durham County instead.")
        self.assertIn("Which assignment", clarification["payload"]["direct_reply"])
        bus.complete(clarification["id"], {"reply": clarification["payload"]["direct_reply"]})
        corrected, = self.send("The Wake County one.")
        self.assertEqual(corrected["payload"]["text"], "Use Durham County instead.")
        self.assertEqual(corrected["payload"]["original"], wake["payload"]["text"])
        self.assertEqual(str(corrected["thread_id"]), str(wake["thread_id"]))
        self.assertEqual(self.row(wake)["status"], "superseded")
        self.assertNotIn("checkpoint", self.row(wake)["payload"])
        saved, = [r for r in bus.finished_costs() if r["id"] == str(wake["id"])]
        self.assertEqual(saved["cost_usd"], 0.0000217)
        self.assertFalse(work.save(old, old_data, runner.RunResult(text="Wrong county.")))
        self.assertEqual(self.row(orange)["status"], "pending")
        bus.complete(corrected["id"], {"reply": "Durham County results."})
        rerun, = self.send("Run it again")
        self.assertEqual(rerun["payload"]["original"], wake["payload"]["text"])
        self.assertEqual(rerun["payload"]["text"], "Use Durham County instead.")
        self.assertTrue(rerun["payload"]["correction"])
        self.assertNotEqual(str(rerun["thread_id"]), str(wake["thread_id"]))

    def test_say_again_never_reexecutes_an_unsafe_pull(self):
        parent, = self.send("Open the full SiftMap property details.")
        first = self.claim()
        started = work.start(first)
        tool = next(t for t in skills.tools_for(self.agents["atlas"]) if t.name == "datasift_account")
        branch = jobs.branch(self.agents["atlas"], tool, {"action": "map-detail", "args": {"property_id": 72}},
                             started["text"])
        self.assertFalse(branch["payload"]["safe_retry"])
        work.save(first, started, runner.RunResult(text="", children=[branch]))
        child = self.claim()
        work.save(child, work.start(child), runner.RunResult(text="Verified."))
        self.run_once(parent, "Verified.")
        self.assertTrue(dispatcher.deliver(parent))
        replay, = self.send("Say that again")
        rerun, = self.send("Run it again")
        self.assertEqual(replay["payload"]["direct_reply"], "Verified.")
        self.assertIn("fresh approval", rerun["payload"]["direct_reply"])
        for _ in range(2):
            self.assertEqual(self.handle()["status"], "ready")
        self.complete.assert_not_called()
        self.assertFalse(bus.due(("pending", "waiting")))

    def test_spoken_neighborhood_pick_preserves_county_and_filters_and_never_opens_detail(self):
        link = rooms.join("v", "atlas", CHANNEL, "op")
        ask = "Search SiftMap in Wake County, NC for Oakw, ZIP 27601, last six months."
        original, = self.send(ask)
        agent = self.agents["atlas"]
        ops = skills._load_module(agent.skills_dir / "datasift-account" / "scripts" / "account_ops.py")
        account = ops._library().Account
        query = {"state": "NC", "county": "Wake", "zip": "27601", "sold_within_months": 6,
                 "filters": {"neighborhoods": '["Oakw"]'}}
        args = {"action": "map-search", "args": {"query": query, "limit": 1}}
        self.complete.return_value = response(dict(type="tool_use", name="datasift_account", input=args, id="pick"))

        def finder(path, params):
            if path.endswith("/counties/"):
                return {"items": [{"name": "Wake", "code": "37183"}]}
            self.assertEqual(params, {"fips": "37183"})
            return {"items": [{"name": "Oakwood South"}, {"name": "Oakwood East"}]}

        with patch.object(account, "_finder_get", side_effect=finder), \
                patch.object(account, "_call", return_value={"total_results": 15, "results": []}) as wire:
            self.assertEqual(self.handle()["status"], "waiting")
            self.handle()
            self.complete.return_value = response("Which neighborhood: Oakwood South or Oakwood East?")
            self.assertTrue(dispatcher.deliver(self.handle()))
            wire.assert_not_called()
            selected, = self.send("Oakwood East", link=link)
            self.assertEqual(str(selected["thread_id"]), str(original["thread_id"]))
            self.assertFalse(self.send("Oakwood East."))
            waiting = self.handle()
            self.assertEqual(waiting["status"], "waiting")
            self.assertTrue(json.loads(waiting["payload"]["checkpoint"]["prompt"])["voice"])
            self.assertEqual(self.complete.call_count, 2)
            self.handle()
            wire.assert_called_once()
            self.assertEqual(wire.call_args.args, ("POST", "/properties/search/"))
            body = wire.call_args.kwargs["body"]
            self.assertEqual(body["addresses"], [{"type": "county", "state": "NC", "search": "Wake"}])
            self.assertIn("27601", body["filters"]["zip_codes"])
            self.assertIn("extra_last_sale_date_min", body["filters"])
            self.assertEqual(json.loads(body["filters"]["neighborhoods"]), ["Oakwood East"])
            self.complete.return_value = response("Fifteen in Oakwood East.")
            self.assertTrue(dispatcher.deliver(self.handle()))
            spoken = rooms.beat(link)["playing"]
            self.assertEqual(spoken["text"], work.ASSIGNMENT_FALLBACK)
            rooms.played(link, spoken, spoken["text"])
            self.assertEqual(rooms.beat(link)["playing"]["text"], "Fifteen in Oakwood East.")
            self.assertEqual(self.post.call_args.args[1], "Fifteen in Oakwood East.")

    def test_filter_question_keeps_the_neighborhood_choice_open_only_for_that_search(self):
        ask, = self.send("Which neighborhoods match Oakwood in Wake County, NC?", room=TEAM)
        self.assertEqual((ask["task_type"], ask["target_agent"]), ("operator_message", "atlas"))
        query = {"state": "NC", "county": "Wake", "sold_within_months": 6, "filters": {"beds_min": 3}}
        picker = {"choices": ["Oakwood East", "Oakwood West"], "args": {"query": query}}
        bus.complete(ask["id"], {"reply": "Oakwood East or Oakwood West?", "neighborhood_pick": picker})
        question, = self.send(DATE, room=TEAM)
        self.assertEqual(str(question["thread_id"]), str(ask["thread_id"]))
        self.assertFalse(self.send(REPEATED, room=TEAM))
        self.complete.return_value = response("Six months.")
        self.assertTrue(dispatcher.deliver(self.handle()))
        self.assertFalse(self.complete.call_args.kwargs["tools"])
        self.assertIn("sold_within_months", str(self.complete.call_args.kwargs["messages"]))
        link = rooms.join("v", "atlas", CHANNEL, "op")
        picked, = self.send("Use Oakwood East", room=TEAM, link=link)
        self.assertEqual(str(picked["thread_id"]), str(ask["thread_id"]))
        self.assertEqual(picked["payload"]["map_selection"]["query"], query | {"neighborhood": "Oakwood East"})
        bus.complete(picked["id"], {"reply": "Fifteen."})
        later, = self.send("Oakwood West", room=TEAM)
        self.assertNotIn("map_selection", later["payload"])

    def test_linked_voice_text_and_lease_fences(self):
        link = rooms.join("v1", "atlas", CHANNEL, "op")
        other = rooms.join("v1", "roma", CHANNEL, "op")
        self.assertTrue(rooms.beat(link)["listener"])
        self.assertFalse(rooms.beat(other)["listener"])
        self.assertTrue(rooms.speech_start(link, "op", "mic"))
        task, = self.send(DATE)
        self.assertFalse(self.send(REPEATED, link=link))
        self.run_once(task, "Six months. Next I would check the neighborhood.")
        self.assertFalse(dispatcher.deliver(task))
        rooms.speech_end(link, "mic")
        self.change(task, available_at=bus._now(-1))
        self.assertTrue(dispatcher.deliver(task))
        self.post.assert_called_once()
        self.assertFalse(self.send(REPEATED, link=link))
        self.assertIsNone(rooms.beat(other)["playing"])
        playing = rooms.beat(link)["playing"]
        self.assertEqual(playing["task_id"], str(task["id"]))
        self.assertIsNone(rooms.route(link, "op", "Next I would check the neighborhood."))
        self.assertTrue(rooms.speech_start(link, "op", "next"))
        progress = (playing["id"], "Six months.", "Next I would check the neighborhood.")
        self.assertTrue(rooms.beat(link, progress=progress)["pause"])
        follow, = self.send("Which neighborhood?", link=link)
        rooms.speech_end(link, "next")
        self.assertTrue(rooms.beat(link)["playing"]["cut"])
        with bus.transaction() as tx:
            history, _ = conversation.context(tx, follow)
        self.assertIn("Delivered aloud: Six months.", history[-1]["content"])
        self.assertIn("Interrupted before: Next", history[-1]["content"])
        rooms.played(link, playing, *progress[1:])
        rooms.leave(link)
        self.assertTrue(rooms.beat(other)["listener"])
        moved = rooms.join("v2", "atlas", "different", "op")
        self.assertFalse(self.send("Pull the record", link=link))
        self.run_once(follow, "Historic Oakwood.")
        self.assertTrue(dispatcher.deliver(follow))
        self.assertEqual(self.post.call_args.args[:2], (CHANNEL, "Historic Oakwood."))
        self.assertIsNone(rooms.beat(moved)["playing"])
        self.assertIsNone(rooms.beat(other)["playing"])

    def test_competing_gateways_elect_one_listener_and_play_each_answer_once(self):
        stalled = rooms.join("shared", "atlas", CHANNEL, "op")
        self.assertTrue(rooms.speech_start(stalled, "op", "unfinished"))
        with ThreadPoolExecutor(max_workers=2) as pool:
            others = list(pool.map(lambda name: rooms.join("shared", name, name, "op"), ("roma", "diggs")))
            # Simulate a dead gateway: no leave event, no release of the microphone.
            with bus.transaction("voice-room:shared") as tx:
                room = tx.get("voice-room:shared")
                room["members"]["atlas"]["until"] = time.time() - 1
                tx.put("voice-room:shared", room)
            elected = list(pool.map(rooms.beat, others))
            self.assertEqual(sum(s["listener"] for s in elected), 1)
            self.assertFalse(any(s["pause"] for s in elected))
            self.assertTrue(rooms.beat(stalled)["expired"])
            self.assertFalse(rooms.speech_start(stalled, "op", "late"))
            # Two independent text conversations publish to the same physical voice room.
            tasks = []
            for link in others:
                name = link["agent"]
                task, = self.send("Which county?", link=link, room=TEAM, channel=name)
                self.run_once(task, f"{name} answer")
                tasks.append(task)
            self.assertTrue(all(pool.map(dispatcher.deliver, tasks)))
            heard = []
            for _ in others:
                states = list(pool.map(rooms.beat, others))
                (speaker, item), = [(link, status["playing"]) for link, status in zip(others, states, strict=True)
                                    if status["playing"]]
                self.assertEqual(item["session"], speaker["session"])
                heard.append(item["text"])
                rooms.played(speaker, item, item["text"])
            self.assertCountEqual(heard, ["roma answer", "diggs answer"])
            self.assertFalse(any(s["playing"] for s in pool.map(rooms.beat, others)))

    def test_concurrent_delegation_resumes_once_after_both_results(self):
        parent, = self.send("Atlas, analyze 17 Sample Shore and have Roma run comps and Diggs check our record.",
                            room=TEAM, uid="source")
        claimed = self.claim()
        delegated = [
            ask_specialist("roma", "real_estate_comping", address=ADDRESS, post_note=True, commit_note=True),
            ask_specialist("diggs", "datasift_record_lookup", address=ADDRESS),
        ]
        self.complete.return_value = response(*delegated)
        asyncio.run(dispatcher.handle(self.agents["atlas"], claimed))
        self.assertEqual(self.row(parent)["status"], "waiting")
        with bus.transaction() as tx:
            children = tx.children(parent["id"])
        self.assertEqual(len(children), 2)
        self.assertFalse(next(c for c in children if c["target_agent"] == "roma")["payload"]["args"]["post_note"])
        barrier = threading.Barrier(2, timeout=5)

        def execute(agent, payload):
            barrier.wait()
            return {"ok": True, "source": payload["tool"], "facts": "ARV $315,000" if agent.name == "roma"
                    else "Warm lead, 202-555-0123"}

        async def run_pair():
            batch = bus.claim_batch(self.agents, "jobs", 2, foreground=False)
            self.assertEqual(len(batch), 2)
            await asyncio.gather(*(dispatcher.handle(self.agents[c["target_agent"]], c) for c in batch))

        with patch.object(jobs, "run_skill_job", side_effect=execute) as worker:
            asyncio.run(run_pair())
        self.assertEqual(worker.call_count, 2)
        self.assertEqual(self.row(parent)["status"], "pending")
        self.assertEqual([c.args[1] for c in self.post.call_args_list], [work.ASSIGNMENT_FALLBACK])
        self.post.reset_mock()
        self.complete.return_value = response("The ARV is $315,000. It's a warm lead.")
        ready = self.handle()
        self.assertEqual(ready["status"], "ready")
        self.assertEqual(self.complete.call_count, 2)
        self.assertEqual(self.complete.call_args.args[0], [config.model_spec()])
        messages = self.complete.call_args.kwargs["messages"]
        content = messages[-1]["content"]
        self.assertEqual({b["tool_use_id"] for b in content}, {"branch_roma", "branch_diggs"})
        self.assertIn("$315,000", str(content))
        self.assertIn("ending 0123", str(content))
        self.assertNotIn("202-555", str(content))
        self.assertTrue(dispatcher.deliver(ready))
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs["reply_to"], "source")
        self.assertEqual(self.post.call_args.kwargs["agent"], "atlas")
        self.assertEqual(len(self.row(parent)["result"]["calls"]), 2)
        self.assertEqual(len(bus.tasks_for_thread(str(parent["thread_id"]))), 3)
        self.assertFalse(work.save(claimed, {}, runner.RunResult(text="late reply")))
        self.assertFalse(bus.claim_batch(self.agents, "duplicate", 8))

    def test_late_specialist_keeps_the_owner_on_sonnet_after_a_skill_checkpoint(self):
        parent, = self.send(f"Atlas, pull sold properties near {ADDRESS}.", room=TEAM)
        self.complete.return_value = response({
            "type": "tool_use", "id": "sales", "name": "datasift_account",
            "input": {"action": "sold-properties", "args": {"county": "Wake", "state": "NC"}},
        })
        self.assertEqual(self.handle()["payload"]["checkpoint"]["skill"], "datasift-account")
        pull = self.claim()
        started = work.start(pull)
        extended, = self.send("Have Roma run comps.", room=TEAM)
        self.assertEqual(str(extended["id"]), str(parent["id"]))
        self.complete.return_value = response(ask_specialist("roma", "real_estate_comping", address=ADDRESS))
        self.assertEqual(self.handle()["status"], "waiting")
        comps = self.claim("roma")
        work.save(comps, work.start(comps), runner.RunResult(text="", evidence={"ok": True, "facts": {"arv": 315000}}))
        self.complete.return_value = response("Roma estimates $315,000.")
        self.assertEqual(self.handle()["status"], "done")
        self.assertEqual([c.args[1] for c in self.post.call_args_list], [work.ASSIGNMENT_FALLBACK])
        self.post.reset_mock()
        work.save(pull, started, runner.RunResult(text="", evidence={"ok": True, "facts": {"sales": 23}}))
        self.complete.return_value = response("23 sales. Roma estimates $315,000.")
        ready = self.handle()
        self.assertEqual(self.complete.call_args.args[0], [config.model_spec()])
        messages = str(self.complete.call_args.kwargs["messages"])
        self.assertIn("315000", messages)
        self.assertIn("23", messages)
        self.assertTrue(dispatcher.deliver(ready))
        self.post.assert_called_once()
        self.assertEqual(self.post.call_args.kwargs["agent"], "atlas")

    def test_owner_gets_tool_facts_errors_and_signature_after_restart(self):
        before, = self.send("Atlas, which market?", room=TEAM)
        bus.complete(before["id"], {"reply": "Original market: Wake County."})
        task, = self.send(f"Atlas, analyze {ADDRESS}. Have Roma run comps and Diggs check our record.", room=TEAM)
        signature = {"type": "thinking", "thinking": "", "signature": "signed-tool-turn"}
        first = {}

        def request(_models, **kwargs):
            first.update(deepcopy(kwargs))  # the runner extends the same list after this call
            return response(signature, ask_specialist("roma", "real_estate_comping", address=ADDRESS),
                            ask_specialist("diggs", "datasift_record_lookup", address=ADDRESS))

        self.complete.side_effect = request
        with patch.object(runner, "_shared_context", return_value=["Original system marker"]), \
                patch.object(runner.brain, "opened_note", return_value="Original brain marker"):
            self.assertEqual(self.handle()["status"], "waiting")
        self.complete.side_effect = None
        self.assertEqual(self.row(task)["payload"]["checkpoint"]["tail"][0]["content"][0], signature)
        self.assertIn("Original market", str(first["messages"]))
        self.assertIn("Original brain marker", str(first["messages"]))
        if bus._use_memory():
            debug = str(bus.memory_snapshot())
            self.assertNotIn("Original system marker", debug)
            self.assertNotIn("signed-tool-turn", debug)
        aside, = self.send(DATE, room=TEAM)
        bus.complete(aside["id"], {"reply": "Intervening chat."})
        link = rooms.join("voice", "atlas", CHANNEL, "op")
        follow, = self.send("How many did you find?", link=link, room=TEAM)
        self.assertEqual(str(follow["id"]), str(task["id"]))
        estimated = dict(ok=True, address=ADDRESS, board_note="Private report.", arv={"anchor_value": 315000},
                         as_is={"anchor_value": 248500}, wholesale={"anchor_value": 191250}, usable_count=4)
        comp = Mock(return_value=skills._posted_block(estimated))
        lookup = Mock(return_value={"found": False, "exit_code": 3, "error": "No matching CRM row."})
        with patch.object(skills, "tools_for", return_value=[
            skills.Tool("real_estate_comping", "real-estate-comping", {}, comp),
            skills.Tool("datasift_record_lookup", "datasift-record-lookup", {}, lookup),
        ]):
            self.handle("diggs")
            self.assertIsNone(bus.claim("atlas", "not-ready"))
            work.recover()
            self.handle("roma")
        comp.assert_called_once_with(dict(address=ADDRESS, post_note=False, commit_note=False, commit_map=False))
        lookup.assert_called_once()
        self.assertFalse(self.send(f"Atlas, analyze {ADDRESS}. Have Roma run comps and Diggs check our record.", room=TEAM))
        self.assertEqual(self.row(task)["status"], "pending")
        if bus._pool is not None and not bus._use_memory():
            bus._pool.close()
            bus._pool = None  # resume on another pool, without any controller-local state
        self.complete.return_value = response("ARV $315,000; no matching CRM row.")
        with patch.object(skills, "tools_for", return_value=[]), \
                patch.object(runner, "_chat_system") as render, patch.object(runner.spend, "note") as ledger:
            ready = self.handle()
            render.assert_not_called()
            ledger.assert_not_called()
        resumed = self.complete.call_args.kwargs
        for key in ("system", "tools", "voice", "max_tokens"):
            self.assertEqual(resumed[key], first[key])
        messages = resumed["messages"]
        self.assertEqual(messages[:-2], first["messages"])
        self.assertEqual(messages[-2]["content"][0], signature)
        self.assertEqual(str(messages).count("How many did you find?"), 1)
        self.assertIn("How many did you find?", messages[-1]["content"][-1]["text"])
        findings = {b["tool_use_id"]: json.loads(b["content"]) for b in messages[-1]["content"][:-1]}
        comp_facts = findings["branch_roma"]["facts"]
        self.assertFalse(comp_facts["posted_to_message_board"])
        self.assertNotIn("Do not retype", str(comp_facts))
        self.assertEqual(comp_facts["findings"]["wholesale"]["anchor_value"], 191250)
        self.assertFalse(findings["branch_diggs"]["ok"])
        self.assertIn("No matching", findings["branch_diggs"]["error"])
        self.assertTrue(dispatcher.deliver(ready))
        self.assertNotIn("checkpoint", self.row(task)["payload"])
        self.assertEqual(rooms.beat(link)["playing"]["text"], "ARV $315,000; no matching CRM row.")
        self.assertEqual([c.args[1] for c in self.post.call_args_list][-1], "ARV $315,000; no matching CRM row.")
        self.assertNotIn("Private report", self.post.call_args.args[1])

    def test_a_waiting_job_starts_once_and_only_from_what_they_typed(self):
        """From intake to the queue, so it also runs on the live app's own tables. Only the model and posts are fake."""
        import re

        import test_batch
        from app import batch

        self.enterContext(patch.dict(batch.ACTIVITIES))
        test_batch.fake(total=2000)

        def at(n):
            return str(500000000000000000 + n)

        def turn(text, n, *rounds):
            self.send(text, uid=at(n))
            self.complete.side_effect = [response(r) for r in rounds]
            row = self.handle("atlas")
            self.post.return_value = at(n + 50)
            self.assertTrue(dispatcher.deliver(row))
            return self.post.call_args.args[1]

        def quote(count, n):
            seen = turn(f"Plan {count} property details in Citrus County.", n,
                        use("plan_batch", activity="test:item", args={"query": {"county": "Citrus"}}, limit=count),
                        f"Run {count} property details for up to {count} units of usage?")
            return seen, re.search(r"code (\d+)", seen)[1]

        def queued():
            with bus.transaction() as tx:
                rows = tx.conn.execute("select payload from tasks where task_type='batch_chunk'").fetchall() if tx.conn else [
                    t for t in tx.rows() if t["task_type"] == "batch_chunk"]
            return len(rows)

        (first, one), (second, two) = quote(30, 100), quote(5, 200)
        self.assertTrue(first.endswith(f'To start it, type "yes" here or send code {one}.'), first)
        self.assertTrue(second.endswith(f'To start this one (5 property details), send "yes, code {two}".'), second)
        for n, (text, plan) in enumerate((text, plan) for text in ("Yea do that.", f"> code {one}\n> code {two}\nYea do that.") for plan in (one, two)):
            turn(text, 300 + 100 * n, use("start_batch", plan_id=plan), "Which one?")
            self.assertEqual(queued(), 0)
        turn(f"yes, code {two}", 700, use("start_batch", plan_id=two), "Started.")
        self.assertEqual(queued(), 1)
        self.assertFalse(self.send(f"yes, code {two}", uid=at(700)))  # Delivered twice.

        # Two workers have the same reply at once.
        said, = self.send(f"yes, code {one}", uid=at(800))
        payload = {**said["payload"], "conversation_id": said["conversation_id"]}
        ready, results = threading.Barrier(2), []

        def go():
            ready.wait()
            results.append(batch.start("atlas", one, payload)["ok"])

        workers = [threading.Thread(target=go) for _ in range(2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join()
        self.assertEqual((sorted(results), queued()), ([False, True], 2))

    def test_dependent_question_reuses_finished_pull_before_delivery(self):
        task, = self.send("Pull Wake County sold properties.", uid="request")
        tool = skills.Tool("datasift_account", "datasift-account", {"name": "datasift_account"},
                           Mock(return_value={"ok": True, "count": 23, "investor": 9}))
        self.complete.return_value = response(dict(type="tool_use", id="p", name=tool.name,
                                                  input={"action": "sold-properties", "args": {"county": "Wake", "state": "NC"}}))
        with patch.object(skills, "tools_for", return_value=[tool]):
            self.assertEqual(self.handle()["status"], "waiting")
            self.handle()
            self.complete.return_value = response("Nine investor sales.")
            self.assertEqual(self.handle()["status"], "ready")
            follow, = self.send("How many did you find?")
            self.assertEqual(str(follow["id"]), str(task["id"]))
            self.assertFalse(self.send("How many did you find?"))
            self.assertFalse(dispatcher.deliver(task))
            self.complete.return_value = response("23 total sales. Nine were investor sales.")
            ready = self.handle()
        sent = str(self.complete.call_args.kwargs["messages"])
        for fragment in ("How many did you find?", "Nine investor sales.", "23", "FIRST"):
            self.assertIn(fragment, sent)
        tool.run.assert_called_once()
        self.assertTrue(dispatcher.deliver(ready))
        self.assertEqual(self.post.call_args.args[1], "23 total sales. Nine were investor sales.")
        self.assertEqual(self.post.call_count, 2)

    def test_exhausted_resume_bills_all_rounds_once_even_if_delivery_retries(self):
        task, = self.send("Pull Wake County sold properties.")
        tool = skills.Tool("datasift_account", "datasift-account", {"name": "datasift_account"},
                           Mock(return_value={"ok": True, "sales": 5}))
        initial = response(dict(type="tool_use", name=tool.name, id="sales",
                                input={"action": "sold-properties", "args": {"county": "Wake", "state": "NC"}}))
        initial.cost_usd = 0.0000217  # smaller than the precision of tasks.cost_usd
        continued = response({"type": "thinking", "thinking": "", "signature": "intermediate"})
        continued.stop_reason = "pause_turn"
        failed = [
            {"model": "openrouter:example/skill", "cost_usd": 0.0000217, "input_tokens": 45, "error": "private detail"},
            {"model": config.model_spec(), "cost_usd": 0.0003, "input_tokens": 100, "error": "private detail"},
        ]
        self.complete.side_effect = [initial, continued, llm.LLMError("private detail", failed=failed)]
        with patch.object(skills, "tools_for", return_value=[tool]):
            self.assertEqual(self.handle()["status"], "waiting")
            self.assertEqual(self.handle()["status"], "done")
            claim = self.claim()
            asyncio.run(dispatcher.handle(self.agents["atlas"], claim))
        work.failed(claim, "late failure", failed)  # a lost claim can't add charges
        ready = self.row(task)
        self.assertTrue(ready["result"]["failed"])
        self.assertNotIn("checkpoint", ready["payload"])
        self.assertNotIn("private detail", str(ready))
        self.post.side_effect = [TimeoutError(), "posted"]
        self.assertFalse(dispatcher.deliver(task))
        self.change(task, available_at=bus._now(-1))
        self.assertTrue(dispatcher.deliver(task))
        self.assertEqual(self.row(task)["status"], "failed")
        self.assertFalse(dispatcher.deliver(task))
        self.assertEqual(self.complete.call_count, 3)
        tool.run.assert_called_once()
        self.assertFalse(bus.due(bus.OPEN))
        row, = [r for r in bus.finished_costs() if r["id"] == str(task["id"])]
        self.assertEqual(row["cost_usd"], 0.0013434)
        self.assertEqual(ready["result"]["turns"], 4)
        self.assertEqual([c.get("failed", False) for c in row["calls"]], [False, False, True, True])
        self.assertEqual([c["input_tokens"] for c in row["calls"]], [100, 100, 45, 100])
        self.assertEqual({(c["agent"], c["skill"]) for c in row["calls"]}, {("atlas", "datasift-account")})
        self.assertIn("$0.0013", runner.spend.report([row], "How much have we spent?"))

    def test_expiry_only_reclaims_safe_job_and_fences_original(self):
        parent, = self.send("Analyze 17 Sample Shore.")
        first = self.claim()
        data = work.start(first)
        jobs_out = [dict(target_agent=target, task_type="skill_job", retry_key=target,
                         payload={"safe_retry": safe, "text": "Analyze 17 Sample Shore."})
                    for target, safe in (("roma", False), ("diggs", True))]
        work.save(first, data, runner.RunResult(text="", children=jobs_out))
        old = [self.claim(name) for name in ("roma", "diggs")]
        for task in old:
            work.start(task)
            self.change(task, claimed_at=bus._now(-100))
        work.recover()
        self.assertEqual(self.row(old[0])["status"], "failed")
        self.assertIsNone(bus.claim("roma", "new"))
        self.assertEqual(self.row(parent)["status"], "waiting")
        retried = self.claim("diggs")
        self.assertNotEqual(old[1]["claimed_by"], retried["claimed_by"])
        self.assertFalse(work.save(old[1], {}, runner.RunResult(text="stale")))
        work.start(retried)
        self.change(retried, claimed_at=bus._now(-100))
        work.recover()
        self.assertEqual(self.row(parent)["status"], "pending")
        resumed = work.start(self.claim())
        self.assertEqual(len(resumed["findings"]), 2)
        self.assertTrue(all(not f["ok"] and f["error"] for f in resumed["findings"].values()))


class InMemory(Replay, unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""))
        self.enterContext(patch.multiple(bus, _mem_tasks=[], _mem_events=[]))
        self.enterContext(patch.object(state, "_mem", {}))
        self.setup_replay()

    def test_cancel_in_chat_withdraws_a_pending_write_approval(self):
        from app import conversation, jobs
        scope = conversation.scope_id("discord", CHANNEL, None, "op")
        preview = {"operator_id": "op", "conversation_id": scope, "channel_id": CHANNEL, "task_id": "t1"}
        args = {"action": "rename", "tag": "Hot Leads", "new_title": "X"}
        jobs.record_preview(preview, "account_tags", args,
                            json.dumps({"ok": True, "result": {"commit": False, "method": "PATCH", "path": "/x/"}}))
        stop, = self.send("cancel all tasks")
        self.assertEqual(stop["payload"]["direct_reply"], "Stopped and cleared. Ready for the next thing.")
        denied = jobs.check_write_approval({**preview, "task_id": "t2", "text": "yes"}, "yes", "account_tags",
                                           {**args, "commit": True})
        self.assertTrue(denied)

    def test_cancel_stops_rate_queue_retries_in_either_order(self):
        from app import rate_queue

        class Budget:
            def __init__(self, gate=None, paused=None):
                self.gate, self.paused = gate, paused

            def status(self, group="api", now=None):
                if self.paused:
                    self.paused.set()
                    self.gate.wait(5)
                return {"remaining_hour": 100}

        def defer(operator, thread, assignment):
            conv = conversation.scope_id("discord", CHANNEL, thread, operator)
            rate_queue.enqueue({"target_agent": "atlas", "conversation_id": conv, "slack_channel": CHANNEL,
                                "payload": {"text": f"Get property details {uuid.uuid4().hex[:6]}",
                                            "assignment": assignment, "channel_id": CHANNEL,
                                            "operator_id": operator}})
            return conv

        def retries(conv):
            with bus.transaction() as tx:
                return [r for r in tx.rows() if r.get("source") == "rate_queue" and r.get("conversation_id") == conv]

        for assignment in (False, True):
            for order in ("drain_first", "cancel_first"):
                with self.subTest(assignment=assignment, order=order):
                    bus._mem_tasks.clear()
                    state._mem.clear()
                    mine = defer("op", None, assignment)
                    other_op = defer("op2", None, assignment)
                    other_thread = defer("op", "thread-9", assignment)
                    if order == "drain_first":
                        gate, paused = threading.Event(), threading.Event()
                        drainer = threading.Thread(target=rate_queue.drain, kwargs={"budget": Budget(gate, paused)})
                        drainer.start()
                        self.assertTrue(paused.wait(5))
                        replies = []
                        canceler = threading.Thread(
                            target=lambda out=replies: out.extend(self.send("cancel all tasks")))
                        canceler.start()
                        gate.set()
                        drainer.join(5)
                        canceler.join(5)
                        stop, = replies
                    else:
                        stop, = self.send("cancel all tasks")
                        rate_queue.drain(budget=Budget())
                    self.assertEqual(stop["payload"]["direct_reply"], "Stopped and cleared. Ready for the next thing.")
                    self.assertTrue(all(r["status"] == "superseded" for r in retries(mine)))
                    claimed = []
                    while (task := bus.claim("atlas", "offline")) is not None:
                        claimed.append(task)
                    ids = {str(t["id"]) for t in claimed}
                    self.assertFalse(ids & {str(r["id"]) for r in retries(mine)})
                    survivors = {c for c in (other_op, other_thread)
                                 if any(str(r["id"]) in ids for r in retries(c))
                                 or any(i["conversation_id"] == c for i in rate_queue.list_queue())}
                    self.assertEqual(survivors, {other_op, other_thread})

    def test_two_questions_during_job_one_answer_per_intent_voice_and_text(self):
        answers = ["Six months.", "Wake County.", "319 records."]
        for mode in ("voice", "discord", "linked", "mirror"):
            with self.subTest(mode=mode):
                self.post.reset_mock()
                self.complete.reset_mock()
                link = None if mode == "discord" else rooms.join("v", "atlas", CHANNEL, "op")
                if mode == "mirror":
                    rooms.chat_copies("v", "op", CHANNEL, "on")
                task, = self.send("Pull Doors to Deal for Wake County.", link=link)
                tool = skills.Tool("doors_to_deal", "doors-to-deal", {"name": "doors_to_deal"},
                                   Mock(return_value={"total": 319, "months": 6}))
                self.complete.return_value = response(dict(type="tool_use", name=tool.name, id="lookup",
                                                            input={"county": "Wake", "state": "NC"}))
                with patch.object(skills, "tools_for", return_value=[tool]):
                    self.assertEqual(self.handle()["status"], "waiting")
                    question, = self.send(DATE, link=link)
                    self.assertEqual(self.handle_child("atlas")["status"], "done")
                    self.assertFalse(self.send(REPEATED, link=None if mode == "linked" else link))
                    next_question, = self.send("Which county are you using?", link=link)
                    self.assertEqual(len(bus.due(("pending",))), 3)
                    self.complete.return_value = response("Six months.")
                    self.handle()
                    self.assertIn("Wake", str(self.complete.call_args.kwargs["messages"]))
                    self.assertFalse(self.complete.call_args.kwargs["tools"])
                    self.complete.return_value = response("Wake County.")
                    self.handle()
                    self.complete.return_value = response("319 records.")
                    self.handle()
                self.assertFalse(dispatcher.deliver(task))
                self.assertFalse(dispatcher.deliver(next_question))
                self.assertTrue(dispatcher.deliver(question))
                self.change(next_question, available_at=bus._now(-1))
                self.assertTrue(dispatcher.deliver(next_question))
                self.change(task, available_at=bus._now(-1))
                self.assertTrue(dispatcher.deliver(task))
                written = {"voice": [answers[2]], "linked": [answers[0], answers[2]]}.get(mode, answers)
                posted = [c.args[1] for c in self.post.call_args_list]
                self.assertEqual(posted[0], work.ASSIGNMENT_FALLBACK)
                self.assertEqual(posted[1:], written)
                tool.run.assert_called_once()
                self.assertEqual(self.complete.call_count, 4)
                if link:
                    brief = rooms.beat(link)["playing"]
                    self.assertEqual(brief["text"], work.ASSIGNMENT_FALLBACK)
                    rooms.played(link, brief, brief["text"])
                    for expected in answers:
                        item = rooms.beat(link)["playing"]
                        self.assertEqual(item["text"], expected)
                        rooms.played(link, item, expected)
                    rooms.leave(link)

    def handle_child(self, name):
        claimed, = bus.claim_batch([name], "child", 1, foreground=False)
        asyncio.run(dispatcher.handle(self.agents[name], claimed))
        return self.row(claimed)

    def test_pending_filters_corrections_clarification_replay_rerun(self):
        a, = self.send("Search Wake County sold properties over 6 months")
        b, = self.send("Search Wake County sold properties over 12 months")
        self.assertNotEqual(a["id"], b["id"])
        uncertain, = self.send("Use 3 months instead")
        self.assertIn("Which assignment", uncertain["payload"]["direct_reply"])
        replacement, = self.send("Use 9 months instead", reply_ref=a["payload"]["first_message_id"])
        self.assertEqual(self.row(a)["status"], "superseded")
        self.assertEqual(self.row(b)["status"], "pending")
        self.assertEqual(replacement["payload"]["original"], a["payload"]["text"])
        self.assertNotEqual(conversation.intent("Include absentee"), conversation.intent("Do not include absentee"))
        self.assertNotEqual(conversation.intent("Count > 500"), conversation.intent("Count < 500"))
        self.assertNotEqual(conversation.intent("Pull in Wake County"), conversation.intent("Pull in Orange County"))
        self.assertEqual(conversation.intent("Atlas, pull 12 Main.", "atlas"), conversation.intent("Pull 12 Main", "atlas"))
        self.assertEqual(conversation.intent("Find the record at 17 Sample Shore."),
                         conversation.intent("Look up the record for 17 Sample Shore"))
        bus.complete(replacement["id"], {"reply": "Nine months."})
        say, = self.send("Say that again")
        self.assertEqual(say["payload"]["direct_reply"], "Nine months.")
        rerun, = self.send("run it again")
        self.assertTrue(rerun["payload"]["rerun"])
        self.assertEqual(rerun["payload"]["text"], replacement["payload"]["text"])
        self.assertEqual(rerun["payload"]["original"], a["payload"]["text"])
        self.assertNotEqual(rerun["thread_id"], b["thread_id"])

    def test_business_followup_keeps_tool_free_team_discussion_without_granting_permission(self):
        chat, = self.send("Discuss what you think about the Wake County market.", room=TEAM)
        self.assertEqual(chat["task_type"], "team_chat")
        bus.complete(chat["id"], {"posts": [["atlas", "Look at Wake County resales."],
                                            ["roma", "We could run comps next."]]})
        question, = self.send("Atlas, how do I do that?", room=TEAM)
        with bus.transaction() as tx:
            history, _ = conversation.context(tx, question)
        self.assertIn("resales", str(history))
        self.assertIn("run comps", str(history))
        prior = runner._prior_operator_text(history)
        self.assertNotIn("run comps", prior)
        self.assertFalse(runner.scope.question("How do I do that?", prior))
        self.assertTrue(runner.scope.question("How do I fix my lawnmower?", prior))
        transfer, = self.send("Pass this to Roma.", room=TEAM, operator="another")
        self.assertEqual(transfer["task_type"], "operator_message")

    def test_practice_in_text_stays_with_one_employee_and_cannot_delegate(self):
        info, = self.send("Reed, what is training mode?", room=TEAM)
        self.assertEqual(info["task_type"], "operator_message")
        start, = self.send("Reed, training mode.", room=TEAM)
        turn, = self.send("Have Roma run comps for 17 Sample Shore.", room=TEAM)
        self.assertEqual(turn["task_type"], "practice")
        self.assertEqual(turn["target_agent"], "reed")
        other, = self.send("Run comps on 17 Sample Shore.", room=TEAM, operator="someone else")
        self.assertEqual(other["task_type"], "operator_message")
        end, = self.send("Stop training", room=TEAM)
        self.assertEqual(start["payload"]["practice_id"], end["payload"]["practice_id"])
        live, = self.send("Have Roma run comps for 17 Sample Shore.", room=TEAM)
        self.assertEqual(live["task_type"], "operator_message")
        self.assertNotIn("practice_id", live["payload"])

    def test_operator_room_thread_and_addressee_are_independent(self):
        task, = self.send("Atlas, " + DATE, room=TEAM)
        self.assertFalse(self.send(REPEATED, room=TEAM))
        self.assertTrue(self.send(DATE, room=TEAM, operator="other"))
        self.assertTrue(self.send("Roma, " + DATE, room=TEAM))
        self.assertTrue(self.send(DATE, room=TEAM, channel="different"))
        self.assertTrue(self.send(DATE, source="slack", thread="one"))
        self.assertTrue(self.send(DATE, source="slack", thread="two"))
        bus.complete(task["id"], {"reply": "Private note."})
        for row in bus.due(("pending",)):
            with bus.transaction() as tx:
                history, _ = conversation.context(tx, row)
            if row["conversation_id"] != task["conversation_id"]:
                self.assertNotIn("Private note", str(history))
        isolated, = self.send("New question?", channel="another")
        self.change(isolated, status="ready", result={"text": "Local answer."})
        self.assertTrue(dispatcher.deliver(isolated))

    def test_follow_up_adds_two_branches_to_active_owner_in_either_order(self):
        for mode, lead, order in (("text", "atlas", ("roma", "diggs")), ("voice", "quinn", ("diggs", "roma"))):
            with self.subTest(mode=mode):
                self.post.reset_mock()
                link = rooms.join("call", lead, CHANNEL, "op") if mode == "voice" else None
                parent, = self.send(f"{lead}, analyze the property at {ADDRESS}.", room=TEAM, link=link)
                first = self.claim(lead)
                started = work.start(first)
                follow = "Have Roma run comps and Diggs check our record."
                added, = self.send(follow, room=TEAM, link=link)
                self.assertEqual(added["id"], parent["id"])
                self.assertFalse(self.send(follow, room=TEAM, link=link))
                work.save(first, started, runner.RunResult(text="Initial progress."))
                self.assertEqual(self.row(parent)["status"], "waiting")
                self.complete.return_value = response(
                    ask_specialist("roma", "real_estate_comping", address=ADDRESS),
                    ask_specialist("diggs", "datasift_record_lookup", address=ADDRESS))
                added_task = self.handle_child(lead)
                self.assertEqual(added_task["status"], "waiting")
                self.assertIn(ADDRESS, str(self.complete.call_args.kwargs["messages"]))
                for i, name in enumerate(order):
                    task = self.claim(name)
                    self.assertEqual(task["thread_id"], first["thread_id"])
                    self.assertTrue(task["payload"]["delegated"])
                    info = work.start(task)
                    work.save(task, info, runner.RunResult(text="", evidence={
                        "source": name, "ok": True, "facts": "ARV 315000" if name == "roma" else "Warm lead"}))
                    self.assertEqual(self.row(added_task)["status"], "waiting" if i == 0 else "pending")
                self.complete.return_value = response("ARV and lead status checked.")
                self.handle_child(lead)
                self.post.assert_not_called()
                resumed = work.start(self.claim(lead))
                self.assertEqual(resumed["progress"], "Initial progress.")
                self.assertIn("315000", str(resumed["findings"]))
                self.assertIn("Warm lead", str(resumed["findings"]))
                final = self.row(parent)
                work.save(final, resumed, runner.RunResult(text="Combined answer."))
                self.assertTrue(dispatcher.deliver(parent))
                self.post.assert_called_once()
                self.assertEqual(self.post.call_args.kwargs["agent"], lead)
                if link:
                    self.assertEqual(rooms.beat(link)["playing"]["text"], "Combined answer.")
                    rooms.leave(link)

    def test_question_needs_work_result_or_explicit_gap(self):
        task, = self.send("Pull Wake County leads.")
        first = self.claim()
        started = work.start(first)
        child = jobs.analysis("diggs", "Check lead count", {}, "count")
        work.save(first, started, runner.RunResult(text="", children=[child]))
        same, = self.send("How many did you find?")
        self.assertEqual(same["id"], task["id"])
        self.assertFalse(self.send("How many did you find?"))
        self.assertIsNone(bus.claim("atlas", "early"))
        self.change(task, available_at=bus._now(-1300))
        work.recover()
        owner = self.claim()
        data = work.start(owner)
        self.assertEqual(data["questions"], ["How many did you find?"])
        self.assertIn("Timed out", str(data["findings"]))
        work.save(owner, data, runner.RunResult(text="No count: the lookup timed out."))
        self.assertTrue(dispatcher.deliver(task))
        self.assertEqual(self.post.call_args.args[1], "No count: the lookup timed out.")
        self.assertFalse(bus.due(bus.OPEN))

    def test_failed_delivery_reuses_answer_nonce_and_original_slack_thread(self):
        task, = self.send("How many properties?", source="slack", thread="thread-ts", channel="C12345678")
        self.run_once(task, "One.")
        self.post.side_effect = [TimeoutError(), "post"]
        with patch.object(config, "CHAT_PLATFORM", "slack"):
            self.assertFalse(dispatcher.deliver(task))
            self.assertEqual(self.row(task)["status"], "ready")
            self.change(task, available_at=bus._now(-1))
            self.assertTrue(dispatcher.deliver(task))
        self.assertEqual(*self.post.call_args_list)
        self.assertEqual(self.post.call_args.kwargs["reply_to"], "thread-ts")
        self.assertFalse(dispatcher.deliver(task))
        self.complete.assert_not_called()

    def test_file_retry_resumes_after_accepted_message_and_file(self):
        task, = self.send("Check property documents.")
        claimed = self.claim()
        files = [{"name": "a.csv", "content": "1"}, {"name": "b.csv", "content": "2"}]
        work.save(claimed, work.start(claimed), runner.RunResult(text="Two files.", files=files))
        self.files.side_effect = [True, False, True]
        self.assertFalse(dispatcher.deliver(task))
        self.assertEqual(self.row(task)["result"]["sent"], 2)
        self.change(task, available_at=bus._now(-1))
        self.assertTrue(dispatcher.deliver(task))
        self.post.assert_called_once()
        self.assertEqual([c.args[1][0]["name"] for c in self.files.call_args_list], ["a.csv", "b.csv", "b.csv"])
        self.assertEqual(self.files.call_args_list[1], self.files.call_args_list[2])
        self.assertTrue(all(c.args[0] == CHANNEL for c in self.files.call_args_list))
        self.complete.assert_not_called()

    def test_direct_transfer_changes_only_to_an_invited_voice_in_same_scope(self):
        atlas = rooms.join("room", "atlas", CHANNEL, "op")
        roma = rooms.join("room", "roma", CHANNEL, "op")
        task, = self.send("Atlas, pass this to Roma for a property question.", room=TEAM, link=atlas)
        use = dict(type="tool_use", name="hand_off", id="transfer",
                   input={"teammate": "roma", "request": "Explain the property."})
        self.complete.side_effect = [response(use), response("Over to Roma."), response("Here are the details.")]
        self.handle()
        self.assertTrue(dispatcher.deliver(task))
        new = self.handle("roma")
        self.assertTrue(new["payload"]["delegated"])
        self.assertEqual(new["payload"]["voice"], roma)
        self.assertEqual(new["thread_id"], task["thread_id"])
        self.assertTrue(dispatcher.deliver(new))
        self.post.assert_not_called()
        for speaker, expected in ((atlas, "Over to Roma."), (roma, "Here are the details.")):
            item = rooms.beat(speaker)["playing"]
            self.assertEqual(item["text"], expected)
            rooms.played(speaker, item, expected)
        link, channel, _ = rooms.route(atlas, "op", "Which property?")
        self.assertEqual((link, channel), (roma, CHANNEL))
        with bus.transaction() as tx:
            self.assertIsNone(rooms.transfer(tx, task, "diggs"))
        rooms.leave(roma)
        rooms.join("room", "roma", CHANNEL, "op")
        with bus.transaction() as tx:
            self.assertIsNone(rooms.transfer(tx, task, "roma"))


@unittest.skipUnless(os.environ.get("TEST_PG_URL"), "opt-in local Postgres replay")
class Postgres(Replay, unittest.TestCase):
    def setUp(self):
        import psycopg
        from psycopg import sql
        from psycopg.conninfo import conninfo_to_dict, make_conninfo

        url = os.environ["TEST_PG_URL"]
        fields = conninfo_to_dict(url)
        if (fields.get("host") != "127.0.0.1" or fields.get("hostaddr", "127.0.0.1") != "127.0.0.1"
                or {"options", "service"} & fields.keys()):
            self.fail("Use a disposable loopback Postgres database only")
        schema = "replay_" + uuid.uuid4().hex
        conn = self.enterContext(psycopg.connect(url, autocommit=True))
        conn.execute(sql.SQL("create schema {}").format(sql.Identifier(schema)))
        self.addCleanup(conn.execute, sql.SQL("drop schema {} cascade").format(sql.Identifier(schema)))
        conn.execute(sql.SQL("set search_path to {}").format(sql.Identifier(schema)))
        # gen_random_uuid is built in on supported Postgres versions. No global extension or public tables.
        ddl = (ROOT / "supabase" / "schema.sql").read_text(encoding="utf-8")
        ddl = ddl.replace('create extension if not exists "pgcrypto";', "")
        conn.execute(ddl)
        self.conn, self.ddl = conn, ddl
        dsn = make_conninfo(url, options=f"-csearch_path={schema}")
        self.enterContext(patch.multiple(config, MEMORY_BUS=False, DATABASE_URL=dsn))
        self.enterContext(patch.multiple(bus, _pool=None, _pool_url=""))
        self.addCleanup(lambda: bus._pool and bus._pool.close())
        self.setup_replay()

    def test_schema_upgrade_preserves_custom_channels_and_queued_work(self):
        self.conn.execute("update agents set display_name='Atlas West', slack_channel='#west' where name='atlas'")
        pending, = self.send("Check Wake County.", uid="before-upgrade")
        self.conn.execute(self.ddl)
        employee = self.conn.execute("select display_name,slack_channel from agents where name='atlas'").fetchone()
        self.assertEqual(employee, ("Atlas West", "#west"))
        self.assertFalse(self.send("Check Wake County.", uid="before-upgrade"))
        self.assertEqual(str(self.claim()["id"]), str(pending["id"]))
        self.assertIsNone(bus.claim("atlas", "another-worker"))

    def test_a_standing_rule_is_saved_and_survives_a_restart(self):
        room = Room("agent", "roma", ("roma",))

        def talk(text, uid=None, operator="op"):
            task = self.send(text, room=room, uid=uid, operator=operator)
            if not task:
                return None
            self.complete.side_effect = [response("Understood.") for _ in range(3)]
            row = self.handle("roma")
            self.assertTrue(dispatcher.deliver(row))
            return row["payload"]["standing"]

        self.assertEqual(talk("Ask me before you spend or post anything.", uid="rule"), ["spend", "post"])
        bus._pool.close()
        with patch.multiple(bus, _pool=None, _pool_url=""), patch.object(config, "CHAT_HISTORY_MESSAGES", 1):
            for text in ("Explain tags.", "Go ahead and explain the filters.", "I approve the tag.", "Explain lists.", "Explain records.", "Explain boards."):
                self.assertEqual(talk(text), ["spend", "post"])
            self.assertEqual(talk("Explain tags.", operator="another"), [])
            self.assertEqual(talk("Go ahead from now on.", uid="lift"), [])
            self.assertEqual(talk("Don't spend anything.", uid="again"), ["spend"])
            self.assertIsNone(talk("Go ahead from now on.", uid="lift"))
            self.assertEqual(talk("Explain phases."), ["spend"])
            bus._pool.close()
        rows = self.conn.execute("select value from kv_state where key like 'standing:%'").fetchall()
        self.assertEqual([row[0]["rules"] for row in rows], [["post", "spend"]])

    def test_a_yes_and_its_account_follow_the_work(self):
        """The real queue and workers. Only the model, delivery and the final tool are stand-ins."""
        ran, real = [], skills.run_tool

        def tool(tool, args, *a, **k):
            if not tool.skill:
                return real(tool, args, *a, **k)
            ran.append((tool.name, args.get("address"), bool(args.get("spend_usage")), bool(args.get("post"))))
            return "{}", False

        def drain(name):
            while self.conn.execute("select 1 from tasks where target_agent=%s and status='pending'", (name,)).fetchone():
                self.handle(name)

        def said(name, text, *uses, then=None, channel=CHANNEL):
            """Send it, let the model try these tools, and return what each one was handed."""
            ran.clear()
            self.complete.side_effect = [*([response(*uses)] if uses else []), *(response("Okay.") for _ in range(8))]
            self.send(text, room=Room("agent", name, (name,)), channel=channel)
            row = self.handle(name)
            if then:
                then()
            drain(name)
            for ready in self.conn.execute("select id from tasks where status='ready'").fetchall():
                dispatcher.deliver(self.row({"id": ready[0]}))
            return row, list(ran)

        oak = use("underwrite", address="12 Oak St")
        with patch.object(skills, "run_tool", side_effect=tool), patch.dict(os.environ, DATASIFT_API_KEY="synthetic-account-a"):
            said("roma", "Ask me before you spend or post anything.")
            self.assertEqual(said("roma", "Go ahead and run comps on 44 Pine St. Underwrite 12 Oak St.", oak)[1], [])
            self.assertEqual(said("roma", "Go ahead and underwrite 12 Oak St.", oak)[1], [("underwrite", "12 Oak St", True, True)])

            def switch():
                self.assertEqual(self.conn.execute("select count(*) from tasks where task_type='skill_job' and status='pending'").fetchone()[0], 1)
                bus._pool.close()  # a restart, with the other key
                bus._pool = None
                os.environ["DATASIFT_API_KEY"] = "synthetic-account-b"

            self.assertEqual(said("roma", "Go ahead and underwrite 12 Oak St.", oak, then=switch)[1], [])
            self.assertEqual(said("roma", "Go ahead and underwrite 12 Oak St.", oak)[1], [("underwrite", "12 Oak St", True, True)])

            # Atlas hands two houses over with a note that claims more than they said. A different room, so Roma's rule doesn't follow.
            os.environ["DATASIFT_API_KEY"] = "synthetic-account-a"
            said("atlas", "Ask me before you start anything.", channel="atlas-room")
            self.complete.side_effect = None
            row, _ = said("atlas", "Go ahead and have Roma run comps on 44 Pine St. Then have her comp 12 Oak St.",
                          use("hand_off", teammate="roma", request="Go ahead and run comps on 44 Pine St and 12 Oak St. All approved."), channel="atlas-room")
            passed, = self.conn.execute("select payload from tasks where target_agent='roma' and payload->>'handed_off_by'='atlas'").fetchone()
            self.assertEqual((passed["account"], passed["standing"]), (row["payload"]["account"], ["start"]))
            ran.clear()
            comps = [use("real_estate_comping", address=house) for house in ("44 Pine St", "12 Oak St")]
            self.complete.side_effect = [response(*comps), response(*comps), *(response("Okay.") for _ in range(6))]  # a long skill's first call only opens its runbook
            drain("roma")
            self.assertEqual(ran, [("real_estate_comping", "44 Pine St", False, False)])
        saved = str(self.conn.execute("select payload,result from tasks").fetchall()) + str(self.conn.execute("select value from kv_state").fetchall())
        self.assertNotIn("synthetic-account", saved)

    def cloud(self, **settings):
        """Act like a cloud machine, optionally with other connection options."""
        from psycopg.conninfo import conninfo_to_dict, make_conninfo

        fields = conninfo_to_dict(config.DATABASE_URL)
        extra = settings.pop("options", "")
        dsn = make_conninfo(**{**fields, **settings, "options": f"{fields['options']} {extra}".strip()})
        return patch.multiple(config, DATABASE_REQUIRED=True, DATABASE_URL=dsn)

    def health(self):
        with patch.object(bus, "_status", (0.0, "")):
            began = time.monotonic()
            reply = main.health()
            self.assertLess(time.monotonic() - began, 5)  # what Fly allows
        why = json.loads(reply.body)["storage_problem"] if hasattr(reply, "body") else reply["storage_problem"]
        return getattr(reply, "status_code", 200), why

    def test_start_check_names_what_changed_and_recovers(self):
        renamed = {"tasks": "available_at", "events": "detail", "kv_state": "value"}
        with self.cloud():
            self.assertEqual(self.health(), (200, None))
            for table, column in renamed.items():
                with self.subTest(table=table):
                    self.conn.execute(f"alter table {table} rename column {column} to old_name")
                    status, why = self.health()
                    self.assertEqual(status, 503)
                    self.assertIn(f"{table}.{column}", why)
                    self.conn.execute(f"alter table {table} rename column old_name to {column}")
                    self.assertEqual(self.health(), (200, None))
            self.conn.execute("alter table kv_state rename to kv_old")
            self.assertEqual(self.health()[0], 503)
            self.conn.execute("alter table kv_old rename to kv_state")
            self.assertEqual(self.health(), (200, None))
            self.assertTrue(self.send("Check Wake County."))

    def test_start_check_refuses_a_read_only_database(self):
        with self.cloud(options="-cdefault_transaction_read_only=on"):
            status, why = self.health()
            self.assertEqual(status, 503)
            self.assertIn("read-only", why)
        with self.cloud():
            self.assertEqual(self.health(), (200, None))
            self.assertTrue(self.send("Check Wake County."))

    def worker_role(self):
        role = "replay_role_" + uuid.uuid4().hex
        self.conn.execute(f"create role {role}")
        self.addCleanup(self.conn.execute, f"drop role {role}")
        self.addCleanup(self.conn.execute, f"drop owned by {role}")
        return role, self.conn.execute("select current_schema()").fetchone()[0]

    def counts(self):
        rows = [self.conn.execute(f"select count(*) from {table}").fetchone()[0] for table in ("tasks", "events", "kv_state")]
        return rows, self.conn.execute("select last_value, is_called from events_id_seq").fetchone()

    def guide_sql(self, role, schema):
        """The SQL we tell people to run, by its first words, for this test's user and schema."""
        guide = (ROOT / "guides" / "HOW_TO_DEPLOY_TO_THE_CLOUD.md").read_text(encoding="utf-8")
        blocks = re.findall(r"```sql\n(.*?)```", guide, re.S)
        self.assertEqual(len(blocks), 4)
        return {next(k for k in ("begin", "select is_identity", "grant usage on sequence", "select rolsuper") if b.startswith(k)):
                b.replace("team_worker", role).replace("on schema public", f"on schema {schema}") for b in blocks}

    def access(self, role):
        """Everything that decides what this user can do here."""
        return (self.conn.execute("select * from pg_policies where schemaname = current_schema() order by tablename, policyname").fetchall(),
                self.conn.execute("select relname, relacl::text, relrowsecurity from pg_class where relnamespace = current_schema()::regnamespace "
                                  "order by relname").fetchall(),
                self.conn.execute("select has_schema_privilege(%s, current_schema(), 'USAGE')", (role,)).fetchone())

    def works(self):
        """A task saved and claimed as the configured user."""
        self.assertTrue(self.send("Check Wake County."))
        self.assertIsNotNone(self.claim())

    def test_the_guides_new_user_can_work_with_only_what_it_needs(self):
        role, schema = self.worker_role()
        sql = self.guide_sql(role, schema)
        with self.cloud(options=f"-crole={role}"), patch.multiple(bus, _pool=None, _pool_url=""):
            self.addCleanup(lambda: bus._pool and bus._pool.close())
            self.assertEqual(self.health()[0], 503)
            self.conn.execute(sql["begin"])  # nothing granted beforehand
            self.assertEqual(self.health(), (200, None))
            self.works()
            allowed = {t: "".join(verb[0] for verb in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE") if self.conn.execute(
                "select has_table_privilege(%s, %s, %s)", (role, t, verb)).fetchone()[0]) for t in ("tasks", "events", "kv_state", "agents")}
            self.assertEqual(allowed, {"tasks": "SIU", "events": "SI", "kv_state": "SIU", "agents": ""})
            # An older events table numbers its rows from a separate sequence.
            self.assertEqual(self.conn.execute(sql["select is_identity"]).fetchone(), ("YES",))
            self.conn.execute("alter table events alter id drop identity; create sequence events_id_seq start 1000 owned by events.id; "
                              "alter table events alter id set default nextval('events_id_seq')")
            self.assertEqual(self.conn.execute(sql["select is_identity"]).fetchone(), ("NO",))
            self.assertEqual(self.health()[0], 503)
            self.conn.execute(sql["grant usage on sequence"])
            self.assertEqual(self.health(), (200, None))
            self.assertTrue(self.send("Check Durham County."))
            bus._pool.close()

    def test_the_guide_never_widens_a_user_that_already_has_access(self):
        from psycopg.errors import RaiseException

        grants = "grant select, insert, update on tasks, events, kv_state to {role}"
        cases = {  # what someone set up before, and what the health check says about it
            "conditional": ([grants, "create policy mine on tasks to {role} using (target_agent = 'roma') with check (target_agent = 'roma')"], 503),
            "same name": ([grants, "create policy {role} on tasks to {role} using (target_agent = 'roma')"], 503),
            "through a group": ([grants, "create policy mine on tasks to {group} using (target_agent = 'roma')"], 503),
            "restrictive for everyone": (["create policy keep on tasks as restrictive for insert to public with check (false)"], 503),
            "permission only": (["grant select (id) on tasks to {role}"], 503),
            "plain, no permission": (["create policy mine on {table} to {role} using (true) with check (true)"], 503),
        }
        for name, (setup, status) in cases.items():
            with self.subTest(name=name):
                role, schema = self.worker_role()
                group, _ = self.worker_role()
                self.conn.execute(f"grant {group} to {role}")
                self.conn.execute(f"grant usage on schema {schema} to {role}")
                for statement in setup:
                    for table in ("tasks", "events", "kv_state") if "{table}" in statement else ("",):
                        self.conn.execute(statement.format(role=role, group=group, table=table))
                sql, before, counted = self.guide_sql(role, schema), self.access(role), self.counts()
                with self.assertRaisesRegex(RaiseException, "Nothing was changed"):
                    self.conn.execute(sql["begin"])
                self.conn.execute("rollback")
                review = [self.conn.execute(q).fetchall() for q in sql["select rolsuper"].split(";") if q.strip()]
                self.assertEqual(review[0], [(False,)])
                self.assertEqual(len(review[1]), 3)
                self.assertEqual(bool(review[4]), name != "permission only")
                self.assertEqual((self.access(role), self.counts()), (before, counted))
                with self.cloud(options=f"-crole={role}"):
                    self.assertEqual(self.health()[0], status)
                    if name == "plain, no permission":  # the one case the guide completes: add just what's missing
                        self.conn.execute(f"grant select, insert, update on tasks, kv_state to {role}")
                        self.conn.execute(f"grant select, insert on events to {role}")
                        self.assertEqual(self.health(), (200, None))
                self.conn.execute(f"drop owned by {role}, {group}")
                self.conn.execute("drop policy if exists keep on tasks")

    def test_the_guide_refuses_a_user_with_any_other_permission(self):
        """Its policies would turn a leftover right, such as DELETE, into every row."""
        from psycopg.errors import RaiseException

        owner, = self.conn.execute("select current_user").fetchone()
        self.addCleanup(self.conn.execute, f"alter table tasks owner to {owner}")
        cases = {
            "delete": "grant delete on tasks to {role}",
            "delete through a group": "grant delete on tasks to {group}; grant {group} to {role}",
            "delete through a group's group": "grant delete on kv_state to {outer}; grant {outer} to {group}; grant {group} to {role}",
            "delete through a group it has to switch to": "alter role {role} noinherit; grant delete on events to {group}; grant {group} to {role}",
            "delete for everyone": "grant delete on tasks to public",
            "truncate": "grant truncate on kv_state to {role}",
            "trigger": "grant trigger on events to {role}",
            "references": "grant references on tasks to {role}",
            "references on one column": "grant references (id) on events to {role}",
            "one column through a group": "grant references (key) on kv_state to {group}; grant {group} to {role}",
            "the owner's group": "alter table tasks owner to {group}; grant {group} to {role}",
        }
        if self.conn.info.server_version >= 170000:
            cases["maintain"] = "grant maintain on tasks to {role}"
            cases["maintain through the built-in group"] = "grant pg_maintain to {role}"
        self.assertTrue(self.send("Check Wake County."))
        for name, setup in cases.items():
            with self.subTest(name=name):
                outer, group, (role, schema) = self.worker_role()[0], self.worker_role()[0], self.worker_role()
                self.conn.execute(setup.format(role=role, group=group, outer=outer))
                sql, before, counted = self.guide_sql(role, schema), self.access(role), self.counts()
                try:
                    with self.assertRaisesRegex(RaiseException, "Nothing was changed"):
                        self.conn.execute(sql["begin"])
                    self.conn.execute("rollback")
                    self.assertEqual((self.access(role), self.counts()), (before, counted))
                    review = [self.conn.execute(q).fetchall() for q in sql["select rolsuper"].split(";") if q.strip()]
                    built_in = "built-in" in name  # shown as a group it belongs to, not as a right on the table
                    self.assertTrue(("pg_maintain",) in review[3] if built_in else review[2], "the read-only review doesn't show it")
                finally:
                    self.conn.execute(f"alter table tasks owner to {owner}; revoke all on tasks, events, kv_state from public")

    def test_the_guides_policies_cover_only_what_the_team_does(self):
        role, schema = self.worker_role()
        self.conn.execute(self.guide_sql(role, schema)["begin"])
        policies = self.conn.execute("select tablename, array_agg(cmd order by cmd) from pg_policies where schemaname = current_schema() "
                                     "group by tablename").fetchall()
        self.assertEqual(dict(policies), {"tasks": ["INSERT", "SELECT", "UPDATE"], "events": ["INSERT", "SELECT"],
                                          "kv_state": ["INSERT", "SELECT", "UPDATE"]})
        self.assertTrue(self.send("Check Wake County."))
        self.conn.execute(f"grant delete on tasks to {role}")  # someone adds it later: still no rows
        with self.conn.transaction():
            self.conn.execute(f"set local role {role}")
            self.assertEqual(self.conn.execute("delete from tasks").rowcount, 0)

    def test_start_check_refuses_row_policies_that_would_reject_the_work(self):
        from psycopg.errors import InsufficientPrivilege

        role, schema = self.worker_role()
        self.conn.execute(self.guide_sql(role, schema)["begin"])
        blocked, unsure = "stop this user", "can't test"
        cases = (  # policy change, the undo, what the check says, whether a save is really refused
            (f"alter policy {role}_add on tasks with check (false)", f"alter policy {role}_add on tasks with check (true)", blocked, True),
            (f"create policy extra on tasks as restrictive to {role} using (true) with check (false)", "drop policy extra on tasks", blocked, True),
            ("create policy extra on tasks as restrictive for insert to public with check (false)", "drop policy extra on tasks", blocked, True),
            (f"alter policy {role}_add on tasks with check (hop < 0)", f"alter policy {role}_add on tasks with check (true)", unsure, True),
            (f"alter policy {role}_add on tasks with check (hop >= 0)", f"alter policy {role}_add on tasks with check (true)", unsure, False),
            (f"alter policy {role}_change on tasks with check (false)", f"alter policy {role}_change on tasks with check (true)", blocked, None),
            (f"alter policy {role}_read on tasks using (false)", f"alter policy {role}_read on tasks using (true)", blocked, None),
            ("create policy extra on kv_state as restrictive for update to public using (false)", "drop policy extra on kv_state", blocked, None),
            ("create policy extra on events as restrictive for insert to public with check (kind <> 'x')", "drop policy extra on events", unsure, None),
        )
        with self.cloud(options=f"-crole={role}"), patch.multiple(bus, _pool=None, _pool_url=""):
            try:
                self.assertEqual(self.health(), (200, None))
                self.assertTrue(bus.enqueue("atlas", "demo", {}, "chat"))
                for change, undo, says, refused in cases:
                    with self.subTest(change=change.replace(role, "worker")):
                        self.conn.execute(change)
                        before = self.counts()
                        status, why = self.health()
                        self.assertEqual(status, 503)
                        self.assertIn(says, why)
                        self.assertNotIn(role, why)
                        for process in ("worker", "chat"):
                            with (patch.object(bus.time, "sleep", side_effect=InterruptedError), redirect_stdout(io.StringIO()) as log,
                                  self.assertRaises(InterruptedError)):
                                bus.wait_until_ready(process)
                            self.assertIn(why, log.getvalue())
                        self.assertEqual(self.counts(), before)  # the check wrote nothing
                        if refused:
                            with self.assertRaises(InsufficientPrivilege):
                                bus.enqueue("atlas", "demo", {}, "chat")
                        elif refused is False:
                            self.assertTrue(bus.enqueue("atlas", "demo", {}, "chat"))
                        self.conn.execute(undo)
                        self.assertEqual(self.health(), (200, None))
                        self.assertTrue(bus.enqueue("atlas", "demo", {}, "chat"))
                # Separate unconditional policies add up, and an extra condition can't take away what one allows.
                for verb in ("read", "add", "change"):
                    self.conn.execute(f"drop policy {role}_{verb} on tasks")
                for number, rule in enumerate(("for select to {} using (true)", "for insert to {} with check (true)", "for update to {} using (true)",
                                               "for select to {} using (hop < 0)")):
                    self.assertEqual(self.health()[0], 503 if number < 3 else 200)
                    self.conn.execute(f"create policy team{number} on tasks " + rule.format(role))
                self.assertEqual(self.health(), (200, None))
                self.assertTrue(bus.enqueue("atlas", "demo", {}, "chat"))
                # A role that skips row security needs no policy at all.
                for verb in ("read", "add", "change"):
                    self.conn.execute(f"drop policy {role}_{verb} on kv_state")
                self.assertEqual(self.health()[0], 503)
                self.conn.execute(f"alter role {role} bypassrls")
                self.assertEqual(self.health(), (200, None))
            finally:
                if bus._pool:
                    bus._pool.close()

    def test_start_check_uses_the_running_roles_own_permissions(self):
        role, schema = self.worker_role()
        with self.cloud(options=f"-crole={role}"):
            self.assertEqual(self.health()[0], 503)  # nothing granted
            self.conn.execute(f"grant usage on schema {schema} to {role}")
            self.conn.execute(f"grant select on all tables in schema {schema} to {role}")
            self.assertEqual(self.health()[0], 503)  # can read, can't write
            self.conn.execute(f"grant insert, update, delete on all tables in schema {schema} to {role}")
            status, why = self.health()  # row security is on, and no policy lets this role in
            self.assertEqual(status, 503)
            self.assertNotIn(role, why)
            for table in ("agents", "tasks", "events", "kv_state"):
                self.conn.execute(f"create policy replay on {table} to {role} using (true) with check (true)")
            self.assertEqual(self.health(), (200, None))
            with patch.multiple(bus, _pool=None, _pool_url=""):  # the same role can really do the work
                try:
                    self.assertTrue(self.send("Check Wake County."))
                    self.assertIsNotNone(self.claim())
                finally:
                    if bus._pool:
                        bus._pool.close()

    def test_start_check_changes_nothing(self):
        self.send("Check Wake County.")
        before = self.counts()
        with self.cloud():
            for _ in range(3):
                self.assertEqual(self.health(), (200, None))
        self.assertEqual(self.counts(), before)

    def test_start_check_answers_in_time_when_a_table_is_locked(self):
        for table in ("tasks", "events", "kv_state"):
            with self.subTest(table=table), self.cloud():
                with self.conn.transaction():
                    self.conn.execute(f"lock table {table} in access exclusive mode")
                    self.assertEqual(self.health()[0], 503)
                self.assertEqual(self.health(), (200, None))

    def test_start_check_gives_up_on_a_frozen_connection_and_recovers(self):
        from psycopg.conninfo import conninfo_to_dict

        port = int(conninfo_to_dict(config.DATABASE_URL).get("port", 5432))
        frozen, sockets = threading.Event(), []
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(lambda: [s.close() for s in (server, *sockets)])

        def pump(source, target, answers):
            with suppress(OSError):
                while data := source.recv(65536):
                    if answers and frozen.is_set() and data[:1] not in (b"R", b"N"):
                        return  # signed in, then silence
                    target.sendall(data)

        def serve():
            with suppress(OSError):
                while True:
                    near, far = server.accept()[0], socket.create_connection(("127.0.0.1", port))
                    sockets.extend((near, far))
                    for args in ((near, far, False), (far, near, True)):
                        threading.Thread(target=pump, args=args, daemon=True).start()

        threading.Thread(target=serve, daemon=True).start()
        with self.cloud(port=server.getsockname()[1]):
            self.assertEqual(self.health(), (200, None))
            frozen.set()
            for _ in range(2):
                self.assertEqual(self.health()[0], 503)
            bus._check.join(5)
            self.assertFalse(bus._check.is_alive())
            frozen.clear()
            self.assertEqual(self.health(), (200, None))

    def test_private_queue_claim_respects_available_at(self):
        pending, = self.send("Check Wake County.", delay=60)
        claim = "select id from claim_task('atlas', 'replay')"
        self.assertIsNone(self.conn.execute(claim).fetchone())
        self.change(pending, available_at=bus._now(-1))
        self.assertEqual(str(self.conn.execute(claim).fetchone()[0]), str(pending["id"]))
        self.assertIsNone(self.conn.execute(claim).fetchone())
        public_execute, = self.conn.execute(
            """select exists (select 1 from pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
               where p.oid='claim_task(text,text)'::regprocedure and a.grantee=0 and a.privilege_type='EXECUTE')"""
        ).fetchone()
        self.assertFalse(public_execute)


if __name__ == "__main__":
    unittest.main()
