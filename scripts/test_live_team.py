"""Offline: your team as it is in agents/ right now, whoever is on it and whatever they hold.

Nothing here names an employee or expects one to keep a skill. A skill that's switched off has no
tool and stops the work already queued for it, a read-only one changes nothing, an employee without
the account reader is refused, and every schedule checks out and fires once by its own settings.
Whether a skill's script works is that skill's own tests, on scripts/starter_team.py.

LIVE_TEAM=quinn,roma limits it to those employees. scripts/assignments.py accept sets it.
Run: python scripts/test_live_team.py
"""
from __future__ import annotations

import dataclasses
import json
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import datasift_account as client  # noqa: E402

from app import (batch, bus, channels, config, datasets, hello, jobs, objectives, registry, runner,  # noqa: E402
                 scheduler, skills, state)
from app.registry import load_agents  # noqa: E402
from test_objectives import check_private_reads  # noqa: E402

MONDAY = datetime(2031, 5, 5).date()  # far from today, so a real day's claim is never touched


def account_tool(agent):
    """The employee's shared account reader. None for a chat-only or specialist-only one, or when it's off."""
    return next((t for t in skills.tools_for(agent) if t.name == "datasift_account"), None)


def switched(agent, skill, **settings):
    return dataclasses.replace(agent, assignments_valid=True, assignments={**agent.assignments, skill: settings})


class Offline(unittest.TestCase):
    def setUp(self):
        self.agents = load_agents()
        named = [n for n in os.environ.get("LIVE_TEAM", "").split(",") if n]
        self.mine = {n: a for n, a in self.agents.items() if not named or n in named}
        self.assertTrue(self.mine, "no employee to check")
        bus._mem_tasks.clear()
        bus._mem_events.clear()
        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL="", ANTHROPIC_API_KEY=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch("dotenv.load_dotenv", return_value=False),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))):
            self.enterContext(p)

    def held(self):
        """Every (employee, skill) installed here."""
        return [(a, s) for a in self.mine.values() for s in a.installed_skills()]


class Access(Offline):
    def test_an_employee_without_the_shared_reader_is_refused_account_data(self):
        without = [a for a in self.mine.values() if account_tool(a) is None]
        # A stand-in too, so this always runs something.
        without.append(dataclasses.replace(next(iter(self.mine.values())), skills_path=ROOT / "templates" / "none"))
        with patch.object(client.Account, "_call") as wire:
            for agent in without:
                with self.subTest(employee=agent.name):
                    self.assertNotIn("datasift-account", skills.active_skills(agent))
                    out = jobs.run_skill_job(agent, {"tool": "datasift_account", "skill": "datasift-account",
                                                     "args": {"action": "lists"}})
                    self.assertFalse(out["ok"])
                    self.assertIn("no longer has that skill", out["error"])
                    read = datasets.branch(agent, {"source": "lists", "args": {}}, "Read the account.")
                    self.assertFalse(datasets.read(agent, read["payload"])[0]["ok"])
            wire.assert_not_called()

    def test_every_employee_with_the_reader_can_read_and_preview_but_cannot_commit(self):
        with patch.object(client.Account, "_call", return_value={"count": 3}) as wire:
            for agent in self.mine.values():
                tool = account_tool(agent)
                if tool is None:  # refused in the test above
                    continue
                self.assertNotIn("commit", tool.schema["input_schema"]["properties"])
                self.assertTrue(tool.run({"action": "lists"})["ok"])
                self.assertFalse(tool.run({"action": "create-filter-folder", "args": {"title": "Review"}})["result"]["commit"])
                wire.reset_mock()
                for args in ({"action": "add-note", "commit": True}, {"action": "change-status", "confirm": "old-code"},
                             {"action": "create-filter-folder", "args": '{"title":"Review","commit":true}'},
                             {"action": "map-detail", "args": {"property_id": "3", "detail_opens_per_pull": 999999}}):
                    with self.subTest(employee=agent.name, action=args["action"]):
                        self.assertFalse(tool.run(args)["ok"])
                wire.assert_not_called()

    def test_skills_that_change_the_account_stay_on_the_operators_turn(self):
        for agent in self.mine.values():
            for tool in skills.tools_for(agent):
                if jobs.preview_write_tool(tool):
                    with self.subTest(employee=agent.name, tool=tool.name):
                        self.assertFalse(jobs.is_background_tool(tool, {"action": "create", "commit": True}))
                        with self.assertRaisesRegex(ValueError, "direct approval"):
                            jobs.scoped_args(tool, {"action": "create", "title": "Review", "commit": True}, delegated=True)

    def test_private_reads_are_limited_for_every_employee(self):
        for agent in self.mine.values():
            with self.subTest(employee=agent.name):
                check_private_reads(self, agent)

    def test_every_employee_is_introduced_addressed_and_can_be_consulted(self):
        registry.forget()
        self.addCleanup(registry.forget)
        room = channels.Room("team", "general", channels.team_members())
        self.assertEqual(sorted(hello.order_for(room.members)), sorted(self.agents))
        for agent in self.mine.values():
            with self.subTest(employee=agent.name):
                self.assertEqual(channels.named_members(room, f"{agent.name}, how are our leads?"), [agent.name])
                other = next((a for n, a in self.agents.items() if n != agent.name), None)
                if other is None:
                    continue
                said = f"{other.name}, ask {agent.name} for advice on a cold lead. What would they check first?"
                self.assertEqual(objectives.consulted(said, other.name), [agent.name])
                sink: list[dict] = []
                tool = skills.delegate_tool(other, sink)
                args = {"teammate": agent.name, "request": "What would you check?", "inputs": {},
                        "tool": "analysis", "expected": "One check."}
                self.assertEqual(runner._permission(tool, args, {"operator_id": "op"}, said, ""), "")
                self.assertTrue(runner._permission(tool, {**args, "tool": "read_objective"}, {"operator_id": "op"},
                                                   said, ""))
                self.assertTrue(tool.run(args)["ok"])
                self.assertEqual([(j["target_agent"], j["task_type"]) for j in sink], [(agent.name, "specialist")])


class Settings(Offline):
    def test_a_switched_off_skill_has_no_tool_and_stops_its_queued_work(self):
        """Each one that's off now, and what would happen to every other if it were switched off."""
        for agent, skill in self.held():
            off = switched(agent, skill, enabled=False) if agent.assigned(skill) else agent
            on = switched(agent, skill)
            tool = next((t for t in skills.tools_for(on) if t.skill == skill), None)
            with self.subTest(employee=agent.name, skill=skill):
                self.assertIsNotNone(tool, "it has no tool even when it's on (routing or adapter)")
                self.assertNotIn(skill, skills.active_skills(off))
                self.assertFalse([t for t in skills.tools_for(off) if t.skill == skill])
                queued = {"tool": tool.name, "skill": skill, "args": {}, "skill_revision": skills.revision(on, skill)}
                self.assertIn("no longer has that skill", jobs.run_skill_job(off, queued)["error"])
                with patch.object(registry, "load_agents", return_value={agent.name: off}):
                    self.assertFalse(batch._still_assigned(agent.name, skill))
                # A write the operator approved while it was on.
                sent = Mock(side_effect=AssertionError("a switched-off skill ran"))
                with patch.object(runner, "load_agents", return_value={agent.name: off}), \
                        patch.object(jobs, "retire_write"), patch.object(jobs, "approved_entry", return_value={
                            "status": "previewed", "revision": queued["skill_revision"]}):
                    out, failed = runner._run_commit(dataclasses.replace(tool, run=sent), {"action": "create", "commit": True},
                                                     {"operator_id": "op", "text": "yes"}, agent=on)
                self.assertTrue(failed)
                self.assertIn("no longer has that skill", json.loads(out)["error"])
                sent.assert_not_called()

    def test_a_read_only_skill_changes_nothing(self):
        """Each one set to writes: false now, and what would happen to every other write skill."""
        with patch.object(client.Account, "_call") as wire:
            for agent, skill in self.held():
                reader = agent if not agent.may_write(skill) else switched(agent, skill, writes=False)
                tool = next((t for t in skills.tools_for(reader) if t.skill == skill), None)
                if tool is None or not (jobs.preview_write_tool(tool) or tool.name == "datasift_account"):
                    continue
                with self.subTest(employee=agent.name, skill=skill):
                    out = tool.run({"action": "create", "title": "Review", "commit": True})
                    self.assertFalse(out["ok"])
                    self.assertIn("can't make changes", out["error"])
            wire.assert_not_called()

    def test_paid_opens_stay_under_the_employees_own_limit(self):
        for agent, skill in self.held():
            self.assertLessEqual(agent.opens_for(skill), agent.detail_opens_per_pull, f"{agent.name}/{skill}")


class Schedules(Offline):
    def setUp(self):
        super().setUp()
        self.live = {}
        for p in (patch.object(scheduler, "resolve_channel", lambda a, s: f"room-{s.get('channel') or a.name}"),
                  patch.object(scheduler, "load_agents", side_effect=lambda: dict(self.live)),
                  patch.object(scheduler.rate_queue, "drain", return_value=[]),
                  patch.object(scheduler.rate_queue, "hourly_update")):
            self.enterContext(p)

    def planned(self):
        return [(a, s) for a in self.mine.values() for s in a.schedules]

    def due(self, schedule) -> datetime:
        """The first minute this schedule should run, from its own days, time and timezone."""
        day = next(d for d in (MONDAY + timedelta(days=n) for n in range(7))
                   if scheduler._DAYS[d.weekday()] in scheduler._days(schedule))
        hour, minute = (int(x) for x in str(schedule.get("at") or "09:00").split(":"))
        local = datetime(day.year, day.month, day.day, hour, minute, tzinfo=ZoneInfo(
            schedule.get("timezone") or scheduler.DEFAULT_TZ))
        return local.astimezone(timezone.utc)

    def tick(self, agent, when) -> list[dict]:
        self.live = {agent.name: agent}
        scheduler._last_tick = 0.0
        scheduler._warned.clear()  # a restart forgets everything but the claims in kv_state
        return scheduler.tick(when, force=True)

    def test_every_schedule_checks_out(self):
        for agent in self.mine.values():
            with self.subTest(employee=agent.name):
                self.assertEqual(scheduler.problems(agent), [])

    def test_each_schedule_fires_once_a_run_and_not_when_paused_or_removed(self):
        for agent, schedule in self.planned():
            sid, when = scheduler.schedule_id(agent, schedule), self.due(schedule)
            with self.subTest(employee=agent.name, schedule=sid):
                state._mem.clear()

                def mine(who, at, sid=sid):
                    return [t for t in self.tick(who, at) if t["payload"]["schedule_id"] == sid]

                # A skill that's off is never due, so it's checked as not firing.
                on = schedule.get("active") is not False and agent.assigned(schedule["skill"])
                self.assertEqual(mine(agent, when - timedelta(minutes=1)), [], "it ran early")
                fired = mine(agent, when) + mine(agent, when + timedelta(minutes=1)) + mine(agent, when + timedelta(minutes=30))
                self.assertEqual(len(fired), int(on))
                if not on:
                    continue
                queued = fired[0]["payload"]
                self.assertEqual((queued["skill"], queued["inputs"]), (schedule["skill"], schedule.get("inputs") or {}))
                self.assertFalse(scheduler._NO_GRANTS & set(queued["inputs"]))
                self.assertEqual(scheduler.superseded(agent, queued), "")
                rest = [s for s in agent.schedules if s is not schedule]
                # Named here, so taking a neighbour away can't change which schedule this is.
                paused = dataclasses.replace(agent, schedules=[*rest, {**schedule, "id": sid, "active": False}])
                gone = dataclasses.replace(agent, schedules=[{**s, "id": scheduler.schedule_id(agent, s)} for s in rest])
                self.assertEqual(scheduler.superseded(paused, queued), "paused")
                self.assertEqual(scheduler.superseded(gone, queued), "removed")
                state._mem.clear()
                self.assertEqual(mine(paused, when) + mine(gone, when), [])


if __name__ == "__main__":
    unittest.main()
