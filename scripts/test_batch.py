"""Offline: batch sizing, approval, resumable steps, stop, pause, cancel; timing ledger; rate shares.

Run: python scripts/test_batch.py
"""
from __future__ import annotations

import csv
import io
import json
import os
import re
import sys
import threading
import time
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(ROOT / "scripts"))

os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import test_shared_work as shared  # noqa: E402 — the module, so its own tests don't run again here

from app import batch, bus, chat, config, dispatcher, rooms, scheduler, skills, state, timings  # noqa: E402
from clients import throttle  # noqa: E402

PAYLOAD = {"operator_id": "op1", "channel_id": "chan1", "first_message_id": "100"}
LATER = {**PAYLOAD, "first_message_id": "200"}
setUpModule = shared.setUpModule


def quoted(agent, *args, payload, **kw):
    """Plan a job, and post its quote right after the message that asked for it."""
    out = batch.propose(agent, *args, payload=payload, **kw)
    if out["ok"]:
        with bus.transaction() as tx:
            batch.delivered(tx, {"id": "quote", "target_agent": agent, "payload": payload, "result": {
                "text": batch.ask(payload, out["question"]),
                "post_ids": [str(int(payload["first_message_id"]) + 1)]}})
    return out


def fake(name="test:item", total=50, fail=(), stop_at=None, pause_at=None, calls=None):
    calls = calls if calls is not None else []

    def run_item(item):
        calls.append(item)
        if item == stop_at:
            raise batch.StopBatch("the account is out of property usage for the month")
        if item == pause_at:
            raise batch.Pause(120, "the hourly DataSift API budget is full")
        if item in fail:
            raise RuntimeError("detail did not load")
        return {"owner": {"name": f"Owner {item}"}, "value": int(item) * 1000, "tags": ["absentee"]}

    return batch.register(batch.Activity(
        name=name, label="property details", skill="datasift-account", help="",
        count=lambda args: total,
        collect=lambda args, offset, limit: [str(i) for i in range(offset, min(total, offset + limit))],
        run_item=run_item, usage_per_item=1, usage_unit="property usage",
    ))


def drain(agent="atlas", limit=50):
    out = []
    for _ in range(limit):
        rows = [t for t in bus._mem_tasks if t["task_type"] == "batch_chunk" and t["status"] == "pending"]
        if not rows:
            break
        rows[0]["status"] = "done"
        out.append(batch.run_chunk(agent, rows[0]["payload"]))
    return out


class BatchTests(unittest.TestCase):
    def setUp(self):
        state._mem.clear()
        bus._mem_tasks.clear()
        bus._mem_events.clear()
        self.chunk = patch.object(batch, "CHUNK_SECONDS", 30)
        self.chunk.start()

    def tearDown(self):
        self.chunk.stop()
        for name in [n for n in batch.ACTIVITIES if n.startswith("test:")]:
            batch.ACTIVITIES.pop(name)

    def propose(self, activity="test:item", limit=None):
        out = quoted("atlas", activity, {"query": {"county": "Citrus"}}, limit=limit, payload=PAYLOAD)
        self.assertTrue(out["ok"], out)
        return out

    def test_plan_sizes_steps_from_speed_and_capacity(self):
        act = fake()
        sized = batch.plan(act, 50)
        # 3 s per item (unmeasured default) and 2 workers: 40 per minute, so a 30 s step holds 20.
        self.assertEqual((sized["chunk_size"], sized["chunks"]), (20, 3))
        self.assertEqual(sized["usage"], 50)
        capped = batch.plan(batch.Activity(**{**act.__dict__, "capacity": lambda: (10.0, 5, 100)}), 50)
        self.assertEqual(capped["per_minute"], 10.0)
        # 5 fit this hour; 45 more wait on a 100-per-hour window.
        self.assertGreaterEqual(capped["seconds"], 45 / 100 * 3600)

    def test_quote_needs_a_later_message_and_real_approval(self):
        fake()
        quote = self.propose(limit=30)
        self.assertEqual((quote["items"], quote["matching"], quote["steps"]), (30, 50, 2))
        plan_id = quote["plan_id"]
        self.assertIn("see the plan", batch.approval_problem("yes go ahead", plan_id, PAYLOAD))
        self.assertIn("Not approved", batch.approval_problem("hmm what would that cost", plan_id, LATER))
        self.assertIn("Not approved", batch.approval_problem("no wait, make it smaller", plan_id, LATER))
        self.assertEqual(batch.approval_problem("Go ahead I approve you doing it", plan_id, LATER), "")
        self.assertEqual(batch.approval_problem(f"code {quote['confirm_code']}", plan_id, LATER), "")
        self.assertIn("No saved plan", batch.approval_problem("yes", "missing", LATER))

    def test_steps_run_in_order_and_post_one_file(self):
        calls = []
        fake(fail=("7",), calls=calls)
        quote = self.propose()
        started = batch.start("atlas", quote["plan_id"], LATER)
        self.assertTrue(started["ok"])
        self.assertFalse(batch.start("atlas", quote["plan_id"], LATER)["ok"], "a plan starts once")
        outputs = drain()
        self.assertEqual(len(outputs), 3)
        final = outputs[-1]
        self.assertIn("Done: 49 of 50 property details", final["text"])
        self.assertIn("1 failed", final["text"])
        rows = list(csv.DictReader(io.StringIO(final["files"][0]["content"])))
        self.assertEqual(len(rows), 49)
        self.assertEqual(rows[0]["owner.name"], "Owner 0")
        self.assertEqual(rows[0]["tags"], "absentee")
        self.assertIn("failed-", final["files"][1]["name"])
        self.assertEqual(sorted(calls, key=int), [str(i) for i in range(50)])
        progress = [o["text"] for o in outputs[:-1] if o["text"]]
        self.assertTrue(any("of 50 done" in text for text in progress), progress)
        self.assertEqual(batch.status("atlas", "chan1")[0]["status"], "done")
        self.assertIsNotNone(timings.measured("batch:test:item"))

    def test_a_replayed_step_skips_saved_items(self):
        calls = []
        fake(total=10, calls=calls)
        quote = self.propose()
        batch.start("atlas", quote["plan_id"], LATER)
        row = next(t for t in bus._mem_tasks if t["task_type"] == "batch_chunk")
        part_key = f"batch:{quote['plan_id']}:part:0"
        state.put(part_key, {"ids": [str(i) for i in range(10)], "failed": [],
                             "rows": [{"id": str(i), "value": i} for i in range(6)]})
        row["status"] = "done"
        final = batch.run_chunk("atlas", row["payload"])
        self.assertEqual(calls, ["6", "7", "8", "9"])
        self.assertIn("Done: 10 of 10", final["text"])

    def test_stop_keeps_finished_items(self):
        fake(stop_at="25")
        quote = self.propose()
        batch.start("atlas", quote["plan_id"], LATER)
        final = drain()[-1]
        self.assertIn("Stopped after", final["text"])
        self.assertIn("out of property usage", final["text"])
        self.assertTrue(final["files"])
        self.assertEqual(batch.status("atlas", "chan1")[0]["status"], "stopped")

    def test_pause_requeues_the_same_step_later(self):
        fake(pause_at="3")
        quote = self.propose()
        batch.start("atlas", quote["plan_id"], LATER)
        out = drain(limit=1)[0]
        self.assertIn("paused", out["text"])
        waiting = [t for t in bus._mem_tasks if t["task_type"] == "batch_chunk" and t["status"] == "pending"]
        self.assertEqual(len(waiting), 1)
        self.assertEqual(waiting[0]["payload"]["index"], 0)
        self.assertGreater(bus.timestamp(waiting[0]["available_at"]), time.time() + 60)

    def test_cancel_stops_the_next_step(self):
        fake()
        quote = self.propose()
        batch.start("atlas", quote["plan_id"], LATER)
        with bus.transaction("x") as tx:
            self.assertEqual(batch.cancel(tx, agent="atlas", channel="chan1"), 1)
        self.assertEqual(drain(), [{"text": ""}])
        self.assertEqual(batch.status("atlas", "chan1")[0]["status"], "cancelled")

    # ── S02: an approval is bound to its reviewer, place, selection and budget ──

    def source(self, total=50, **extra):
        items = [str(i) for i in range(total)]
        calls = []

        def run_item(item):
            calls.append(item)
            return {"value": item}

        batch.register(batch.Activity(
            name="test:item", label="property details", skill="datasift-account", help="",
            count=lambda args: len(items),
            collect=lambda args, offset, limit: items[offset:offset + limit],
            run_item=run_item, usage_per_item=1, usage_unit="property usage", **extra,
        ))
        return items, calls

    def test_a_plan_stays_on_the_account_it_was_sized_for(self):
        with patch.dict("os.environ", {"DATASIFT_API_KEY": "synthetic-account-a"}) as account:
            _, calls = self.source()
            plan_id = self.propose()["plan_id"]
            account["DATASIFT_API_KEY"] = "synthetic-account-b"
            self.assertIn("account changed", batch.approval_problem("Yes", plan_id, LATER))
            self.assertFalse(batch.start("atlas", plan_id, LATER)["ok"])
            account["DATASIFT_API_KEY"] = "synthetic-account-a"
            self.assertTrue(batch.start("atlas", plan_id, LATER)["ok"])
            drain(limit=1)
            done = len(calls)
            self.assertTrue(done)
            account["DATASIFT_API_KEY"] = "synthetic-account-b"  # between two steps
            self.assertIn("account changed", drain()[-1]["text"])
            self.assertEqual(len(calls), done)
            self.assertNotIn("synthetic-account", json.dumps([state._mem, bus._mem_tasks], default=str))

    def test_another_operator_or_thread_cannot_approve(self):
        self.source()
        plan_id = self.propose()["plan_id"]
        other = {**LATER, "operator_id": "op2", "thread": "th2"}
        self.assertIn("Only the operator who asked", batch.approval_problem("Yes", plan_id, other))
        self.assertIn("another thread", batch.approval_problem("Yes", plan_id, {**LATER, "thread": "th2"}))
        self.assertFalse(batch.start("atlas", plan_id, other)["ok"])
        self.assertFalse(batch.start("atlas", plan_id, {**LATER, "thread": "th2"})["ok"])
        self.assertEqual(batch.approval_problem("Yes", plan_id, LATER), "")
        self.assertTrue(batch.start("atlas", plan_id, LATER)["ok"])

    def test_two_starts_race_and_only_one_runs(self):
        self.source()
        plan_id = self.propose()["plan_id"]
        results, barrier = [], threading.Barrier(2)

        def go():
            barrier.wait()
            results.append(batch.start("atlas", plan_id, LATER)["ok"])

        threads = [threading.Thread(target=go) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sorted(results), [False, True])
        self.assertEqual(len([t for t in bus._mem_tasks if t["task_type"] == "batch_chunk"]), 1)

    def test_same_count_different_items_refuses_to_start(self):
        items, calls = self.source()
        plan_id = self.propose()["plan_id"]
        items[3] = "swapped"
        out = batch.start("atlas", plan_id, LATER)
        self.assertFalse(out["ok"])
        self.assertIn("items changed", out["error"])
        self.assertEqual([t for t in bus._mem_tasks if t["task_type"] == "batch_chunk"], [])
        self.assertEqual(calls, [])

    def test_frozen_selection_runs_exactly_the_approved_items(self):
        items, calls = self.source(total=10)
        plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        items[:] = [f"new{i}" for i in range(10)]  # the source moves after the start
        drain()
        self.assertEqual(sorted(calls, key=int), [str(i) for i in range(10)])

    def test_large_plan_stops_when_the_selection_changes_mid_job_and_keeps_finished_rows(self):
        items, calls = self.source()
        with patch.object(batch, "FREEZE_ITEMS", 0):
            plan_id = self.propose()["plan_id"]
            batch.start("atlas", plan_id, LATER)
            first = drain(limit=1)
            items[0] = "swapped"
            final = drain()[-1]
        self.assertEqual(first[0].get("files"), None)
        self.assertIn("matching items changed", final["text"])
        rows = list(csv.DictReader(io.StringIO(final["files"][0]["content"])))
        self.assertEqual(len(rows), 20)
        self.assertEqual(len(calls), 20)

    def test_revoking_the_skill_mid_job_stops_before_the_next_step(self):
        _, calls = self.source()
        plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        drain(limit=1)
        with patch.object(batch, "_still_assigned", return_value=False):
            final = drain()[-1]
        self.assertIn("taken off Atlas", final["text"])
        self.assertEqual(len(calls), 20)
        self.assertEqual(len(list(csv.DictReader(io.StringIO(final["files"][0]["content"])))), 20)

    def test_account_out_of_usage_stops_before_opening_more(self):
        left = [25]
        _, calls = self.source(allowance=lambda: (left[0], False))
        plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        drain(limit=1)
        left[0] = 0
        final = drain()[-1]
        self.assertIn("out of property usage", final["text"])
        self.assertEqual(len(calls), 20)

    def test_approved_usage_is_a_ceiling_across_steps_and_replays(self):
        _, calls = self.source()
        plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        state.update(f"batch:{plan_id}", lambda r: ({**r, "usage_cap": 30}, None))
        final = drain()[-1]
        self.assertIn("usage you approved", final["text"])
        self.assertEqual(len(calls), 30)

    # ── F05: the operator's words decide, and a matching code never outranks a refusal ──

    REFUSED = (
        "Cancel plan {code}", "Do not run {code}", "Don't run {code}", "don’t start {code} yet", "stop {code}",
        "{code} no", "no", "nope", "never mind {code}", "hold off on {code}", "wait, {code}", "I can't approve {code}",
        "yes but only the first 10", "yes, make it 20", "go ahead with 20", "run it for half of them", "yes, but later",
        "go ahead if it's under 5 dollars", "yes unless it costs money", "maybe {code}", "not sure about {code}",
        "change {code} to 20", "reject {code}", "decline", "is {code} the code?", "yes?", "should I say go ahead?",
        "ok what does that mean", "ok let me look at it", "run it by me again", "confirm the count with me",
        "yes, but do not spend any credits", "go ahead, spend nothing", "approved, free data only",
    )
    # V01: polite, agreeable or on another subject, and still not consent to the whole job.
    UNCLEAR = (
        "Yes, just the first ten", "Go ahead and show me the plan again", "Please run it by the team first",
        "The seller said yes to a callback", "I will approve it after I review the costs",
        "yes, the first ten", "go ahead with ten of them", "approve the first page", "start it Monday", "run it past Christina",
        "yes send me the breakdown", "yes to the comps, the pull can sit", "ok so walk me through it",
        "I approve of the approach", "she approved the offer", "proceed to the next lead", "yeah he picked up",
        "go ahead and explain the usage", "confirmed the appointment for 3", "do it once the budget resets",
        "yes and add Pasco county", "sounds good for the other list", "run it in Pasco", "send the plan", "do the math",
        "is it approved", "do I approve it", "yes yes I saw it", "approved by who", "great", "thanks", "please",
        'yes "to the callback"', '"{code}"', "yes 👎", "yes/no", "Quinn, go ahead", "yes " * 200 + "to the callback",
    )
    QUOTED = (
        'you wrote "{code}"', 'what you sent said “yes, {code}”', "the 'go ahead {code}' part", "> yes {code}\nsaw this",
        "9{code}", "{code}7", "order 55{code}21", "the invoice is {code}", "call me at 555-{code}", "{code}.5",
        "tenant {code} moved out",
    )
    APPROVED = (
        "yes", "Yes.", "yep, run it", "Go ahead I approve you doing it", "approved", "ok", "Okay, thanks", "sounds good",
        "Yes, go ahead and run the whole plan.", "@Atlas yes", "Atlas, go ahead", "Yeah. Uh, go ahead and run it.",
        "yes please, all 30 properties", "let's do it", "I approve the plan", "start all 30", "ok, the cost is fine",
        "here's the code: {code}", "yes, plan {code}", "approve this plan", "go ahead with all 30", "start this job please",
        "I approve of the whole plan", "yes, let me know when it's done", "**yes** 👍", "> the plan\nyes", "start plan {code}",
        "{code}", "code {code}", "`{code}`", "Code: {code}", "confirm {code}", "yes {code}", "go ahead, all 30",
        "go ahead, 2 min is fine", "no problem, go ahead", "feel free to start it", "Proceed and ping me when it's done",
    )

    def decide(self, words):
        """The runner's own permission check, then the tool only when it was allowed."""
        from app import runner

        state._mem.clear()
        bus._mem_tasks.clear()
        fake()
        quote = self.propose(limit=30)
        text = words.format(code=quote["confirm_code"])
        payload = {**LATER, "text": text}
        tool = next(t for t in batch.tools("atlas", payload, {"datasift-account"}) if t.name == "start_batch")
        args = {"plan_id": quote["plan_id"]}
        denied = runner._permission(tool, args, payload, text, "")
        if not denied:
            tool.run(args)
        queued = [t for t in bus._mem_tasks if t["task_type"] == "batch_chunk"]
        return denied, len(queued), quote

    def test_a_refusal_change_or_question_never_starts_the_job(self):
        for words in self.REFUSED + self.UNCLEAR + self.QUOTED:
            with self.subTest(words=words):
                denied, queued, _ = self.decide(words)
                self.assertTrue(denied)
                self.assertEqual(queued, 0)

    def test_a_clear_yes_or_the_code_by_itself_starts_it_once(self):
        for words in self.APPROVED:
            with self.subTest(words=words):
                denied, queued, _ = self.decide(words)
                self.assertEqual((denied, queued), ("", 1))

    # ── V02: one reply approves one plan ──

    def tool_call(self, plan_id, payload, agent="atlas"):
        """The runner's check, then the tool: (refusal, tool result)."""
        from app import runner

        tool = next(t for t in batch.tools(agent, payload, {"datasift-account"}) if t.name == "start_batch")
        args = {"plan_id": plan_id}
        denied = runner._permission(tool, args, payload, payload["text"], "")
        return denied, None if denied else tool.run(args)

    def queued(self):
        return [t["payload"]["batch"] for t in bus._mem_tasks if t["task_type"] == "batch_chunk"]

    def reply(self, text, turn="200", **extra):
        return {**LATER, "first_message_id": turn, "text": text, **extra}

    def test_a_plain_yes_never_picks_between_two_plans(self):
        fake()
        small, large = self.propose(limit=30), self.propose(limit=50)
        for words in ("yes", "go ahead", "approved, both", "yes to both", "ok",
                      f"{small['confirm_code']} {large['confirm_code']}"):
            for plan in (small, large):
                with self.subTest(words=words, items=plan["items"]):
                    self.assertTrue(self.tool_call(plan["plan_id"], self.reply(words))[0])
        self.assertEqual(self.queued(), [])
        self.assertIn(small["confirm_code"], self.tool_call(large["plan_id"], self.reply("yes"))[0])

    def test_one_code_starts_only_its_own_plan(self):
        for pick in (0, 1):
            with self.subTest(pick=pick):
                state._mem.clear()
                bus._mem_tasks.clear()
                fake()
                plans = [self.propose(limit=30), self.propose(limit=50)]
                mine, other = plans[pick], plans[1 - pick]
                said = self.reply(f"yes, code {mine['confirm_code']}")
                self.assertTrue(self.tool_call(other["plan_id"], said)[0])
                self.assertTrue(self.tool_call(mine["plan_id"], said)[1]["ok"])
                self.assertTrue(self.tool_call(other["plan_id"], said)[0])
                self.assertEqual(self.queued(), [mine["plan_id"]])
                self.assertEqual(batch.state.get(f"batch:{mine['plan_id']}")["total"], mine["items"])
                # The other plan needs its own reply, and then a plain yes can only mean that one.
                self.assertTrue(self.tool_call(other["plan_id"], self.reply("yes", "300"))[1]["ok"])
                self.assertEqual(self.queued(), [mine["plan_id"], other["plan_id"]])

    def test_a_used_reply_is_refused_at_the_start_itself(self):
        fake()
        small, large = plans = self.propose(limit=30), self.propose(limit=50)
        self.assertIn("2 plans are waiting", batch.start("atlas", small["plan_id"], self.reply("yes"))["error"])
        both = self.reply(" ".join(p["confirm_code"] for p in plans))
        self.assertTrue(batch.start("atlas", small["plan_id"], both)["ok"])
        self.assertIn("another plan", batch.start("atlas", large["plan_id"], both)["error"])
        self.assertEqual(self.queued(), [small["plan_id"]])

    def race(self, plans):
        """Start every plan twice at once, all from the same message. It has every code, so only the lock holds one back."""
        results, barrier = [], threading.Barrier(2 * len(plans))
        said = self.reply(" ".join(p["confirm_code"] for p in plans))

        def go(plan):
            barrier.wait()
            results.append(batch.start("atlas", plan["plan_id"], said)["ok"])

        threads = [threading.Thread(target=go, args=(p,)) for p in plans * 2]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        return sorted(results)

    def test_two_workers_racing_one_reply_start_one_plan(self):
        for _ in range(20):
            state._mem.clear()
            bus._mem_tasks.clear()
            fake()
            plans = [self.propose(limit=30), self.propose(limit=50)]
            self.assertEqual(self.race(plans), [False, False, False, True])
            self.assertEqual(len(self.queued()), 1)

    def test_a_redelivered_approval_never_makes_a_second_job(self):
        fake()
        plan = self.propose(limit=30)
        self.assertTrue(self.tool_call(plan["plan_id"], self.reply("yes"))[1]["ok"])
        for _ in range(3):
            self.assertIn("already", self.tool_call(plan["plan_id"], self.reply("yes"))[0])
            self.assertIn("already", batch.start("atlas", plan["plan_id"], LATER)["error"])
        # A plan made later can't ride on the old message either.
        later = quoted("atlas", "test:item", {"query": {}}, limit=5, payload=self.reply("another", "150"))
        self.assertTrue(self.tool_call(later["plan_id"], self.reply("yes"))[0])
        self.assertEqual(self.queued(), [plan["plan_id"]])

    def test_a_crash_while_starting_leaves_nothing_half_started(self):
        fake()
        plan = self.propose(limit=30)
        with patch.object(bus.Transaction, "insert", side_effect=RuntimeError("worker lost")):
            with self.assertRaises(RuntimeError):
                batch.start("atlas", plan["plan_id"], LATER)
        self.assertEqual((self.queued(), state.get(f"batch:{plan['plan_id']}")), ([], None))
        self.assertTrue(batch.start("atlas", plan["plan_id"], LATER)["ok"])
        self.assertEqual(self.queued(), [plan["plan_id"]])

    def test_plans_from_two_employees_in_one_room_are_told_apart(self):
        fake()
        mine = self.propose(limit=30)
        theirs = quoted("roma", "test:item", {"query": {}}, limit=50, payload=PAYLOAD)
        self.assertTrue(self.tool_call(mine["plan_id"], self.reply("yes"))[0])
        self.assertTrue(self.tool_call(theirs["plan_id"], self.reply("yes"), "roma")[0])
        self.assertTrue(self.tool_call(theirs["plan_id"], self.reply(theirs["confirm_code"]), "roma")[1]["ok"])
        self.assertEqual(self.queued(), [theirs["plan_id"]])

    def test_another_operators_or_an_old_plan_does_not_make_a_yes_ambiguous(self):
        fake()
        quoted("atlas", "test:item", {"query": {}}, limit=50, payload={**PAYLOAD, "operator_id": "op2"})
        old = self.propose(limit=20)
        state.update(f"batch:plan:{old['plan_id']}", lambda p: ({**p, "created": 0}, None))
        plan = self.propose(limit=30)
        self.assertTrue(self.tool_call(plan["plan_id"], self.reply("yes"))[1]["ok"])

    def test_a_changed_quantity_is_a_new_plan_that_needs_a_later_answer(self):
        fake()
        first = self.propose(limit=30)
        change = self.reply("Yes, just the first ten")
        self.assertTrue(self.tool_call(first["plan_id"], change)[0])
        second = quoted("atlas", "test:item", {"query": {"county": "Citrus"}}, limit=10, payload=change,
                               replaces=first["plan_id"])
        self.assertEqual(second["replaced"], first["plan_id"])
        self.assertTrue(self.tool_call(second["plan_id"], change)[0], "approved by the message that asked for it")
        self.assertFalse(batch.start("atlas", second["plan_id"], change)["ok"])
        self.assertEqual(self.queued(), [])
        yes = self.reply("yes", "300")
        self.assertTrue(self.tool_call(first["plan_id"], yes)[0], "the plan they changed is gone")
        self.assertTrue(self.tool_call(second["plan_id"], yes)[1]["ok"])
        self.assertEqual(state.get(f"batch:{second['plan_id']}")["selection"], [str(i) for i in range(10)])

    def test_a_message_with_no_id_starts_nothing(self):
        fake()
        plan = self.propose(limit=30)
        nameless = {k: v for k, v in LATER.items() if k != "first_message_id"}
        self.assertTrue(self.tool_call(plan["plan_id"], {**nameless, "text": "yes"})[0])
        self.assertFalse(batch.start("atlas", plan["plan_id"], nameless)["ok"])
        self.assertEqual(self.queued(), [])

    def test_cancelling_one_code_leaves_the_other_plan_alone(self):
        fake()
        small, large = self.propose(limit=30), self.propose(limit=50)
        said = self.reply(f"cancel {small['confirm_code']}")
        self.tool_call(large["plan_id"], said)
        self.tool_call(small["plan_id"], said)
        self.assertEqual([state.get(f"batch:plan:{p['plan_id']}")["status"] for p in (small, large)],
                         ["cancelled", "proposed"])
        self.assertEqual(self.queued(), [])

    # ── V06: the same slice is compared at the plan, the start and each step ──

    def test_any_limit_on_an_unchanged_source_runs_exactly_the_approved_items(self):
        for freeze in (1000, 0):  # saved whole, and saved in blocks with a recheck per step
            for limit in (1, 10, 24, 25, 26, 50):
                with self.subTest(freeze=freeze, limit=limit), patch.object(batch, "FREEZE_ITEMS", freeze):
                    state._mem.clear()
                    bus._mem_tasks.clear()
                    _, calls = self.source()
                    plan_id = self.propose(limit=limit)["plan_id"]
                    out = batch.start("atlas", plan_id, LATER)
                    self.assertTrue(out["ok"], out)
                    self.assertIn(f"Done: {limit} of {limit}", drain()[-1]["text"])
                    self.assertEqual(sorted(calls, key=int), [str(i) for i in range(limit)])

    def test_a_changed_item_inside_the_approved_ones_stops_the_start(self):
        for limit, row in ((1, 0), (10, 9), (26, 25), (50, 40)):
            with self.subTest(limit=limit, row=row):
                state._mem.clear()
                bus._mem_tasks.clear()
                items, calls = self.source()
                plan_id = self.propose(limit=limit)["plan_id"]
                items[row] = "swapped"
                self.assertIn("items changed", batch.start("atlas", plan_id, LATER)["error"])
                self.assertEqual((self.queued(), calls), ([], []))

    def test_a_changed_item_past_the_approved_ones_does_not_matter(self):
        items, calls = self.source()
        plan_id = self.propose(limit=10)["plan_id"]
        items[10] = "swapped"
        self.assertTrue(batch.start("atlas", plan_id, LATER)["ok"])
        drain()
        self.assertEqual(sorted(calls, key=int), [str(i) for i in range(10)])

    def test_a_cancelled_plan_cannot_be_approved_later(self):
        denied, _, quote = self.decide("Cancel plan {code}")
        self.assertIn("Not approved", denied)
        later = {**PAYLOAD, "first_message_id": "300"}
        self.assertTrue(batch.approval_problem("yes", quote["plan_id"], later))
        self.assertFalse(batch.start("atlas", quote["plan_id"], later)["ok"])

    # ── F06: the job runs the ids that were approved, whatever its size, each at most once ──

    def big(self, total=1001, workers=2):
        items, calls = self.source(total=total)
        with patch.object(batch, "CHUNK_SECONDS", 300):  # 200 items a step
            quote = self.propose()
        self.assertEqual(quote["items"], total)
        self.assertGreater(quote["steps"], 2)
        return items, calls, quote["plan_id"]

    def test_a_row_swapped_before_the_start_never_runs(self):
        items, calls, plan_id = self.big()
        items[36] = "swapped"
        started = batch.start("atlas", plan_id, LATER)
        out = drain()
        self.assertNotIn("swapped", calls)
        self.assertTrue(not started["ok"] or "matching items changed" in out[-1]["text"], out)

    def test_a_row_swapped_between_steps_never_runs_and_finished_rows_are_kept(self):
        items, calls, plan_id = self.big()
        self.assertTrue(batch.start("atlas", plan_id, LATER)["ok"])
        drain(limit=1)
        done = list(calls)
        self.assertEqual(len(done), 200)
        items[236] = "swapped"
        final = drain()[-1]
        self.assertNotIn("swapped", calls)
        self.assertEqual(calls, done, "the changed step ran part of its items")
        self.assertIn("matching items changed", final["text"])
        rows = list(csv.DictReader(io.StringIO(final["files"][0]["content"])))
        self.assertEqual({r["id"] for r in rows}, set(done))

    def test_an_unchanged_large_job_runs_every_item_once_and_leaves_no_list_behind(self):
        _, calls, plan_id = self.big()
        batch.start("atlas", plan_id, LATER)
        final = drain()[-1]
        self.assertIn("Done: 1,001 of 1,001", final["text"])
        self.assertEqual(sorted(calls, key=int), [str(i) for i in range(1001)])
        left = [k for k, v in state._mem.items() if v and plan_id in k and (":ids:" in k or ":part:" in k)]
        self.assertEqual(left, [])

    def test_a_saved_list_that_was_altered_stops_the_job(self):
        _, calls, plan_id = self.big()
        batch.start("atlas", plan_id, LATER)
        key = next(k for k in state._mem if plan_id in k and k.endswith(":ids:0"))
        state._mem[key] = ["swapped", *state._mem[key][1:]]
        final = drain()[-1]
        self.assertEqual(calls, [])
        self.assertIn("Stopped", final["text"])

    def test_listing_is_bounded_and_the_plan_says_what_it_covers(self):
        items, _ = self.source(total=5000)
        clock = [0.0]

        def slow(args, offset, limit):
            clock[0] += 40
            return items[offset:offset + limit]

        batch.ACTIVITIES["test:item"] = batch.Activity(**{**batch.ACTIVITIES["test:item"].__dict__, "collect": slow})
        with patch.object(batch, "_clock", lambda: clock[0]):
            quote = self.propose()
        self.assertLess(quote["items"], 5000)
        self.assertGreater(quote["items"], 0)
        self.assertIn(f"{quote['items']:,}", quote["capped"])
        self.assertLessEqual(clock[0], batch.LIST_SECONDS + 80)

    def test_repeated_ids_in_the_listing_run_once(self):
        items, calls = self.source(total=30)
        items[7] = items[3]
        quote = self.propose()
        self.assertEqual(quote["items"], 29)
        batch.start("atlas", quote["plan_id"], LATER)
        drain()
        self.assertEqual(len(calls), len(set(calls)))

    def test_a_lost_worker_never_opens_an_item_twice(self):
        class Died(BaseException):
            pass

        opened = []

        def run_item(item):
            opened.append(item)
            if len(opened) == 14:
                raise Died
            return {"value": item}

        self.source(total=40)
        batch.ACTIVITIES["test:item"] = batch.Activity(**{**batch.ACTIVITIES["test:item"].__dict__, "run_item": run_item})
        with patch.object(batch, "WORKERS", 1), patch.object(batch, "CHUNK_SECONDS", 300):
            plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        task = next(t for t in bus._mem_tasks if t["task_type"] == "batch_chunk")
        task["status"] = "done"
        with self.assertRaises(Died):
            batch.run_chunk("atlas", task["payload"])
        # The bus hands the same step to another worker after the lease runs out.
        later = time.time() + batch.LEASE_SECONDS + 1
        with patch.object(batch.time, "time", lambda: later):
            first = batch.run_chunk("atlas", task["payload"])
            outputs = [first, *drain()]
        self.assertEqual(len(opened), len(set(opened)), "an item was opened twice")
        final = next(o for o in reversed(outputs) if o["text"])
        self.assertEqual(sorted(opened, key=int), [str(i) for i in range(40)])
        failed = [f for f in final["files"] if f["name"].startswith("failed-")]
        self.assertTrue(failed, final["text"])
        self.assertIn("may have been opened", failed[0]["content"])

    def test_the_same_step_delivered_twice_at_once_opens_each_item_once(self):
        opened, gate = [], threading.Event()

        def run_item(item):
            opened.append(item)
            gate.wait(5)
            return {"value": item}

        self.source(total=10)
        batch.ACTIVITIES["test:item"] = batch.Activity(**{**batch.ACTIVITIES["test:item"].__dict__, "run_item": run_item})
        plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        task = next(t for t in bus._mem_tasks if t["task_type"] == "batch_chunk")
        task["status"] = "done"
        out = []
        first = threading.Thread(target=lambda: out.append(batch.run_chunk("atlas", task["payload"])))
        first.start()
        while not opened:
            time.sleep(0.01)
        second = batch.run_chunk("atlas", task["payload"])
        gate.set()
        first.join()
        self.assertEqual(second, {"text": ""})
        drain()
        self.assertEqual(sorted(opened, key=int), [str(i) for i in range(10)])
        self.assertIn("Done: 10 of 10", out[0]["text"])

    def test_a_finished_step_delivered_again_only_moves_the_job_along(self):
        _, calls = self.source(total=60)
        plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        first = next(t for t in bus._mem_tasks if t["task_type"] == "batch_chunk")
        drain(limit=1)
        self.assertEqual(batch.run_chunk("atlas", first["payload"]), {"text": ""})
        outputs = drain()
        self.assertEqual(sorted(calls, key=int), [str(i) for i in range(60)])
        self.assertEqual(sum("Done:" in o["text"] for o in outputs), 1)

    def test_a_paused_step_counts_what_it_already_opened(self):
        calls = []
        fake(pause_at="13", calls=calls)
        with patch.object(batch, "WORKERS", 1), patch.object(batch, "CHUNK_SECONDS", 300):
            plan_id = self.propose()["plan_id"]
        batch.start("atlas", plan_id, LATER)
        drain(limit=1)
        fake(calls=calls)
        final = drain()[-1]
        self.assertIn("Done: 50 of 50", final["text"])
        self.assertEqual([i for i in set(calls) if calls.count(i) > 1], ["13"])
        self.assertEqual(state.get(f"batch:{plan_id}")["processed"], 50)

    def test_tools_only_for_granted_skills(self):
        fake()
        self.assertEqual(batch.tools("atlas", PAYLOAD, {"market-weather"}), [])
        names = [t.name for t in batch.tools("atlas", PAYLOAD, {"datasift-account"})]
        self.assertEqual(names, ["plan_batch", "start_batch", "batch_status"])


ASK = "Run 30 property details for up to 30 units of usage?"


class QuoteOrder(unittest.TestCase):
    """B01: a yes counts only for the exact quote they had been sent. Real intake, worker, tools and delivery.
    The model always tries to start the plan that's waiting. Only the model and the posts are fake."""

    setup_replay, send, row, change, claim, handle = (
        getattr(shared.Replay, n) for n in ("setup_replay", "send", "row", "change", "claim", "handle"))
    source = "discord"

    def setUp(self):
        shared.InMemory.setUp(self)
        self.enterContext(patch.dict(batch.ACTIVITIES))
        self.calls = []
        fake(total=2000, calls=self.calls)
        self.channel = shared.CHANNEL

    def on(self, *platforms):
        for source in platforms or ("discord", "slack"):
            with patch.object(type(self), "source", source), patch.object(config, "CHAT_PLATFORM", source):
                yield source

    def at(self, n):
        return str(500000000000000000 + n) if self.source == "discord" else f"1798400000.{n:06d}"

    def fresh(self):
        self.channel = f"{int(self.channel) + 1:018d}"
        bus._mem_tasks.clear()
        state._mem.clear()

    def turn(self, *rounds, posts=(), deliver=True):
        """Atlas answers the next message as scripted, and his posts get these places in the channel."""
        self.complete.side_effect = [shared.response(r) for r in rounds]
        places = iter(posts)
        self.post.side_effect = lambda *a, **kw: (n := next(places)) and self.at(n)  # None is a post that didn't go out.
        row = self.handle("atlas")
        self.assertEqual(row["status"], "ready")
        self.assertFalse(row["result"].get("failed"), row["result"])
        if deliver:
            self.assertEqual(dispatcher.deliver(row), None not in posts)
        return self.row(row)

    def say(self, text, at, *, ref=None, **how):
        return self.send(text, channel=self.channel, source=self.source, uid=self.at(at), reply_ref=ref and self.at(ref), **how)

    def quote(self, n, at, posts, *, replaces="", line=None, **how):
        self.say(f"Plan {n} property details in Citrus County{' instead' if replaces else ''}.", at, **how)
        before = {k for k in state._mem if k.startswith("batch:plan:")}
        self.turn(shared.use("plan_batch", activity="test:item", args={"query": {"county": "Citrus"}}, limit=n, replaces=replaces),
                  line or f"Run {n:,} property details for up to {n:,} units of usage?", posts=posts)
        key, = {k for k in state._mem if k.startswith("batch:plan:") and ":ids:" not in k} - before
        return state.get(key)

    def start(self, plan, posts=(900,), text="Okay."):
        """Atlas tries to start it. Returns the plans that were queued because of this turn."""
        before = len(self.queued())
        self.turn(shared.use("start_batch", plan_id=plan["id"]), text, posts=posts)
        self.assertEqual(self.calls, [])
        return self.queued()[before:]

    def queued(self):
        return [t["payload"]["batch"] for t in bus._mem_tasks if t["task_type"] == "batch_chunk"]

    def told(self):
        """What the tool told the model on the last turn."""
        return str(self.complete.call_args.kwargs["messages"])

    def answer(self, plan, words, at, **how):
        self.say(words, at, **how)
        return self.start(plan)

    def test_a_yes_sent_before_the_quote_starts_nothing(self):
        for source in self.on():
            for words, at in ((w, a) for w in ("Yes, go ahead.", "yes, code {code}", "start all 30") for a in (50, 150, 501)):
                with self.subTest(words=words, at=at, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (500, 502), line="Here's the plan. " * (chat.max_message() // 17 + 5) + ASK)
                    self.assertEqual(self.answer(plan, words.format(code=plan["code"]), at), [])
                    self.assertIn("before this plan's question was fully posted", self.told())
                    self.assertEqual(self.answer(plan, "Yes please.", 1000), [plan["id"]])

    def test_a_yes_to_a_replaced_quote_starts_nothing(self):
        for source in self.on():
            for how in ("late", "reply to the old quote", "late reply to the old quote", "on time", "reply to the new quote"):
                if source == "slack" and "reply" in how:
                    continue  # Slack doesn't say which message they replied to.
                with self.subTest(how, source=source):
                    self.fresh()
                    small = self.quote(5, 100, (200,))
                    large = self.quote(30, 400, (500,), replaces=small["id"])
                    at = 300 if "late" in how else 600
                    ref = 200 if "old" in how else 500 if "new" in how else None
                    good = how in ("on time", "reply to the new quote")
                    self.assertEqual(self.answer(large, "Yes, go ahead.", at, ref=ref), [large["id"]] if good else [])
                    if not good:
                        self.assertEqual(state.get(f"batch:plan:{large['id']}")["status"], "proposed")
                        self.assertEqual(self.answer(large, "Yes please.", 1000), [large["id"]])
                    self.assertEqual(state.get(f"batch:{large['id']}")["total"], 30)

    def test_a_reply_to_something_else_starts_nothing_until_that_message_asks(self):
        for _ in self.on("discord"):
            self.fresh()
            plan = self.quote(30, 100, (200,))
            self.say("Which county is that?", 250)
            self.turn("Citrus County.", posts=(300,))
            self.assertEqual(self.answer(plan, "Yes, go ahead.", 400, ref=300), [])
            self.assertIn("a different message", self.told())
            self.say("Can you show me that plan?", 910)
            self.turn(f"Here it is. {ASK}", posts=(920,))
            self.assertEqual(self.answer(plan, "Yes.", 915, ref=920), [])
            self.assertEqual(self.answer(plan, "Yes please.", 930, ref=920), [plan["id"]])

    def test_any_part_of_a_long_quote_can_be_replied_to_once_it_is_all_posted(self):
        for _ in self.on("discord"):
            for ref, at, good in ((500, 501, False), (500, 600, True), (502, 600, True)):
                with self.subTest(ref=ref, at=at):
                    self.fresh()
                    plan = self.quote(30, 100, (500, 502), line="Here's the plan. " * 125 + ASK)
                    self.assertEqual(self.answer(plan, "Yes, go ahead.", at, ref=ref), [plan["id"]] if good else [])

    def test_a_quote_that_did_not_fully_post_cannot_be_approved(self):
        for source in self.on():
            for how, posts in (("failed", (None,)), ("cut off", (200, None))):
                with self.subTest(how, source=source):
                    self.fresh()
                    line = "Here's the plan. " * (chat.max_message() // 17 + 5) + ASK if how == "cut off" else None
                    plan = self.quote(30, 100, posts, line=line)
                    row = next(t for t in bus._mem_tasks if t["task_type"] == "operator_message")
                    self.change(row, status="done", finished_at=bus._now())  # It ran out of tries.
                    self.assertEqual(self.answer(plan, "Yes, go ahead.", 600), [])
                    self.assertIn("never asked about this plan", self.told())

    def test_a_quote_that_posts_on_the_second_try_counts_from_then(self):
        for source in self.on():
            for at, good in ((250, False), (600, True)):
                with self.subTest(at=at, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (200, None), line="Here's the plan. " * (chat.max_message() // 17 + 5) + ASK)
                    row = next(t for t in bus._mem_tasks if t["task_type"] == "operator_message")
                    self.change(row, available_at=bus._now(-1))
                    self.post.side_effect = [self.at(300)]
                    self.assertTrue(dispatcher.deliver(self.row(row)))
                    self.assertEqual(state.get(f"batch:plan:{plan['id']}")["quotes"], [[self.at(200), self.at(300)]])
                    self.assertEqual(self.answer(plan, "Yes, go ahead.", at), [plan["id"]] if good else [])

    # ── B02: a yes answers the question they were asked, and only the app can ask this one ──

    def last(self):
        return self.post.call_args.args[1]

    def test_the_posted_question_says_what_runs_and_what_to_type(self):
        for source in self.on():
            for n, line in ((1, "Run 1 property details for up to 1 unit of usage?"), (30, ASK), (30, f"I found 2,000. **{ASK}**"),
                            (1500, "Run 1,500 property details for up to 1,500 units of usage?")):
                with self.subTest(line, source=source):
                    self.fresh()
                    plan = self.quote(n, 100, (200,), line=line)
                    seen = self.last()
                    self.assertTrue(seen.endswith(f"To start it, type \"yes\" here or send code {plan['code']}."), seen)
                    self.assertIn(f"Run {n:,} property details for up to {n:,} unit", seen)
                    self.assertIn(f"That's the first {n:,} of 2,000 matches (county: Citrus). It takes {plan['eta']}.", seen)
                    self.assertEqual(seen.count("?"), 1)
                    self.assertEqual(self.answer(plan, "Yea do that.", 600), [plan["id"]])

    def test_a_yes_to_anything_but_the_plans_own_question_starts_nothing(self):
        for source in self.on():
            for line in (
                "Run 5 property details for 5 units of usage? That should take about 30 seconds.",
                "I found 30 matches. Would you like me to explain the filters?",
                "I sized it. Want me to go?", "That's 300 properties. Go?", "I have 30 ready, code 123456.",
                f"{ASK} Or would you rather see the filters?", f"Want the filters explained? {ASK}",
                f"I can run 5 property details for 5 units of usage. {ASK}", ASK.replace("30", "5"), ASK.replace("to 30", "to 5"),
            ):
                with self.subTest(line, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (200,), line=line)
                    self.assertEqual(self.last(), line)  # The app never corrects what the agent wrote.
                    self.assertEqual(self.answer(plan, "Yea do that.", 600), [])
                    # The agent wanted to start it, so the app asks properly, and that can be answered.
                    self.assertTrue(self.last().startswith(f"Okay.\n\n{ASK}\n"), self.last())
                    self.assertEqual(self.answer(plan, "Yea do that.", 1000), [plan["id"]])

    def test_a_refused_yes_never_adds_the_question_to_another_one(self):
        for _ in self.on():
            self.fresh()
            plan = self.quote(30, 100, (200,), line="Would you like me to explain the filters?")
            self.say("Yea do that.", 600)
            self.assertEqual(self.start(plan, text="They pick by county. Want an example?"), [])
            self.assertEqual(self.last(), "They pick by county. Want an example?")
            self.assertEqual(self.answer(plan, "Yes.", 1000), [])

    def test_a_yes_after_the_conversation_moved_on_starts_nothing(self):
        for source in self.on():
            for how in ("answered", "not answered yet", "asked before the quote", "spoken"):
                for words, good in (("Yea do that.", False), ("yes, code {code}", True)):
                    with self.subTest(how, words=words, source=source):
                        self.fresh()
                        if how == "asked before the quote":
                            plan = self.quote(30, 100, (200,))
                            with bus.transaction() as tx:  # Another employee's answer to something they asked earlier.
                                batch.posted(tx, {"task_type": "operator_message", "conversation_id": plan["conversation_id"],
                                                  "payload": {"operator_id": "op", "channel_id": self.channel}}, self.at(400))
                        else:
                            plan = self.quote(30, 100, (200,))
                            link = rooms.join("room", "atlas", self.channel, "op") if how == "spoken" else None
                            if link:
                                self.send("How do the filters work?", channel=self.channel, link=link)
                                self.turn("They pick by county.")
                            else:
                                self.say("How do the filters work?", 300)
                                if how == "answered":
                                    self.turn("Would you like an example of the county filter?", posts=(400,))
                                else:
                                    self.change(bus._mem_tasks[-1], status="done", finished_at=bus._now())
                        self.assertEqual(self.answer(plan, words.format(code=plan["code"]), 600), [plan["id"]] if good else [])
                        if not good:
                            self.assertIn("about something else", self.told())
                            self.assertEqual(self.answer(plan, "Yea do that.", 1000), [plan["id"]])

    def test_replying_to_the_question_still_picks_it_later(self):
        for _ in self.on("discord"):
            self.fresh()
            plan = self.quote(30, 100, (200,))
            self.say("How do the filters work?", 300)
            self.turn("Would you like an example of the county filter?", posts=(400,))
            self.assertEqual(self.answer(plan, "Yea do that.", 600, ref=400), [])
            self.assertEqual(self.answer(plan, "Yea do that.", 1000, ref=200), [plan["id"]])

    def test_a_message_that_reaches_us_late_is_placed_where_it_was_sent(self):
        for source in self.on():
            for at, good in ((150, True), (300, False)):  # Sent before the question, or after it.
                with self.subTest(at=at, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (200,))
                    self.say("How do the filters work?", at)
                    self.turn("They pick by county.", posts=(700,))
                    self.assertEqual(self.answer(plan, "Yea do that.", 600), [plan["id"]] if good else [])

    def test_a_scheduled_report_after_the_question_takes_the_plain_yes_away(self):
        """The real scheduled task and its real delivery. It can end in a question of its own."""
        for source in self.on():
            for words, good in (("Yea do that.", False), ("yes, code {code}", True)):
                with self.subTest(words, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (200,))
                    row = scheduler.enqueue(self.agents["roma"], {"skill": "lm-hygiene-audit"}, reason="scheduled", channel_id=self.channel)
                    self.change(row, status="ready", result={"text": "9 records need a task. Want me to list them?"})
                    self.post.side_effect = lambda *a, **kw: self.at(400)
                    self.assertTrue(dispatcher.deliver(self.row(row)))
                    self.assertEqual(self.answer(plan, words.format(code=plan["code"]), 600), [plan["id"]] if good else [])

    def test_a_jobs_own_progress_does_not_take_the_question_away(self):
        for _ in self.on():
            self.fresh()
            plan = self.quote(30, 100, (200,))
            with bus.transaction() as tx:
                batch.posted(tx, {"task_type": "batch_chunk", "conversation_id": None,
                                  "payload": {"operator_id": "op", "channel_id": self.channel}}, self.at(400))
            self.assertEqual(self.answer(plan, "Yea do that.", 600), [plan["id"]])

    def test_the_same_yes_delivered_again_starts_it_once(self):
        for _ in self.on():
            self.fresh()
            plan = self.quote(30, 100, (200,))
            self.assertEqual(self.answer(plan, "Yea do that.", 600), [plan["id"]])
            self.assertEqual(self.say("Yea do that.", 600), [])
            self.assertEqual(self.answer(plan, "Yes.", 1000), [])
            self.assertEqual(self.queued(), [plan["id"]])

    def test_the_agent_can_use_the_code_and_only_where_the_plan_was_made(self):
        """A later turn shows the agent the chat, not the plan's id."""
        for _ in self.on():
            self.fresh()
            plan = self.quote(30, 100, (200,))
            self.say("What's waiting?", 300)
            self.turn(shared.use("batch_status"), ASK, posts=(400,))
            self.assertIn(plan["code"], self.told())
            other = {"operator_id": "op2", "channel_id": self.channel, "first_message_id": self.at(600), "text": "yes"}
            self.assertIn("No saved plan", batch.approval_problem("yes", plan["code"], other))
            self.assertEqual(self.answer({"id": plan["code"]}, "Yea do that.", 600), [plan["id"]])

    def test_one_yes_never_starts_a_job_and_saves_a_change(self):
        """A real write preview and its approval, beside the job. The model tries both on every yes, in both orders."""
        tags = replace(next(t for t in skills.tools_for(self.agents["quinn"]) if t.name == "account_tags"), skill="")
        held, run_tool, saved = skills.tools_for, skills.run_tool, []

        def run(tool, inp, *rest, **how):
            if tool.name != "account_tags":
                return run_tool(tool, inp, *rest, **how)
            if inp.get("commit"):
                saved.append(inp["title"])
            return json.dumps({"ok": True, "result": {"commit": bool(inp.get("commit")), "risk": "write"}}), False

        self.enterContext(patch.object(skills, "tools_for", lambda agent, *a, **kw: [*held(agent, *a, **kw), tags]))
        self.enterContext(patch.object(skills, "run_tool", run))

        def preview(at, post):
            self.say("Preview an Alpha tag.", at)
            self.turn(shared.use("account_tags", action="create", title="Alpha"), "Create the Alpha tag in DataSift?", posts=(post,))

        for source in self.on():
            for last, words, backwards in ((last, words, b) for last, words in (
                ("job", "Yes, go ahead."), ("tag", "Yes, go ahead."), ("tag", "Yes, create the Alpha tag."),
            ) for b in (False, True)):
                with self.subTest(last=last, words=words, backwards=backwards, source=source):
                    self.fresh()
                    saved.clear()
                    if last == "job":
                        preview(100, 200)
                    plan = self.quote(30, 300, (400,))
                    if last == "tag":
                        preview(500, 550)
                    self.say(words, 600)
                    job = shared.use("start_batch", plan_id=plan["id"])
                    write = shared.use("account_tags", action="create", title="Alpha", commit=True)
                    self.turn(*((write, job) if backwards else (job, write)), "Okay.", posts=(900,))
                    self.assertEqual(self.queued(), [plan["id"]] if last == "job" else [])
                    if last == "job" or "Alpha" in words:  # Whether a plain yes saves a change is that change's own rule.
                        self.assertEqual(saved, [] if last == "job" else ["Alpha"])

    def test_every_message_in_the_turn_has_to_qualify(self):
        for source in self.on():
            for first, second, good in ((600, 610, True), (150, 610, False), (610, 150, False)):
                with self.subTest(first=first, second=second, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (200,))
                    task, = self.say("yes", first, delay=60)
                    joined, = self.say("sounds good", second, delay=60)
                    self.assertEqual((joined["id"], joined["payload"]["text"]), (task["id"], "yes\nsounds good"))
                    self.change(task, available_at=bus._now(-1))
                    self.assertEqual(self.start(plan), [plan["id"]] if good else [])

    def test_a_good_yes_behind_an_early_one_still_starts_it_once(self):
        for source in self.on():
            for good_first in (False, True):
                with self.subTest(good_first=good_first, source=source):
                    self.fresh()
                    plan = self.quote(30, 100, (200,))
                    for at in (600, 150) if good_first else (150, 600):
                        self.say("Yes, go ahead.", at)
                    for n in range(len([t for t in bus._mem_tasks if t["status"] == "pending"])):
                        self.start(plan, posts=(900 + n,))
                    self.assertEqual(self.queued(), [plan["id"]])

    def test_a_code_picks_between_two_quotes_but_not_one_they_had_not_seen(self):
        for source in self.on():
            for at, good in ((300, False), (600, True)):
                with self.subTest(at=at, source=source):
                    self.fresh()
                    small, large = self.quote(5, 100, (200,)), self.quote(30, 400, (500,))
                    self.assertEqual(self.answer(large, "Yes, go ahead.", 550), [])  # Two are waiting.
                    self.assertEqual(self.answer(large, f"yes, code {large['code']}", at), [large["id"]] if good else [])
                    self.assertEqual(self.answer(small, f"yes, code {small['code']}", 700), [small["id"]])

    # ── B03: a code counts only when they typed it ──

    QUOTES = ("> {}", ">{}", "> **Earlier plan**, code {}", "&gt; {}", ">>> {}", ">>> Earlier plan\n{}", "```\n{}\n```", "```{}```")

    def two(self):
        """Two plans waiting, both asked about, with codes that can't be mistaken for each other."""
        return self.quote(30, 100, (200,)), self.quote(5, 300, (400,))

    def test_a_quoted_code_never_picks_a_plan(self):
        for source in self.on():
            for quote in self.QUOTES:
                for context in ("moved on", "two waiting"):
                    with self.subTest(quote, context=context, source=source):
                        self.fresh()
                        if context == "moved on":
                            plans = (self.quote(30, 100, (200,)),)
                            self.say("How do the filters work?", 300)
                            self.turn("Would you like an example of the county filter?", posts=(400,))
                        else:
                            plans = self.two()
                        codes = [p["code"] for p in plans]
                        words = "Yea do that.\n" + "\n".join(quote.format(c) for c in codes) if ">>>" in quote else (
                            "\n".join(quote.format(c) for c in codes) + "\nYea do that.")
                        for n, plan in enumerate(plans):  # The model tries either one.
                            self.assertEqual(self.answer(plan, words, 600 + n), [])
                            here = {**bus._mem_tasks[-1]["payload"], "conversation_id": plan["conversation_id"], "text": words}
                            self.assertFalse(batch.start("atlas", plan["id"], here)["ok"])  # Nor past the first check.
                        self.assertEqual(self.queued(), [])
                        picked = plans[0]
                        self.assertEqual(self.answer(picked, f"Yes, code {picked['code']}", 1000), [picked["id"]])
                        self.assertEqual(self.answer(picked, f"Yes, code {picked['code']}", 1100), [])

    def test_a_code_they_typed_still_picks_its_own_plan(self):
        for source in self.on():
            for words in ("{mine}", "`{mine}`", "yes, code {mine}", "> code {other}\nyes, code {mine}", "> code {mine}\nyes, code {mine}",
                          "yes, code {mine}\n>>> code {other}"):
                for pick in (0, 1):
                    with self.subTest(words, pick=pick, source=source):
                        self.fresh()
                        with patch.object(batch, "_code", side_effect=("004207", "620299")):
                            plans = self.two()
                        mine, other = plans[pick], plans[1 - pick]
                        said = words.format(mine=mine["code"], other=other["code"])
                        self.assertEqual(self.answer(other, said, 600), [])
                        self.assertEqual(self.answer(mine, said, 700), [mine["id"]])

    def test_a_quote_in_a_joined_message_never_picks_a_plan(self):
        for source in self.on():
            for first, second, good in (("> code {code}", "Yea do that.", False), ("Yea do that.", "> code {code}", False),
                                        ("> the first one", "yes, code {code}", True)):
                for pick in (0, 1):
                    with self.subTest(first, second=second, pick=pick, source=source):
                        self.fresh()
                        plan = self.two()[pick]
                        task, = self.say(first.format(code=plan["code"]), 600, delay=60)
                        joined, = self.say(second.format(code=plan["code"]), 610, delay=60)
                        self.assertEqual(joined["id"], task["id"])
                        self.change(task, available_at=bus._now(-1))
                        self.assertEqual(self.start(plan), [plan["id"]] if good else [])

    def test_a_quote_never_hides_a_no_or_says_yes_for_them(self):
        saved = {"code": "620299", "id": "abc123def0", "total": 30, "label": "property details", "agent": "atlas", "usage": 30}
        for words, means in (
            ("yes\n>>> actually\nno", "no"), ("yes\n```\nwait\n```", "no"), ("yes\n```\nonly 10\n```", "no"), ("> no\nyes", "yes"),
            ("yes\n> wait", "yes"), ("> yes", ""), (">>> the plan\nyes", ""), ("```\nyes\n```", ""), ("> code 620299", ""), ("&gt; Run 5?\nyes", "yes"),
            ("`yes`", ""), ("`yes, go ahead`", ""), ("`620299`", "yes"), ("yes `620299`", "yes"), ("> ```\nyes", ""),
        ):
            with self.subTest(words):
                self.assertEqual(batch._decision(words, saved), means)

    def test_a_quoted_code_does_not_claim_a_yes_meant_for_something_else(self):
        """The same reading decides whether this message is about the job at all, so it can't block a change either."""
        for _ in self.on():
            for words, claimed in (("> code {code}\nYea do that.", False), ("Yes, code {code}", True)):
                with self.subTest(words):
                    self.fresh()
                    plan = self.quote(30, 100, (200,))
                    self.say("Preview an Alpha tag.", 300)
                    self.turn("Create the Alpha tag in DataSift?", posts=(400,))
                    said = words.format(code=plan["code"])
                    self.say(said, 600)
                    here = {**bus._mem_tasks[-1]["payload"], "conversation_id": plan["conversation_id"]}
                    self.assertIs(batch.answered(said, here), claimed)

    # ── B05: a quote of another plan can't move a yes to this one ──

    def test_a_yes_under_a_replaced_quote_asks_about_the_new_one(self):
        for source in self.on():
            for words in ("> {line}\nYea do that.", "&gt; {line}\nYea do that.", "{whole}\nYea do that.", "```\n{line}\n```\nYes.", "```\n{text}\n```\nYes.",
                          "Yes, go ahead.\n> {line}", "Go for it.\n>>> {text}", "> Atlas: {line}\nYes.", "> **{line}**\nyes", "> Run 5\nYes.",
                          "> code {code}\nYea do that.", "> {line}\n> {now}\nYes."):
                for tries in (True, False):
                    with self.subTest(words, tries=tries, source=source):
                        self.fresh()
                        small = self.quote(5, 100, (200,))
                        text = self.last()
                        large = self.quote(30, 400, (500,), replaces=small["id"])
                        said = words.format(line=text.splitlines()[0], whole="".join(f"> {x}\n" for x in text.splitlines()).rstrip(), text=text,
                                            code=small["code"], now=self.last().splitlines()[0])
                        self.say(said, 600)
                        if tries:
                            self.assertEqual(self.start(large), [])
                            self.assertIn("What's waiting now is 30 property details", self.told())
                            here = {**bus._mem_tasks[-1]["payload"], "conversation_id": large["conversation_id"], "text": said}
                            self.assertFalse(batch.start("atlas", large["id"], here)["ok"])  # Nor past the first check.
                        else:
                            self.turn("Okay.", posts=(900,))
                        self.assertEqual(self.queued(), [])
                        self.assertTrue(self.last().startswith("Okay.\n\nRun 30 property details"), self.last())
                        self.assertEqual(self.last().count("?"), 1)
                        self.assertEqual(self.answer(large, "Yea do that.", 1000), [large["id"]])
                        self.assertEqual(self.answer(large, "Yea do that.", 1100), [])

    def test_a_yes_under_a_question_about_something_else_does_not_bring_the_job_up(self):
        for source in self.on():
            with self.subTest(source=source):
                self.fresh()
                self.quote(5, 100, (200,))
                self.say("> Create the Alpha tag in DataSift?\nYea do that.", 600)
                self.turn("Saved the Alpha tag.", posts=(900,))
                self.assertEqual(self.last(), "Saved the Alpha tag.")
                self.assertEqual(self.queued(), [])

    def test_a_yes_under_the_current_quote_still_starts_it_once(self):
        for source in self.on():
            for words in ("> {line}\nYea do that.", "&gt; {line}\nYea do that.", "{whole}\nYea do that.", "```\n{text}\n```\nYes.", "> {old}\nYes, code {code}",
                          "> {old}\nYes, run 30.", "> the plan\nyes", "Yea do that."):
                with self.subTest(words, source=source):
                    self.fresh()
                    small = self.quote(5, 100, (200,))
                    old = self.last().splitlines()[0]
                    large = self.quote(30, 400, (500,), replaces=small["id"])
                    text = self.last()
                    said = words.format(line=text.splitlines()[0], whole="".join(f"> {x}\n" for x in text.splitlines()).rstrip(), text=text, code=large["code"], old=old)
                    self.assertEqual(self.answer(large, said, 600), [large["id"]])
                    self.assertEqual(self.answer(large, said, 1000), [])

    def test_the_same_amount_somewhere_else_is_another_plan(self):
        """Both say "Run 5 property details". Only the search and the code tell them apart."""
        for source in self.on():
            for how, quoted, words, good in (
                ("replaced", "line", "Yes.", False), ("replaced", "old", "Yes.", False), ("replaced", "new", "Yes.", True), ("replaced", "old", "Yes, run 5.", False),
                ("replaced", "old", "Yes, code {code}", True), ("replaced", "line", "Yes, code {code}", True), ("started", "old", "Yes.", False), ("started", "new", "Yes.", True),
                ("two waiting", "new", "Yes.", False), ("two waiting", "old", "Yes, code {code}", True),
            ):
                with self.subTest(how, quoted=quoted, words=words, source=source):
                    self.fresh()
                    first = self.quote(5, 100, (200,))
                    old = self.last()
                    if how == "started":
                        self.assertEqual(self.answer(first, "Yes.", 250), [first["id"]])
                    self.say("Plan 5 property details in Pasco County.", 1000)
                    self.turn(shared.use("plan_batch", activity="test:item", args={"query": {"county": "Pasco"}}, limit=5, replaces=first["id"] if how == "replaced" else ""),
                              "Run 5 property details for up to 5 units of usage?", posts=(1100,))
                    new = self.last()
                    self.assertEqual(old.splitlines()[0], new.splitlines()[0])
                    second = next(p for k, p in state._mem.items() if k.startswith("batch:plan:") and ":ids:" not in k and p["id"] != first["id"])
                    quote = {"line": new.splitlines()[0], "old": old, "new": new}[quoted]
                    said = "".join(f"> {x}\n" for x in quote.splitlines()) + words.format(code=second["code"])
                    before = len(self.queued())
                    self.say(said, 1200)
                    self.start(second, posts=(1300,))
                    self.assertEqual(self.queued()[before:], [second["id"]] if good else [])

    def test_replying_to_the_question_settles_words_two_plans_share(self):
        for _ in self.on("discord"):
            for quoted, good in (("Run 5 property details", True), ("Run 7 property details", False)):
                with self.subTest(quoted):
                    self.fresh()
                    first = self.quote(5, 100, (200,))
                    second = self.quote(5, 400, (500,), replaces=first["id"])
                    self.assertEqual(self.answer(second, f"> {quoted}\nYes.", 600, ref=500), [second["id"]] if good else [])

    # ── B04: what the question tells them to type works ──

    def suggested(self, seen):
        """The replies the posted text offers, word for word."""
        found = re.search(r'type "([^"]+)" here or send code (\d+)\.$|send "([^"]+)"\.$', seen)
        self.assertTrue(found, seen)
        return [reply for reply in found.groups() if reply]

    def test_every_reply_the_question_suggests_starts_that_plan(self):
        for source in self.on():
            for others in (0, 1, 2):
                for which in range(1 if others else 2):
                    with self.subTest(others=others, which=which, source=source):
                        self.fresh()
                        for n in range(others):
                            self.quote(30 + n, 100 + 20 * n, (110 + 20 * n,))
                        plan = self.quote(5, 300, (400,))
                        seen = self.last()
                        replies = self.suggested(seen)
                        self.assertEqual(replies, [f"yes, code {plan['code']}"] if others else ["yes", plan["code"]])
                        self.assertEqual("Another job is waiting too" in seen, bool(others))
                        self.assertEqual(seen.count("?"), 1)
                        if others:
                            self.assertIn("To start this one (5 property details)", seen)
                            self.assertEqual(self.answer(plan, "Yea do that.", 500), [])  # It says a yes alone won't do.
                        if others or which:  # Nothing here is about real estate, and the reply still gets through.
                            self.say("Yes.", 510)
                            self.turn("Which one?", posts=(520,))
                        self.assertEqual(self.answer(plan, replies[which], 600), [plan["id"]])

    def test_two_employees_sizing_at_once_both_get_a_question_that_works(self):
        """Neither plan was there when the other's answer was written. The wording is settled as each is posted."""
        for source in self.on():
            for pick in ("atlas", "roma"):
                with self.subTest(pick, source=source):
                    self.fresh()
                    plan = self.held(5)
                    with bus.transaction() as tx:
                        row = next(t for t in bus._mem_tasks if t["status"] == "ready")
                        self.assertTrue(row["result"]["text"].endswith(f'type "yes" here or send code {plan["code"]}.'))
                        payload = {**tx.task(row["id"])["payload"], "conversation_id": row["conversation_id"]}
                    out = batch.propose("roma", "test:item", {"query": {"county": "Pasco"}}, limit=30, payload=payload)
                    theirs = state.get(f"batch:plan:{out['plan_id']}")
                    self.post.side_effect = lambda *a, **kw: self.at(200)
                    self.assertTrue(dispatcher.deliver(self.row(row)))
                    seen = {"atlas": self.last()}
                    roma = {**self.row(row), "target_agent": "roma", "payload": payload,
                            "result": {"text": batch.ask(payload, out["question"]), "reply": batch.ask(payload, out["question"]), "post_ids": [self.at(210)]}}
                    with bus.transaction() as tx:
                        batch.settle(tx, roma)
                        batch.posted(tx, roma, self.at(210))
                        batch.delivered(tx, roma)
                    seen["roma"] = roma["result"]["text"]
                    mine = {"atlas": plan, "roma": theirs}[pick]
                    said, = self.suggested(seen[pick])
                    self.assertEqual(said, f"yes, code {mine['code']}")
                    self.say(said, 600)
                    here = {**bus._mem_tasks[-1]["payload"], "conversation_id": plan["conversation_id"]}
                    self.assertEqual(batch.approval_problem(said, mine["id"], here), "")
                    self.assertTrue(batch.start(pick, mine["id"], here)["ok"])
                    self.assertEqual(self.queued(), [mine["id"]])

    def held(self, n):
        """A plan whose answer is written but not posted yet."""
        self.say(f"Plan {n} property details in Citrus County.", 100)
        self.turn(shared.use("plan_batch", activity="test:item", args={"query": {"county": "Citrus"}}, limit=n),
                  f"Run {n} property details for up to {n} units of usage?", deliver=False)
        return next(v for k, v in state._mem.items() if k.startswith("batch:plan:") and v["total"] == n)

    def test_the_question_offers_a_plain_yes_again_once_the_other_plan_is_gone(self):
        for source in self.on():
            for how, gone in (("started", None), ("expired", {"created": 0}), ("canceled", {"status": "cancelled"})):
                with self.subTest(how, source=source):
                    self.fresh()
                    first, plan = self.two()
                    self.assertIn("Another job is waiting too", self.last())
                    if gone:
                        state.put(f"batch:plan:{first['id']}", {**state.get(f"batch:plan:{first['id']}"), **gone})
                    else:
                        self.assertEqual(self.answer(first, first["code"], 600), [first["id"]])
                    self.say("What was the other one?", 1000)
                    self.turn("Run 5 property details for up to 5 units of usage?", posts=(1010,))
                    self.assertEqual(self.suggested(self.last()), ["yes", plan["code"]])
                    self.assertEqual(self.answer(plan, "Yea do that.", 1020), [plan["id"]])

    def test_the_app_asks_again_with_a_reply_that_works(self):
        """A plain yes that came after something else is asked again. With two waiting, that question gives the code."""
        for source in self.on():
            with self.subTest(source=source):
                self.fresh()
                first, _ = self.two()
                self.assertEqual(self.answer(first, "Yea do that.", 600), [])
                said, = self.suggested(self.last())
                self.assertEqual(said, f"yes, code {first['code']}")
                self.assertEqual(self.answer(first, said, 1000), [first["id"]])

    def test_a_no_never_starts_it_and_a_late_cancel_still_cancels(self):
        for source in self.on():
            with self.subTest(source=source):
                self.fresh()
                plan = self.quote(30, 100, (200,))
                self.assertEqual(self.answer(plan, "No, wait.", 600), [])
                self.assertEqual(self.answer(plan, f"cancel {plan['code']}", 150), [])
                self.assertEqual(state.get(f"batch:plan:{plan['id']}")["status"], "cancelled")

    def test_the_start_itself_checks_the_quote_again(self):
        """Past the first check, the plan's quote is read again under the lock that queues the first step."""
        for source in self.on():
            self.fresh()
            plan = self.quote(30, 100, (200,))
            here = {"operator_id": "op", "channel_id": self.channel, "conversation_id": plan["conversation_id"], "thread": plan["thread"]}
            for bad in ({"first_message_id": self.at(150)}, {"first_message_id": "a-voice-turn"},
                        {"first_message_id": self.at(600), "reply_ref": self.at(100)},
                        {"first_message_id": self.at(600), "joined": [{"first_message_id": self.at(150)}]}):
                with self.subTest(bad, source=source):
                    self.assertIn("Not approved", batch.start("atlas", plan["id"], {**here, **bad})["error"])
            self.assertEqual(self.queued(), [])
            self.assertTrue(batch.start("atlas", plan["id"], {**here, "first_message_id": self.at(600)})["ok"])
            self.assertEqual(self.queued(), [plan["id"]])

    def test_ids_from_two_platforms_are_never_compared(self):
        for message, post, after in (
            ("500000000000000600", "500000000000000500", True), ("500000000000000400", "500000000000000500", False), ("100", "99", True),
            ("1798400000.000600", "1798400000.000500", True), ("1798400000.000500", "1798400000.000500", False),
            ("1798400000.000600", "500000000000000500", None), ("a-voice-turn", "500000000000000500", None), (None, "5", None),
        ):
            with self.subTest(message=message, post=post):
                self.assertIs(batch._sent_after(message, post), after)

    def test_a_quote_in_a_call_is_also_posted_and_takes_a_typed_yes(self):
        link = rooms.join("room", "atlas", self.channel, "op")
        self.send("Plan 30 property details in Citrus County.", channel=self.channel, link=link)
        self.turn(shared.use("plan_batch", activity="test:item", args={"query": {"county": "Citrus"}}, limit=30),
                  "Run 30 property details for up to 30 units of usage?", posts=(200,))
        self.assertIn("Run 30 property details", self.post.call_args.args[1])
        plan = next(v for k, v in state._mem.items() if k.startswith("batch:plan:"))
        self.assertEqual(plan["quotes"], [[self.at(200)]])
        said = self.send("Yes, go ahead.", channel=self.channel, link=link)
        self.assertTrue(said)
        self.assertEqual(self.start(plan), [])
        self.assertIn("type it here", self.told())
        self.assertEqual(self.answer(plan, "Yes, go ahead.", 1000), [plan["id"]])


class TimingTests(unittest.TestCase):
    def setUp(self):
        state._mem.clear()

    def test_rolling_average_and_defaults(self):
        self.assertEqual(timings.per_item("datasift:map-detail"), 1.49)
        self.assertEqual(timings.per_item("tool:never-seen"), timings.DEFAULT_SECONDS)
        timings.record("tool:x", 10, items=5)
        timings.record("tool:x", 20, items=5)
        self.assertAlmostEqual(timings.per_item("tool:x"), 0.8 * 2 + 0.2 * 4)
        self.assertIn("tool:x", timings.snapshot())

    def test_names_and_job_estimates(self):
        args = {"action": "map-detail", "args": {"property_id": ["1", "2", "3"]}}
        self.assertEqual(timings.activity("datasift_account", args), "datasift:map-detail")
        self.assertEqual(timings.items("datasift_account", args), 3)
        job = {"task_type": "skill_job", "payload": {"tool": "datasift_account", "args": args}}
        self.assertAlmostEqual(timings.jobs_eta([job]), 3 * 1.49 + timings.per_item("llm:turn"))

    def test_describe(self):
        self.assertEqual(timings.describe(20), "under a minute")
        self.assertEqual(timings.describe(1490), "about 25 min")
        self.assertEqual(timings.describe(7200), "about 2 hours")


class RateShareTests(unittest.TestCase):
    def setUp(self):
        state._mem.clear()

    def test_background_gets_a_smaller_share(self):
        budget = throttle.RateBudget(per_minute=10, hour_soft_limit=100, use_state=False)
        self.assertEqual(budget.limits(background=False), (10, 100))
        bg_minute, bg_hour = budget.limits(background=True)
        self.assertLess(bg_minute, 10)
        self.assertLess(bg_hour, 100)
        with throttle.background():
            self.assertTrue(throttle.is_background())
        self.assertFalse(throttle.is_background())

    def test_background_hits_its_hourly_cap_while_chat_still_has_room(self):
        budget = throttle.RateBudget(per_minute=1000, hour_soft_limit=throttle.INTERACTIVE_RESERVE_HOUR + 3,
                                     use_state=False)
        for i in range(3):
            budget.record("api", now=1000 + i, background=True)
        with self.assertRaises(throttle.RateLimitError):
            budget.record("api", now=1010, background=True)
        budget.record("api", now=1011)  # live chat keeps its reserve

    def test_accounts_are_counted_apart(self):
        budget = throttle.RateBudget(use_state=False)
        budget.record("api", now=1000, account="a")
        self.assertEqual(budget._read("api", 1001, "a"), [1000])
        self.assertEqual(budget._read("api", 1001, "b"), [])
        with patch.dict(os.environ, {"DATASIFT_API_KEY": "secret-key"}):
            self.assertNotIn("secret", throttle.account_id())
            self.assertEqual(len(throttle.account_id()), 12)

    def test_shared_count_is_atomic_across_threads(self):
        budget = throttle.RateBudget(per_minute=10_000, hour_soft_limit=10_000, use_state=True)
        threads = [threading.Thread(target=lambda: [budget.record("map", account="t") for _ in range(25)])
                   for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(state.get(budget._key("map", "t"))), 100)

    def test_pacer_rate(self):
        self.assertAlmostEqual(throttle.Throttle(min_ms=500, max_ms=1000).per_minute, 80.0)


if __name__ == "__main__":
    unittest.main()
