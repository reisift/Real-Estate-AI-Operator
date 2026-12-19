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


if __name__ == "__main__":
    unittest.main()
