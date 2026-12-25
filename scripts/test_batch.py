"""Offline: batch sizing, approval, resumable steps, stop, pause, cancel; timing ledger; rate shares.

Run: python scripts/test_batch.py
"""
from __future__ import annotations

import csv
import io
import os
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))

os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

from app import batch, bus, state, timings  # noqa: E402
from clients import throttle  # noqa: E402

PAYLOAD = {"operator_id": "op1", "channel_id": "chan1", "first_message_id": "m1"}
LATER = {**PAYLOAD, "first_message_id": "m2"}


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
        out = batch.propose("atlas", activity, {"query": {"county": "Citrus"}}, limit=limit, payload=PAYLOAD)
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

    def reply(self, text, turn="m2", **extra):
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
                self.assertTrue(self.tool_call(other["plan_id"], self.reply("yes", "m3"))[1]["ok"])
                self.assertEqual(self.queued(), [mine["plan_id"], other["plan_id"]])

    def test_a_used_reply_is_refused_at_the_start_itself(self):
        fake()
        small, large = self.propose(limit=30), self.propose(limit=50)
        self.assertTrue(batch.start("atlas", small["plan_id"], LATER)["ok"])
        self.assertIn("another plan", batch.start("atlas", large["plan_id"], LATER)["error"])
        self.assertEqual(self.queued(), [small["plan_id"]])

    def race(self, plans):
        """Start every plan twice at once, all from the same message."""
        results, barrier = [], threading.Barrier(2 * len(plans))

        def go(plan):
            barrier.wait()
            results.append(batch.start("atlas", plan["plan_id"], LATER)["ok"])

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
        later = batch.propose("atlas", "test:item", {"query": {}}, limit=5, payload=self.reply("another", "m1b"))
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
        theirs = batch.propose("roma", "test:item", {"query": {}}, limit=50, payload=PAYLOAD)
        self.assertTrue(self.tool_call(mine["plan_id"], self.reply("yes"))[0])
        self.assertTrue(self.tool_call(theirs["plan_id"], self.reply("yes"), "roma")[0])
        self.assertTrue(self.tool_call(theirs["plan_id"], self.reply(theirs["confirm_code"]), "roma")[1]["ok"])
        self.assertEqual(self.queued(), [theirs["plan_id"]])

    def test_another_operators_or_an_old_plan_does_not_make_a_yes_ambiguous(self):
        fake()
        batch.propose("atlas", "test:item", {"query": {}}, limit=50, payload={**PAYLOAD, "operator_id": "op2"})
        old = self.propose(limit=20)
        state.update(f"batch:plan:{old['plan_id']}", lambda p: ({**p, "created": 0}, None))
        plan = self.propose(limit=30)
        self.assertTrue(self.tool_call(plan["plan_id"], self.reply("yes"))[1]["ok"])

    def test_a_changed_quantity_is_a_new_plan_that_needs_a_later_answer(self):
        fake()
        first = self.propose(limit=30)
        change = self.reply("Yes, just the first ten")
        self.assertTrue(self.tool_call(first["plan_id"], change)[0])
        second = batch.propose("atlas", "test:item", {"query": {"county": "Citrus"}}, limit=10, payload=change,
                               replaces=first["plan_id"])
        self.assertEqual(second["replaced"], first["plan_id"])
        self.assertTrue(self.tool_call(second["plan_id"], change)[0], "approved by the message that asked for it")
        self.assertFalse(batch.start("atlas", second["plan_id"], change)["ok"])
        self.assertEqual(self.queued(), [])
        yes = self.reply("yes", "m3")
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
        later = {**PAYLOAD, "first_message_id": "m3"}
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
