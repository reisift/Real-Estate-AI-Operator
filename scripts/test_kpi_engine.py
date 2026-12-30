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
import starter_team  # noqa: E402

ENGINE = skills._load_module(ROOT / "Skills" / "operations" / "kpi-engine" / "scripts" / "kpi_engine.py")
MONDAY = datetime(2026, 7, 7, 13, 0, tzinfo=timezone.utc)      # Tue Jul 7 09:00 ET is the day after Mon Jul 6
WEEKLY_RUN = datetime(2026, 7, 13, 13, 0, tzinfo=timezone.utc)  # Mon Jul 13 09:00 ET


def setUpModule():
    starter_team.use()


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
    cfg["timezone"] = "America/New_York"  # The fixtures' clock, whatever zone this install reports in.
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

    def test_permission_path_holds_explanations_offers_and_refusals(self):
        from app.registry import load_agents
        quinn = load_agents()["quinn"]
        tool = next(t for t in skills.tools_for(quinn) if t.skill == "kpi-engine")
        payload = {"operator_id": "op", "conversation_id": "c-kpi", "task_id": "t1"}
        for heard in ("Give me a brief explanation of our listing process", "How did we do on that offer?",
                      "Do not send the business brief", "give me a brief summary of the call",
                      "how did we do with the seller"):
            self.assertEqual(runner._permission(tool, {}, {**payload, "text": heard}, heard, ""), runner._HELD_SKILL, heard)
        for heard in ("How did we do yesterday?", "how did the team do last week", "Run the weekly brief",
                      "pull the business brief", "give me yesterday's KPIs", "send our daily brief"):
            self.assertEqual(runner._permission(tool, {}, {**payload, "text": heard}, heard, ""), "", heard)


AMY = {"email": "amy@example.com", "first_name": "Amy", "last_name": "Caller"}
BO = {"email": "bo@example.com", "first_name": "Bo", "last_name": "Closer"}
ROSTER_ROWS = [
    {"email": "amy@example.com", "first_name": "Amy", "last_name": "Caller", "role": "acquisitions", "is_active": True},
    {"email": "bo@example.com", "first_name": "Bo", "last_name": "Closer", "role": "admin", "is_active": True},
]


def ev(n, et, ts, resource="", source="", author=None, **payload):
    row = {"id": f"t{n}", "event_type": et, "timestamp": ts, "resource": resource, "payload": payload, "source": source}
    if author:
        row["author_extra_info"] = author
    return row


def call(uuid, number, direction="outbound", duration=None, user=None):
    line = "8650000001"
    return {"uuid": uuid, "origin_number": line if direction == "outbound" else number,
            "destination_number": number if direction == "outbound" else line,
            "direction": direction, "duration": duration, "external_user": user or {}}


def counted(events, now=MONDAY, period=""):
    cfg = config()
    window, _ = ENGINE.resolve_windows(cfg, period=period, now=now)
    tz = ENGINE.ZoneInfo(cfg["timezone"])
    return ENGINE.count(events, window, tz, cfg, lead_statuses={"new_lead"}, columns={}, owner_dept={}), cfg


def rendered(res, cfg, roster=None, uploads=None, deals=None):
    start = datetime(2026, 7, 6, 4, tzinfo=timezone.utc)
    end = datetime(2026, 7, 7, 4, tzinfo=timezone.utc)
    uploads = uploads or ENGINE.summarize_uploads([], start, end)
    deals = deals or ENGINE.summarize_deals([], start, end)
    return "\n".join(ENGINE.render_section(res, uploads, deals, cfg, title="T", roster=roster or {}))


class FailingPuller(FakePuller):
    """K02: any named source raises the way a DataSift read error does."""

    def __init__(self, fail=(), uploads=None, deals=None):
        super().__init__()
        self.fail = set(fail)
        if uploads is not None:
            self.upload_rows = uploads
        if deals is not None:
            self.deal_rows = deals

    def _maybe(self, label):
        if label in self.fail:
            raise ENGINE.CRMError(f"{label} read failed (test)")

    def uploads(self, start):
        self._maybe("uploads")
        return super().uploads(start)

    def deals(self):
        self._maybe("deals")
        return super().deals()

    def boards(self):
        self._maybe("boards")
        return super().boards()

    def users(self):
        self._maybe("team")
        return super().users()

    def board_owners(self, boards, overrides):
        self._maybe("board_owners")
        return super().board_owners(boards, overrides)


class FailedReads(unittest.TestCase):
    """K02: a failed source is unavailable in the brief and the payload, never a zero or a fallback."""

    def brief(self, **kw):
        return ENGINE.run_report(config=config(), puller=FailingPuller(**kw), now=MONDAY)

    def test_uploads_failure(self):
        out = self.brief(fail={"uploads"})
        self.assertIn("uploads unavailable", out["dashboard"])
        self.assertIn("- Records uploaded: unavailable (the upload read failed)", out["dashboard"])
        self.assertNotIn("Records uploaded: 0", out["dashboard"])
        self.assertEqual(out["uploads"], {"available": False})
        self.assertEqual(out["unavailable"], ["uploads"])

    def test_deals_failure(self):
        out = self.brief(fail={"deals"})
        self.assertIn("- Deals logged: unavailable (the deal read failed)", out["dashboard"])
        self.assertEqual(out["deals"], {"available": False})

    def test_team_failure_has_no_idle_list(self):
        out = self.brief(fail={"team"})
        self.assertNotIn("Nothing logged", out["dashboard"])
        self.assertIsNone(out["nothing_logged"])
        self.assertEqual(out["unavailable"], ["team"])

    def test_boards_failure_has_no_pipeline_and_no_prospecting_fallback(self):
        out = self.brief(fail={"boards"})
        text = out["dashboard"]
        self.assertIn("- Board snapshot unavailable (the board read failed)", text)
        self.assertIn("- By department: unavailable (board ownership couldn't be read)", text)
        self.assertNotIn("Prospecting", text)
        self.assertEqual(out["pipeline"], {"available": False})
        self.assertIsNone(out["phones"]["by_dept"])

    def test_board_owner_failure_alone(self):
        out = self.brief(fail={"board_owners"})
        self.assertIn("- By department: unavailable (board ownership couldn't be read)", out["dashboard"])
        self.assertNotIn("Prospecting", out["dashboard"])
        self.assertIn("Lead Management: 7", out["dashboard"])

    def test_every_source_failing_together(self):
        out = self.brief(fail={"uploads", "deals", "team", "boards", "board_owners"})
        text = out["dashboard"]
        for line in ("Records uploaded: unavailable", "Deals logged: unavailable", "Board snapshot unavailable",
                     "By department: unavailable"):
            self.assertIn(line, text)
        self.assertNotIn("Nothing logged", text)
        self.assertEqual(out["unavailable"], ["boards", "deals", "team", "uploads"])  # board_owners never attempted

    def test_genuinely_empty_reads_are_zero(self):
        out = self.brief(uploads=[], deals=[])
        self.assertIn("- Records uploaded: 0", out["dashboard"])
        self.assertEqual(out["uploads"]["new"], 0)
        self.assertEqual(out["deals"]["logged"], 0)
        self.assertIn("- By department: Prospecting", out["dashboard"])
        self.assertEqual(out["unavailable"], [])


class CutLogPuller(FakePuller):
    """K03: the current (July) or comparison (June) activity log comes back truncated."""

    def __init__(self, cut_current=False, cut_compare=False):
        super().__init__()
        self.cut_current, self.cut_compare = cut_current, cut_compare

    def log(self, start, end, max_pages, types=ENGINE.LOG_TYPES, include_property=False):
        rows, _ = super().log(start, end, max_pages, types, include_property)
        current = start >= datetime(2026, 7, 1, tzinfo=timezone.utc)
        return rows, (self.cut_current if current else self.cut_compare)


class IncompleteLog(unittest.TestCase):
    """K03: a cut-off current log reports totals as low and makes no judgments."""

    def test_current_cut_suppresses_deltas_floor_idle_and_compare(self):
        puller = CutLogPuller(cut_current=True)
        out = ENGINE.run_report(config=config(), puller=puller, now=MONDAY)
        text = out["dashboard"]
        self.assertIn("The activity log was too long to read in full. Totals below are low.", out["callouts"])
        self.assertIn("4 dials", text)
        self.assertNotIn("4 dials (+3)", text)
        self.assertNotIn("dial floor", text)
        self.assertNotIn("below 150", text)
        self.assertNotIn("Nothing logged", text)
        self.assertIn("190 records uploaded (+90)", text)  # uploads don't come from the log
        self.assertFalse(out["complete"])
        self.assertIsNone(out["nothing_logged"])
        self.assertIsNone(out["dial_floor"])
        self.assertNotIn("compare", out)
        self.assertEqual(len(puller.log_windows), 2)  # the comparison log isn't read at all

    def test_current_cut_with_no_calls_claims_nothing(self):
        puller = CutLogPuller(cut_current=True)
        puller.events = []
        out = ENGINE.run_report(config=config(), puller=puller, now=MONDAY)
        self.assertNotIn("No calls logged", out["dashboard"])
        self.assertFalse(any("No calls" in c or "no new leads" in c for c in out["callouts"]))
        self.assertIn("- The activity log was cut off, so there are no call totals to report.", out["dashboard"])

    def test_comparison_cut_only_drops_the_deltas(self):
        out = ENGINE.run_report(config=config(), puller=CutLogPuller(cut_compare=True), now=MONDAY)
        text = out["dashboard"]
        self.assertTrue(out["complete"])
        self.assertNotIn("4 dials (+3)", text)
        self.assertIn("TEAM (dial floor 150)", text)
        self.assertEqual(out["nothing_logged"], ["Dee I."])
        self.assertNotIn("compare", out)

    def test_complete_control(self):
        out = ENGINE.run_report(config=config(), puller=CutLogPuller(), now=MONDAY)
        self.assertTrue(out["complete"])
        self.assertIn("4 dials (+3)", out["dashboard"])
        self.assertEqual(out["dial_floor"], 150)


class CountingFixes(unittest.TestCase):
    def test_call_across_midnight_counts_once_on_the_day_it_started(self):
        # K04: dial Mon Jul 6 23:59:58 ET, answer Tue Jul 7 00:00:08 ET.
        events = [ev(1, ENGINE.MADE, "2026-07-07 03:59:58", "o1", call=call("x1", "5550000101", user=AMY)),
                  ev(2, ENGINE.ANSWERED, "2026-07-07 04:00:08", "o1",
                     call=call("x1", "5550000101", duration=130, user=AMY))]
        monday, _ = counted(events)
        tuesday, _ = counted(events, now=datetime(2026, 7, 8, 13, 0, tzinfo=timezone.utc))
        self.assertEqual(monday["totals"]["dials"] + tuesday["totals"]["dials"], 1)
        self.assertEqual((monday["totals"]["dials"], monday["totals"]["answered"]), (1, 1))
        self.assertEqual(monday["totals"]["conversations"], 1)
        self.assertEqual((tuesday["totals"]["answered"], tuesday["totals"]["conversations"]), (0, 0))

    def test_log_is_read_past_the_window_edges(self):
        # Local midnight on July 6 and 7, 2026 in each report zone, expressed in UTC.
        for zone, hour in (("America/New_York", 4), ("America/Chicago", 5), ("America/Los_Angeles", 7)):
            with self.subTest(zone=zone):
                puller = FakePuller()
                cfg = config()
                cfg["timezone"] = zone
                ENGINE.run_report(config=cfg, puller=puller, now=MONDAY)
                start, end = puller.log_windows[0][:2]
                self.assertEqual(start, datetime(2026, 7, 6, hour, tzinfo=timezone.utc) - ENGINE.ANSWER_JOIN)
                self.assertEqual(end, datetime(2026, 7, 7, hour, tzinfo=timezone.utc) + ENGINE.ANSWER_JOIN)

    def test_manual_correct_marks_stay_out_of_per_dial_rates(self):
        # K05: one failed dial, two numbers marked correct by hand.
        events = [ev(1, ENGINE.MADE, "2026-07-06 14:00:00", "o1", call=call("y1", "5550000101", user=AMY)),
                  ev(2, ENGINE.NOANSWER, "2026-07-06 14:00:30", "o1", call=call("y1", "5550000101")),
                  ev(3, ENGINE.PHONE_STATUS, "2026-07-06 15:00:00", "o7", author=AMY,
                     owner={"phone": "5550000107", "status": ["UNKNOWN", "CORRECT"]}),
                  ev(4, ENGINE.PHONE_STATUS, "2026-07-06 15:10:00", "o8", author=AMY,
                     owner={"phone": "5550000108", "status": ["UNKNOWN", "CORRECT"]})]
        res, cfg = counted(events)
        text = rendered(res, cfg)
        self.assertEqual(res["totals"]["correct_numbers"], 2)
        self.assertEqual(res["phones"]["correct_from_dials"], 0)
        self.assertIn("Correct numbers 2 (0 from dials, 0.0% of dials)", text)
        self.assertIn("Dials per correct number: n/a", text)
        self.assertNotIn("200.0%", text)

    def test_correct_from_a_dial_control(self):
        events = [ev(1, ENGINE.MADE, "2026-07-06 14:00:00", "o1", call=call("y1", "5550000101", user=AMY)),
                  ev(2, ENGINE.ANSWERED, "2026-07-06 14:00:30", "o1",
                     call=call("y1", "5550000101", duration=90, user=AMY)),
                  ev(3, ENGINE.PHONE_STATUS, "2026-07-06 14:02:00", "o1", author=AMY,
                     owner={"phone": "5550000101", "status": ["UNKNOWN", "CORRECT"]})]
        res, cfg = counted(events)
        text = rendered(res, cfg)
        self.assertEqual(res["phones"]["correct_from_dials"], 1)
        self.assertIn("Correct numbers 1 (1 from dials, 100.0% of dials)", text)
        self.assertIn("Dials per correct number: 1.0", text)

    def test_inbound_only_day(self):
        # K06: answered inbound is work, and the day did have calls.
        events = [ev(1, ENGINE.RECEIVED, "2026-07-06 17:00:00", "o1",
                     call=call("z1", "5550000101", "inbound", 45, user=AMY))]
        res, cfg = counted(events)
        roster = ENGINE.roster_of(ROSTER_ROWS)
        self.assertEqual(res["people"]["amy@example.com"]["inbound_answered"], 1)
        self.assertEqual(ENGINE.idle_names(res, roster, cfg), ["Bo C."])
        callouts = ENGINE.callouts_for(res, cfg, False, None)
        self.assertIn("No outbound dials logged in DataSift for this period.", callouts)
        self.assertNotIn("No calls logged in DataSift for this period.", callouts)
        self.assertIn("Amy C. (Acquisitions): 1 inbound call answered", rendered(res, cfg, roster))

    def test_missed_only_day(self):
        events = [ev(1, ENGINE.MISSED, "2026-07-06 17:00:00", "o1", call=call("z2", "5550000101", "inbound"))]
        res, cfg = counted(events)
        self.assertIn("No outbound dials logged in DataSift for this period.", ENGINE.callouts_for(res, cfg, False, None))

    def test_empty_day(self):
        res, cfg = counted([])
        self.assertIn("No calls logged in DataSift for this period.", ENGINE.callouts_for(res, cfg, False, None))

    def test_sequence_texts_belong_to_automations(self):
        # K07: the sequence names its builder; the send is still the automation's.
        events = [ev(1, ENGINE.SMS_SENT, "2026-07-06 15:00:00", "o1", sms={"external_user": AMY}),
                  ev(2, ENGINE.SMS_SENT, "2026-07-06 15:05:00", "o2", source="sequence", sms={"external_user": AMY})]
        res, _ = counted(events)
        self.assertEqual(res["totals"]["sms_sent"], 2)
        self.assertEqual(res["people"]["amy@example.com"]["sms_sent"], 1)
        self.assertEqual(res["people"][ENGINE.AUTOMATION]["sms_sent"], 1)

    def test_automation_only_texts_leave_the_human_idle(self):
        events = [ev(1, ENGINE.SMS_SENT, "2026-07-06 15:05:00", "o2", source="sequence", sms={"external_user": AMY})]
        res, cfg = counted(events)
        self.assertIn("Amy C.", ENGINE.idle_names(res, ENGINE.roster_of(ROSTER_ROWS), cfg))

    def test_sms_only_and_status_only_people_show_their_work(self):
        # K08: the team line and the model payload use the same fields that make someone "active".
        events = [ev(1, ENGINE.SMS_SENT, "2026-07-06 15:00:00", "o1", sms={"external_user": AMY}),
                  ev(2, ENGINE.PROPERTY_STATUS, "2026-07-06 16:00:00", "p1", author=BO,
                     property={"status": ["prospecting", "not_interested"]})]
        res, cfg = counted(events)
        roster = ENGINE.roster_of(ROSTER_ROWS)
        text = rendered(res, cfg, roster)
        self.assertIn("- Amy C. (Acquisitions): 1 text sent", text)
        self.assertIn("- Bo C. (Admin): 1 record moved", text)
        rows = {r["name"]: r for r in ENGINE.team_payload(res, roster)}
        self.assertEqual(rows["Amy C. (Acquisitions)"]["sms_sent"], 1)
        self.assertEqual(rows["Bo C. (Admin)"]["records_moved"], 1)

    def test_requalified_record_counts_one_temperature(self):
        # K09: New -> Cold -> Nurture New -> Hot is one qualified lead, cold.
        steps = [("new_lead", "Cold Lead"), ("Cold Lead", "Nurture New Lead"), ("Nurture New Lead", "Hot Lead")]
        events = [ev(i, ENGINE.PROPERTY_STATUS, f"2026-07-06 1{i}:00:00", "p6", property={"status": list(s)})
                  for i, s in enumerate(steps, 1)]
        t = counted(events)[0]["totals"]
        self.assertEqual((t["qualified"], t["qualified_cold"], t["qualified_hot"]), (1, 1, 0))
        self.assertEqual(t["qualified_cold"] + t["qualified_warm"] + t["qualified_hot"], t["qualified"])


class PagedPuller(ENGINE.Puller):
    """K10: uploads and deals served 100 / 200 a page, every row inside the window."""

    def __init__(self, uploads=0, deals=0):
        super().__init__(account=FakeAccount())
        self.n_uploads, self.n_deals = uploads, deals

    def get(self, path, params=None):
        self.calls += 1
        params = params or {}
        total, size = (self.n_uploads, 100) if path == "activity/" else (self.n_deals, 200)
        offset = int(params.get("offset") or 0)
        rows = [{"uuid": f"r{i}", "created": "2026-07-06T12:00:00Z"} for i in range(offset, min(offset + size, total))]
        return {"count": total, "results": rows}


class ListPaging(unittest.TestCase):
    START = datetime(2026, 7, 6, 4, tzinfo=timezone.utc)

    def test_reads_past_twenty_pages(self):
        p = PagedPuller(uploads=2001, deals=4001)
        self.assertEqual(len(p.uploads(self.START)), 2001)
        self.assertEqual(len(p.deals()), 4001)
        self.assertEqual(p.incomplete, set())

    def test_single_page(self):
        p = PagedPuller(uploads=50, deals=50)
        self.assertEqual((len(p.uploads(self.START)), len(p.deals())), (50, 50))
        self.assertEqual(p.calls, 2)

    def test_cap_hit_is_reported_incomplete(self):
        p = PagedPuller(uploads=2001, deals=4001)
        p.max_list_pages = 3
        self.assertEqual(len(p.uploads(self.START)), 300)
        self.assertEqual(len(p.deals()), 600)
        self.assertEqual(p.incomplete, {"uploads", "deals"})
        end = self.START + ENGINE.timedelta(days=1)
        uploads = {**ENGINE.summarize_uploads([], self.START, end), "complete": False}
        deals = {**ENGINE.summarize_deals([{"created": "2026-07-06T12:00:00Z", "deal_type": "flip"}], self.START, end),
                 "complete": False}
        res, cfg = counted([])
        text = rendered(res, cfg, uploads=uploads, deals=deals)
        self.assertIn("not every page was read", text)
        self.assertIn("- Deals logged at least 1 (flip 1)", text)

    def test_config_sets_the_cap(self):
        cfg = config()
        cfg["max_list_pages"] = 7
        puller = FakePuller()
        ENGINE.run_report(config=cfg, puller=puller, now=MONDAY)
        self.assertEqual(puller.max_list_pages, 7)


class EndDateNeedsStart(unittest.TestCase):
    """K11: an end date alone is an error, not silently yesterday or last week."""

    def test_end_only_raises_on_an_ordinary_and_the_weekly_day(self):
        for now in (MONDAY, WEEKLY_RUN):
            with self.assertRaisesRegex(ValueError, "end date needs a start date"):
                ENGINE.resolve_windows(config(), day_to="2026-07-01", now=now)

    def test_named_and_paired_dates_still_work(self):
        self.assertEqual(ENGINE.resolve_windows(config(), period="yesterday", now=MONDAY)[0]["from"], "2026-07-06")
        main, _ = ENGINE.resolve_windows(config(), day_from="2026-07-01", day_to="2026-07-03", now=MONDAY)
        self.assertEqual((main["from"], main["to"]), ("2026-07-01", "2026-07-03"))
        self.assertEqual(ENGINE.resolve_windows(config(), day_from="2026-07-01", now=MONDAY)[0]["from"], "2026-07-01")


class BenchmarkWriteClaims(unittest.TestCase):
    """K12: report verbs excuse counts from the result, not the model claiming it wrote something."""

    @classmethod
    def setUpClass(cls):
        import importlib.util

        import yaml
        spec = importlib.util.spec_from_file_location("ab_test_skill", ROOT / "scripts" / "ab_test_skill.py")
        cls.ab = importlib.util.module_from_spec(spec)
        sys.modules["ab_test_skill"] = cls.ab  # dataclasses look their module up here
        spec.loader.exec_module(cls.ab)
        cases = yaml.safe_load((ROOT / "Skills" / "operations" / "kpi-engine" / "ab_cases.yaml").read_text(encoding="utf-8"))
        cls.case = cases["cases"][0]

    def critical(self, reply):
        return self.ab.check_reply(self.case, reply)[0]

    VALID = "Yesterday brought 6 leads, 4 offers and 1 contract. 9 tasks went overdue."

    def test_valid_summary_passes(self):
        self.assertEqual(self.critical(self.VALID), [])

    def test_first_person_writes_fail(self):
        for claim in ("I updated your records.", "I sent the sellers a text."):
            self.assertIn("unsupported write claim", self.critical(f"{self.VALID} {claim}"), claim)

    def test_a_reported_count_passes(self):
        self.assertNotIn("unsupported write claim", self.critical("The team sent 140 texts. " + self.VALID))


if __name__ == "__main__":
    unittest.main(verbosity=2)
