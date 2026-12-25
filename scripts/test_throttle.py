"""Tests for DataSift request pacing and rolling-window rate tracking."""
from __future__ import annotations

import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))

os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

from clients.throttle import DEFAULT_THROTTLE, RateBudget, RateLimitError  # noqa: E402
import starter_team  # noqa: E402


def setUpModule():
    starter_team.use()


class ThrottleAndRateBudgetTests(unittest.TestCase):
    def test_default_pacing_targets_sustained_hourly_limit(self):
        self.assertGreaterEqual(DEFAULT_THROTTLE.min_ms, 650)
        self.assertGreaterEqual(DEFAULT_THROTTLE.max_ms, 850)

    def test_independent_api_and_map_buckets(self):
        budget = RateBudget(per_minute=120, per_hour=5000, hour_soft_limit=10, use_state=False)
        for i in range(4):
            budget.record("api", now=10_000 + i)
        for i in range(2):
            budget.record("map", now=10_000 + i)
        st = budget.status(now=10_010)
        self.assertEqual(st["api"]["used_hour"], 4)
        self.assertEqual(st["api"]["remaining_hour"], 6)
        self.assertEqual(st["map"]["used_hour"], 2)
        self.assertEqual(st["map"]["remaining_hour"], 8)

    def test_rolling_window_prunes_old_calls_and_blocks_at_soft_cap(self):
        budget = RateBudget(per_minute=120, per_hour=5000, hour_soft_limit=3, use_state=False)
        budget.record("api", now=1000)
        budget.record("api", now=1010)
        budget.record("api", now=1020)
        with self.assertRaises(RateLimitError) as ctx:
            budget.record("api", now=1030)
        self.assertEqual(ctx.exception.group, "api")
        self.assertEqual(ctx.exception.used, 3)
        self.assertGreater(ctx.exception.retry_after, 3500)
        self.assertIn("HTTP 429", str(ctx.exception))
        # Once the oldest call ages past 3600s, a new slot opens.
        budget.record("api", now=4601)
        self.assertEqual(budget.status("api", now=4601)["used_hour"], 3)

    def test_estimate_check_warns_before_locking_account(self):
        budget = RateBudget(per_minute=120, per_hour=5000, hour_soft_limit=10, use_state=False)
        for i in range(8):
            budget.record("api", now=5000 + i)
        self.assertIsNone(budget.estimate_check("api", 2, now=5010))
        warning = budget.estimate_check("api", 5, now=5010)
        self.assertIsNotNone(warning)
        self.assertIn("lock the account's API", warning)
        self.assertIn("batch and schedule", warning)


class RateQueueTests(unittest.TestCase):
    def setUp(self):
        from app import state
        state.put("datasift:rate_queue", [])

    def test_enqueue_dedupe_drain_and_hourly_update(self):
        from datetime import datetime, timezone
        from unittest.mock import patch
        from app import rate_queue

        budget = RateBudget(per_minute=120, per_hour=5000, hour_soft_limit=10, use_state=False)
        for i in range(9):
            budget.record("api", now=10_000 + i)

        task = {
            "target_agent": "atlas",
            "slack_channel": "1234567890",
            "thread_id": None,
            "conversation_id": "discord:1234567890:-:tyler",
            "payload": {"text": "Pull all 162 records with details"},
        }
        e1 = rate_queue.enqueue(task, group="api", calls_needed=5, reason="budget")
        e2 = rate_queue.enqueue(task, group="api", calls_needed=5, reason="budget")
        self.assertEqual(e1["id"], e2["id"])
        self.assertEqual(len(rate_queue.list_queue()), 1)

        # Not enough room yet (only 1 remaining, needs 5) -> stays queued.
        still = rate_queue.drain(datetime.fromtimestamp(10_020, tz=timezone.utc), budget=budget)
        self.assertEqual(still, [])
        self.assertEqual(len(rate_queue.list_queue()), 1)

        # Top of the hour posts one update to the channel, then dedupes for that hour.
        posted = []
        top = datetime(2026, 12, 19, 15, 1, 0, tzinfo=timezone.utc)
        with patch.object(rate_queue.chat, "post", side_effect=lambda ch, txt, **kw: posted.append((ch, txt, kw))):
            first = rate_queue.hourly_update(top, budget=budget)
            second = rate_queue.hourly_update(top, budget=budget)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])
        self.assertEqual(posted[0][0], "1234567890")
        self.assertIn("Hourly DataSift queue update", posted[0][1])

        # After the window rolls over (>3600s), drain re-enqueues the task on the bus.
        fired = rate_queue.drain(datetime.fromtimestamp(14_000, tz=timezone.utc), budget=budget)
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["target_agent"], "atlas")
        self.assertEqual(fired[0]["source"], "rate_queue")
        self.assertEqual(rate_queue.list_queue(), [])

    def test_rate_queue_concurrency_cancel_and_slack_thread(self):
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime, timezone
        from unittest.mock import patch
        from app import bus, rate_queue, scheduler, state
        from app.registry import load_agents

        bus._mem_tasks.clear()
        state.put("datasift:rate_queue", [])
        budget_ok = type("B", (), {"status": staticmethod(lambda group, now=None: {"remaining_hour": 100})})()

        # Concurrent producers preserve both entries.
        def prod(i):
            return rate_queue.enqueue({
                "target_agent": "atlas", "slack_channel": "C1", "slack_thread": f"100.{i}",
                "thread_id": f"t{i}", "conversation_id": f"slack:C1:100.{i}:op",
                "payload": {"text": f"ask {i}"},
            }, group="api", calls_needed=1)

        with ThreadPoolExecutor(2) as pool:
            list(pool.map(prod, [1, 2]))
        self.assertEqual(len(rate_queue.list_queue()), 2)

        # Scoped cancel removes only matching conversation.
        removed = rate_queue.cancel(conversation_id="slack:C1:100.1:op", agent="atlas")
        self.assertEqual(len(removed), 1)
        self.assertEqual(len(rate_queue.list_queue()), 1)

        # Concurrent drain dispatches remaining item once and preserves slack_thread.
        with ThreadPoolExecutor(2) as pool:
            res = list(pool.map(lambda _: rate_queue.drain(budget=budget_ok), range(2)))
        fired = [t for batch in res for t in batch]
        self.assertEqual(len(fired), 1)
        self.assertEqual(fired[0]["slack_thread"], "100.2")
        self.assertEqual(rate_queue.list_queue(), [])

        # Scheduler: missing channel does not consume daily claim; restoring channel enqueues once.
        bus._mem_tasks.clear()
        state._mem.clear()
        roma = load_agents()["roma"]
        when = datetime(2026, 12, 23, 13, 54, 30, tzinfo=timezone.utc)
        scheduler._last_tick = 0
        with patch.object(scheduler, "load_agents", return_value={"roma": roma}), \
                patch.object(scheduler, "resolve_channel", return_value=None), \
                patch.object(rate_queue, "drain", return_value=[]), \
                patch.object(rate_queue, "hourly_update", return_value=[]):
            self.assertEqual(scheduler.tick(when, force=True), [])
        scheduler._last_tick = 0
        with patch.object(scheduler, "load_agents", return_value={"roma": roma}), \
                patch.object(scheduler, "resolve_channel", return_value="999"), \
                patch.object(rate_queue, "drain", return_value=[]), \
                patch.object(rate_queue, "hourly_update", return_value=[]):
            first = scheduler.tick(when, force=True)
            second = scheduler.tick(when, force=True)
        self.assertEqual(len(first), 1)
        self.assertEqual(second, [])

    def test_kept_fixes_queue_schedule_and_reply_routing(self):
        import threading
        from concurrent.futures import ThreadPoolExecutor
        from datetime import datetime, timezone
        from unittest.mock import patch
        from app import bus, rate_queue, scheduler, state
        from app.registry import load_agents

        bus._mem_tasks.clear()
        state._mem.clear()

        def item(i, **extra):
            return {"target_agent": "atlas", "slack_channel": "C1", "conversation_id": f"discord:C1:-:op{i}",
                    "payload": {"text": f"ask {i}", **extra}}

        # 5: a failed insert leaves the item queued; a producer arriving during a drain survives.
        rate_queue.enqueue(item(1))
        gate, paused = threading.Event(), threading.Event()

        class Budget:
            def status(self, group="api", now=None):
                paused.set()
                gate.wait(5)
                return {"remaining_hour": 100}

        with patch.object(bus.Transaction, "insert", side_effect=RuntimeError("insert failed")):
            with self.assertRaises(RuntimeError):
                rate_queue.drain(budget=type("B", (), {"status": staticmethod(lambda g, now=None: {"remaining_hour": 100})})())
        self.assertEqual([i["ask"] for i in rate_queue.list_queue()], ["ask 1"])
        with ThreadPoolExecutor(2) as pool:
            drained = pool.submit(rate_queue.drain, budget=Budget())
            self.assertTrue(paused.wait(5))
            produced = pool.submit(rate_queue.enqueue, item(2))
            gate.set()
            fired = drained.result(5)
            produced.result(5)
        self.assertEqual([t["payload"]["text"] for t in fired], ["ask 1"])
        self.assertEqual([i["ask"] for i in rate_queue.list_queue()], ["ask 2"])

        # 10: a top-level message stays top-level; Slack and Discord reply targets survive the queue.
        state._mem.clear()
        rate_queue.enqueue(item(3))
        rate_queue.enqueue({**item(4), "slack_thread": "100.0"})
        rate_queue.enqueue(item(5, reply_to="discord-msg-5", thread="t-5"))
        ok = type("B", (), {"status": staticmethod(lambda g, now=None: {"remaining_hour": 100})})()
        routed = {t["payload"]["text"]: t["slack_thread"] for t in rate_queue.drain(budget=ok)}
        self.assertEqual(routed, {"ask 3": None, "ask 4": "100.0", "ask 5": "discord-msg-5"})

        # 9: a failed insertion keeps the daily run; two concurrent ticks make one task.
        bus._mem_tasks.clear()
        state._mem.clear()
        roma = load_agents()["roma"]
        when = datetime(2026, 12, 23, 13, 54, 30, tzinfo=timezone.utc)
        common = dict(load_agents=lambda: {"roma": roma}, resolve_channel=lambda a, s: "999")
        with patch.multiple(scheduler, **common), patch.object(rate_queue, "drain", return_value=[]), \
                patch.object(rate_queue, "hourly_update", return_value=[]):
            with patch.object(bus.Transaction, "insert", side_effect=RuntimeError("insert failed")):
                with self.assertRaises(RuntimeError):
                    scheduler.tick(when, force=True)
            with ThreadPoolExecutor(2) as pool:
                ticks = list(pool.map(lambda _: scheduler.tick(when, force=True), range(2)))
        self.assertEqual(sum(len(t) for t in ticks), 1)
        self.assertEqual(len([t for t in bus._mem_tasks if t["task_type"] == "scheduled_skill"]), 1)


if __name__ == "__main__":
    unittest.main()
