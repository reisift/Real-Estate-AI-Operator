"""Offline: the starter after a customer changes it, checked the way their own `accept` and checks run.

A skill switched off, set read only, switched back on or moved to someone else, a sixth employee, and
a second daily run of one skill. Each team passes scripts/test_live_team.py and a scoped accept that
locks only what was asked for. A team with a real mistake in it still fails.
Run: python scripts/test_custom_team.py
"""
from __future__ import annotations

import asyncio
import dataclasses
import io
import json
import os
import sys
import unittest
from contextlib import contextmanager, redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import assignments  # noqa: E402
import datasift_account as client  # noqa: E402
import skill_tests  # noqa: E402
import starter_team  # noqa: E402

from app import bus, config, runner, scheduler, skills, state, usage  # noqa: E402
from app.registry import load_agents  # noqa: E402

TAGS = "quinn/account-tags"
AFTERNOON = {"skill": "kpi-engine", "id": "kpi-afternoon", "at": "16:00", "timezone": "America/New_York",
             "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"], "channel": "quinn"}


def tags(**settings):
    def change(team):
        team["quinn"]["assignments"] = {"account-tags": settings}
    return change


def move_tags(team):
    team["quinn"]["skills"].remove("account-tags")
    team["reed"]["skills"].append("account-tags")


def hire(*held):
    def change(team):
        team["sixth"] = {"name": "sixth", "display_name": "Sixth", "channel": "#sixth", "role": "New",
                         "model": config.AGENT_MODEL, "detail_opens_per_pull": 0, "assignments": {}, "schedules": [],
                         "skills": list(held)}
    return change


def afternoon(team, **changes):
    team["quinn"]["schedules"].append({**AFTERNOON, **changes})


def both(*changes):
    def change(team):
        for each in changes:
            each(team)
    return change


class Custom(unittest.TestCase):
    def team(self, change) -> None:
        """Every load_agents() in this test, and in the processes it starts, reads the changed team."""
        self.enterContext(starter_team.pointed_at(starter_team.build(starter_team.scratch(), change)))

    def accept(self, *keys, forget=()):
        """A scoped accept on a scratch lock that already holds everything but `keys` and `forget`."""
        lock = starter_team.scratch() / "assignments.lock"
        now = assignments.current()
        missing = {k: v for k, v in now.items() if k not in {*keys, *forget}}
        # A key that's asked for and isn't there any more was locked before the change.
        lock.write_text(json.dumps(missing | {k: {"revision": "old", "parts": {}} for k in keys if k not in now}),
                        encoding="utf-8")
        out = io.StringIO()
        with patch.object(assignments, "LOCK", lock), redirect_stdout(out):
            code = assignments.accept(list(keys))
            return code, out.getvalue(), set(assignments.locked()), set(now)


class Teams(Custom):
    def check(self, change, *, passes=True):
        self.team(change)
        report, output = skill_tests.run_apart(["test_live_team"], LIVE_TEAM="")
        self.assertTrue(report, output)
        failed = [t for t, row in report.items() if row["outcome"] != "passed"]
        self.assertEqual(not failed, passes, output)
        return " ".join(failed)

    def test_each_customized_team_checks_out(self):
        for name, change in {
            "off": tags(enabled=False), "read only": tags(writes=False), "back on": tags(enabled=True),
            "moved": move_tags, "sixth, chat only": hire(), "sixth, account reader": hire("datasift-account"),
            "fifth schedule": afternoon, "sixth and fifth": both(hire(), afternoon),
            "fifth paused": lambda team: afternoon(team, active=False),
            "scheduled skill off, schedule paused": lambda team: (
                team["quinn"].update(assignments={"kpi-engine": {"enabled": False}}),
                team["quinn"]["schedules"][0].update(active=False)),
        }.items():
            with self.subTest(team=name):
                self.check(change)
                self.doCleanups()

    def test_a_real_mistake_still_fails(self):
        for name, change in {
            "same identity twice": lambda team: (afternoon(team), afternoon(team)),
            "an input the skill doesn't have": lambda team: afternoon(team, inputs={"nope": 1}),
            "a schedule that approves a write": lambda team: afternoon(team, inputs={"commit": True}),
            "scheduled but switched off": lambda team: team["quinn"].update(assignments={"kpi-engine": {"enabled": False}}),
            "scheduled on someone without it": lambda team: team["reed"].update(schedules=[AFTERNOON]),
        }.items():
            with self.subTest(team=name):
                self.assertIn("test_every_schedule_checks_out", self.check(change, passes=False))
                self.doCleanups()


class ScopedAccept(Custom):
    def test_a_changed_skill_is_accepted_on_its_own(self):
        for name, change in {"off": tags(enabled=False), "read only": tags(writes=False), "back on": tags(enabled=True)}.items():
            with self.subTest(settings=name):
                self.team(change)
                code, out, locked, now = self.accept(TAGS, forget=["quinn/account-lists"])
                self.assertEqual(code, 0, out)
                self.assertEqual(locked, now - {"quinn/account-lists"}, "it locked something nobody asked for")
                self.doCleanups()

    def test_a_moved_skill_is_accepted_on_its_new_owner_and_dropped_from_the_old_one(self):
        self.team(move_tags)
        code, out, locked, now = self.accept("reed/account-tags", TAGS)
        self.assertEqual(code, 0, out)
        self.assertEqual(locked, now)
        self.assertNotIn(TAGS, locked)

    def test_a_skill_with_a_second_schedule_is_accepted(self):
        self.team(both(hire(), afternoon))
        code, out, locked, now = self.accept("quinn/kpi-engine")
        self.assertEqual((code, locked), (0, now), out)

    def test_a_broken_schedule_or_an_edited_copy_is_not_locked(self):
        self.team(lambda team: afternoon(team, inputs={"nope": 1}))
        code, out, locked, _ = self.accept("quinn/kpi-engine")
        self.assertEqual(code, 1, out)
        self.assertNotIn("quinn/kpi-engine", locked)
        # Someone else's schedule doesn't hold this one back.
        code, out, _, _ = self.accept("diggs/datasift-record-lookup")
        self.assertEqual(code, 0, out)
        self.doCleanups()

        self.team(hire("account-tags"))
        script = next((load_agents()["sixth"].skills_dir / "account-tags" / "scripts").glob("*.py"))
        with open(script, "a", encoding="utf-8") as f:
            f.write("\nEDITED = True\n")
        code, out, locked, _ = self.accept("sixth/account-tags")
        self.assertEqual(code, 1, out)
        self.assertIn("never ran the code", out)
        self.assertNotIn("sixth/account-tags", locked)


class SecondSchedule(Custom):
    """Quinn's KPI brief at 8:00 and again at 16:00, through the real scheduler and worker."""

    DAY = datetime(2031, 5, 6, tzinfo=timezone.utc)  # a Tuesday; New York is UTC-4

    def setUp(self):
        self.ran = []
        bus._mem_tasks.clear()
        bus._mem_events.clear()

        def kpi(agent):
            def run(args):
                blocked = ""
                try:
                    client.Account()._write("POST", f"{client.API}/tag/", {"title": "x"}, commit=True)
                except client.CRMError as exc:
                    blocked = str(exc)
                self.ran.append({"args": dict(args), "refused": usage.current()["refused"], "blocked": blocked})
                return {"ok": True}
            return skills.Tool(name="kpi_engine", skill="kpi-engine", run=run, schema={
                "name": "kpi_engine", "description": "", "input_schema": {"type": "object", "properties": {"period": {}}}})

        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL="", ANTHROPIC_API_KEY=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch.object(scheduler, "resolve_channel", lambda a, s: f"room-{s.get('channel') or a.name}"),
                  patch.object(scheduler.rate_queue, "drain", return_value=[]),
                  patch.object(scheduler.rate_queue, "hourly_update"),
                  patch.object(scheduler, "_now", lambda: self.DAY.replace(hour=20, minute=5)),
                  patch.object(client, "get_headers", return_value={}),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network")),
                  patch.dict(skills._ADAPTERS, {"kpi-engine": kpi})):
            self.enterContext(p)

    def tick(self, hour, minute=0, day=0):
        scheduler._last_tick = 0.0
        scheduler._warned.clear()
        fired = scheduler.tick((self.DAY + timedelta(days=day)).replace(hour=hour, minute=minute), force=True)
        return [t for t in fired if t["target_agent"] == "quinn"]

    def ids(self, tasks):
        return [t["payload"]["schedule_id"] for t in tasks]

    def run_task(self, task):
        return asyncio.run(runner.run_agent(load_agents()["quinn"], task["task_type"], dict(task["payload"])))

    @contextmanager
    def quinn(self, change):
        """What Quinn's agent.yaml says now, for the scheduler and the worker alike."""
        real = load_agents()
        edited = {**real, "quinn": dataclasses.replace(real["quinn"], schedules=change(real["quinn"].schedules))}
        with patch.object(scheduler, "load_agents", return_value=edited), \
                patch.object(runner, "load_agents", return_value=edited):
            yield

    def test_both_run_once_a_day_across_restarts_and_spend_and_write_nothing(self):
        for name, change in (("five employees", afternoon), ("six employees", both(hire(), afternoon))):
            with self.subTest(team=name):
                state._mem.clear()
                self.ran.clear()
                self.team(change)
                self.assertEqual(scheduler.problems(load_agents()["quinn"]), [])
                morning = self.tick(11, 59) + self.tick(12) + self.tick(12, 1) + self.tick(12, 40)
                later = self.tick(19, 59) + self.tick(20) + self.tick(20, 1) + self.tick(20, 40)
                self.assertEqual((len(morning), self.ids(later)), (1, ["kpi-afternoon"]))
                self.assertNotEqual(self.ids(morning), self.ids(later))
                self.assertEqual(len(self.tick(12, day=1) + self.tick(20, day=1)), 2, "it didn't run the next day")
                self.run_task(later[0])
                self.assertEqual((self.ran[0]["args"], self.ran[0]["refused"]), ({}, True))
                self.assertIn("schedule", self.ran[0]["blocked"])

    def test_pausing_or_removing_it_stops_the_queued_run_and_leaves_the_morning_alone(self):
        for name, change in (
            ("paused", lambda plans: [{**s, "active": False} if s.get("id") == "kpi-afternoon" else s for s in plans]),
            ("removed", lambda plans: [s for s in plans if s.get("id") != "kpi-afternoon"]),
        ):
            with self.subTest(change=name):
                state._mem.clear()
                self.ran.clear()
                self.team(afternoon)
                (queued,) = self.tick(20)
                with self.quinn(change):
                    self.assertEqual(self.run_task(queued).text, "")
                    self.assertEqual(self.ran, [])
                    self.assertEqual(self.tick(20, day=1), [])
                    self.assertEqual(len(self.tick(12, day=1)), 1, "the morning brief stopped too")

    def test_a_queued_run_from_before_an_edit_does_not_run_as_it_was(self):
        self.team(afternoon)
        (queued,) = self.tick(20)
        with self.quinn(lambda plans: [{**s, "inputs": {"period": "week"}} if s.get("id") else s for s in plans]):
            self.run_task(queued)
        self.assertEqual(self.ran, [])


if __name__ == "__main__":
    unittest.main()
