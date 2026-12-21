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
