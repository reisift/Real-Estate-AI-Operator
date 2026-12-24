"""Offline: Quinn's business brief (kpi-engine). Counting rules, periods, the rendered brief, and the run gate.

Run: python scripts/test_kpi_engine.py
"""
from __future__ import annotations

import contextlib
import io
import os
import sys
import unittest
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

from app import runner, skills  # noqa: E402

ENGINE = skills._load_module(ROOT / "Skills" / "operations" / "kpi-engine" / "scripts" / "kpi_engine.py")
MONDAY = datetime(2026, 7, 7, 13, 0, tzinfo=timezone.utc)      # Tue Jul 7 09:00 ET is the day after Mon Jul 6
WEEKLY_RUN = datetime(2026, 7, 13, 13, 0, tzinfo=timezone.utc)  # Mon Jul 13 09:00 ET


class FakeAccount:
    def usage_left(self):
        return {"usage": 1320, "limit": 50000, "allowance_left": 48680}


class FakePuller(ENGINE.Puller):
    def __init__(self):
        super().__init__(account=FakeAccount())
        self.events, self.upload_rows, self.deal_rows = ENGINE._fixture()
        self.log_windows = []
        self.owner_reads = []

    def get(self, path, params=None):
        self.calls += 1
        if path == "status/":
            return {"results": [{"title": t} for t in ("new_lead", "qualified_lead", "dead_lead", "not_interested")]}
        if path == "account/user/":
            return {"results": [
                {"email": "amy@example.com", "first_name": "Amy", "last_name": "Caller", "role": "acquisitions", "is_active": True},
                {"email": "bo@example.com", "first_name": "Bo", "last_name": "Closer", "role": "admin", "is_active": True},
                {"email": "dee@example.com", "first_name": "Dee", "last_name": "Idle", "role": "lead_manager", "is_active": True},
                {"email": "gone@example.com", "first_name": "Gone", "last_name": "User", "role": "admin", "is_active": False},
                {"email": "admin@example.com", "first_name": "Ad", "last_name": "Min", "role": "sensei", "is_active": True},
            ]}
        if path.startswith("owner/"):
            self.owner_reads.append(path)
            return {"uuid": path.split("/")[1], "predictivecall_attempts": 0,
                    "phones": [{"number": "(555) 000-0103", "status": "NO_ANSWER"}]}
        if path.startswith("siftline/board/column/") and path.endswith("/card/"):
            return {"results": []}
        raise AssertionError(f"unexpected read {path}")

    def log(self, start, end, max_pages, types=ENGINE.LOG_TYPES, include_property=False):
        self.log_windows.append((start, end, tuple(types), include_property))
        return [e for e in self.events if e["event_type"] in types], False

    def uploads(self, start):
        return list(self.upload_rows)

    def deals(self):
        return list(self.deal_rows)

    def boards(self):
        return [
            {"uuid": "b1", "title": "Lead Management", "columns": [
                {"uuid": "c1", "title": "New Lead (Unqualified)", "count": 4},
                {"uuid": "c2", "title": "HOT Leads (Qualified)", "count": 3},
                {"uuid": "c3", "title": "Dead Lead", "count": 50}]},
            {"uuid": "b2", "title": "Acquisitions", "columns": [
                {"uuid": "c4", "title": "Appointment / Make Offer", "count": 2},
                {"uuid": "c5", "title": "Offer Follow-Up", "count": 1},
                {"uuid": "c6", "title": "Offer Rejected", "count": 9}]},
            {"uuid": "b3", "title": "Flips", "columns": [{"uuid": "c7", "title": "Sold", "count": 4}]},
            {"uuid": "b4", "title": "Rentals", "columns": [{"uuid": "c8", "title": "Leased", "count": 2}]},
        ]


def config():
    cfg = ENGINE.load_config(ROOT / "Skills" / "operations" / "kpi-engine" / "config.json")
    cfg["excluded_users"] = ["admin@example.com"]
    return cfg


class CountingRules(unittest.TestCase):
    def test_selftest_passes(self):
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(ENGINE.selftest(), 0, out.getvalue())


class Periods(unittest.TestCase):
    def test_scheduled_daily_is_yesterday_vs_same_weekday_last_week(self):
        main, compare = ENGINE.resolve_windows(config(), now=MONDAY)
        self.assertEqual((main["from"], main["to"], main["label"]), ("2026-07-06", "2026-07-06", "yesterday"))
        self.assertEqual((compare["from"], compare["to"]), ("2026-06-29", "2026-06-29"))

    def test_weekly_day_is_last_week_monday_to_sunday_vs_the_week_before(self):
        main, compare = ENGINE.resolve_windows(config(), now=WEEKLY_RUN)
        self.assertEqual((main["from"], main["to"], main["label"]), ("2026-07-06", "2026-07-12", "last_week"))
        self.assertEqual((compare["from"], compare["to"]), ("2026-06-29", "2026-07-05"))

    def test_last_week_is_monday_to_sunday(self):
        main, _ = ENGINE.resolve_windows(config(), period="last_week", now=MONDAY)
        self.assertEqual((main["from"], main["to"]), ("2026-06-29", "2026-07-05"))

    def test_long_period_compares_with_the_days_before_it(self):
        _, compare = ENGINE.resolve_windows(config(), day_from="2026-06-01", day_to="2026-06-14", now=MONDAY)
        self.assertEqual((compare["from"], compare["to"]), ("2026-05-18", "2026-05-31"))

    def test_today_has_no_comparison(self):
        self.assertIsNone(ENGINE.resolve_windows(config(), period="today", now=MONDAY)[1])

    def test_long_range_refused(self):
        with self.assertRaises(ValueError):
            ENGINE.resolve_windows(config(), day_from="2026-01-01", day_to="2026-03-01", now=MONDAY)


class Brief(unittest.TestCase):
    def run_brief(self, **kw):
        return ENGINE.run_report(config=config(), puller=FakePuller(), now=kw.pop("now", MONDAY), **kw)

    def test_end_to_end_brief(self):
        out = self.run_brief()
        text = out["dashboard"]
        self.assertTrue(out["ok"])
        for block in ("Business Brief", "MARKETING IN", "PHONES", "SALES FUNNEL", "TEAM", "PACE", "PIPELINE RIGHT NOW"):
            self.assertIn(block, text)
        self.assertIn("YESTERDAY (Mon, Jul 6) · vs Mon, Jun 29", text)
        self.assertIn("Records uploaded: 190 new", text)
        self.assertIn("Offers made 2", text)
        self.assertIn("Under contract 1", text)
        self.assertIn("Contact rate: 66.7% (2 of 3 records dialed got a correct number or a sales status)", text)
        self.assertIn("Records contacted: 2 · moved to a sales status: 1", text)
        self.assertIn("1 lead", text)
        self.assertEqual(out["totals"]["offers"], 2)
        self.assertNotIn("state", out)

    def test_compares_with_the_same_weekday_last_week(self):
        text = self.run_brief()["dashboard"]
        self.assertIn("4 dials (+3)", text)
        self.assertIn("190 records uploaded (+90)", text)

    def test_phone_statuses_split_first_time_and_follow_up_dials(self):
        puller = FakePuller()
        out = ENGINE.run_report(config=config(), puller=puller, now=MONDAY)
        text = out["dashboard"]
        self.assertIn("owner/o3/", puller.owner_reads)
        self.assertIn("- First-time dials 2 to 2 numbers: correct 1 · no answer 1", text)
        self.assertIn("- Follow-up dials 2 to 2 numbers: wrong 1 · no change 1", text)
        self.assertIn("- Marked without a dial: wrong 1", text)
        self.assertNotIn("Not sorted", text)
        self.assertNotIn("unread_owners", out["phones"])

    def test_owner_reads_are_capped(self):
        cfg = config()
        cfg["max_phone_lookups"] = 0
        puller = FakePuller()
        text = ENGINE.run_report(config=cfg, puller=puller, now=MONDAY)["dashboard"]
        self.assertEqual(puller.owner_reads, [])
        self.assertIn("- Not sorted: 1 dial (the number's status couldn't be read)", text)

    def test_sales_funnel_lines(self):
        text = self.run_brief()["dashboard"]
        self.assertIn("- New leads 1 (+1) · unqualified 1 (+1) · qualified 2 (+2): cold 1 · warm 0 · hot 1", text)
        self.assertIn("- Temperature: warmed up 1 · cooled down 1", text)
        self.assertIn("- Not interested 1 (+1) · lead to ghosting 1 · lead to dead 1 · lost deal 1", text)
        self.assertIn("- Sent to acquisitions 1 · appointments 1", text)

    def test_team_comes_from_the_account_roster(self):
        out = self.run_brief()
        text = out["dashboard"]
        self.assertIn("TEAM (dial floor 150)", text)
        self.assertIn("- Amy C. (Acquisitions): 3 dials (below 150)", text)
        self.assertIn("Bo C. (Admin)", text)
        self.assertIn("- Nothing logged: Dee I.", text)
        self.assertNotIn("Gone U.", text)
        self.assertNotIn("Ad M.", text)
        self.assertEqual(out["nothing_logged"], ["Dee I."])

    def test_pipeline_is_every_board_with_open_cards(self):
        text = self.run_brief()["dashboard"]
        self.assertIn("Lead Management: 7", text)
        self.assertIn("Acquisitions: 3", text)
        self.assertIn("Rentals: 2", text)
        self.assertNotIn("Flips", text)
        self.assertIn("48,680 of 50,000", text)

    def test_weekly_brief_is_last_week_with_a_day_by_day_table(self):
        puller = FakePuller()
        out = ENGINE.run_report(config=config(), puller=puller, now=WEEKLY_RUN)
        text = out["dashboard"]
        self.assertTrue(text.startswith("Weekly Brief"))
        self.assertIn("LAST WEEK (Mon, Jul 6 to Sun, Jul 12) · vs the week before", text)
        self.assertIn("DAY BY DAY", text)
        self.assertIn("TEAM (dial floor 750)", text)
        self.assertEqual(len(puller.log_windows), 4)  # activity + statuses, for last week and the week before
        status_reads = [w for w in puller.log_windows if w[2] == (ENGINE.PROPERTY_STATUS,)]
        self.assertTrue(status_reads and all(w[3] for w in status_reads))
        self.assertNotIn(ENGINE.PROPERTY_STATUS, ENGINE.LOG_TYPES)

    def test_saturday_has_no_floor_or_nothing_logged(self):
        saturday_run = datetime(2026, 7, 12, 13, 0, tzinfo=timezone.utc)  # Sun Jul 12: reports Sat Jul 11
        text = self.run_brief(now=saturday_run)["dashboard"]
        self.assertNotIn("dial floor", text)
        self.assertNotIn("Nothing logged", text)

    def test_on_request_period_shows_trend(self):
        out = self.run_brief(day_from="2026-07-05", day_to="2026-07-07")
        self.assertIn("DAY BY DAY", out["dashboard"])
        self.assertIn("PERIOD (Sun, Jul 5 to Tue, Jul 7)", out["dashboard"])


class RunGate(unittest.TestCase):
    def test_brief_runs_on_a_direct_ask_only(self):
        for ask in ("pull the business brief", "give me yesterday's KPIs", "run the weekly brief",
                    "how did we do yesterday"):
            self.assertTrue(runner.skill_was_requested(ask, "kpi-engine"), ask)
        for chat in ("what do you think about our KPIs?", "should we track more KPIs"):
            self.assertFalse(runner.skill_was_requested(chat, "kpi-engine"), chat)


if __name__ == "__main__":
    unittest.main(verbosity=2)
