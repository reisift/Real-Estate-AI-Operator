"""Offline: per-agent assignments, revocation, version binding, schedule identity and inputs.

Two agents share one skill definition with different access; switching a skill off counts on the
next call; an approval, queued job or batch made on an older version pauses; a change to a shared
client names exactly the assignments it touched; two daily runs of one skill each fire once.
Run: python scripts/test_assignments.py
"""
from __future__ import annotations

import dataclasses
import json
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import assignments  # noqa: E402

from app import batch, fingerprint, jobs, registry, runner, scheduler, skills  # noqa: E402
from app.registry import load_agents  # noqa: E402
import starter_team  # noqa: E402

OPERATOR = {"operator_id": "op-1", "conversation_id": "c-1", "channel_id": "room", "text": "yes"}


def _scratch(test) -> Path:
    (ROOT / ".cache").mkdir(exist_ok=True)
    return Path(test.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache")))


def setUpModule():
    starter_team.use()


class FakeAdapter:
    """Stands in for a real adapter: records what it was built with and what it was asked."""

    def __init__(self, skill: str, tool: str, schema: dict | None = None):
        self.skill, self.tool, self.calls, self.built = skill, tool, [], []
        self.schema = schema or {"type": "object", "properties": {"action": {}, "commit": {}}, "required": ["action"]}

    def __call__(self, agent):
        self.built.append(agent.detail_opens_per_pull)

        def run(args):
            self.calls.append(dict(args))
            return {"ok": True, "args": dict(args)}

        return skills.Tool(name=self.tool, skill=self.skill,
                           schema={"name": self.tool, "description": "", "input_schema": self.schema}, run=run)


class RegistryDefaults(unittest.TestCase):
    def test_an_agent_without_a_paid_setting_opens_nothing(self):
        folder = _scratch(self) / "newbie"
        folder.mkdir()
        (folder / "agent.yaml").write_text("name: newbie\nmodel: claude-sonnet-5-5\n", encoding="utf-8")
        agent = registry._load_one(folder)
        self.assertEqual(agent.detail_opens_per_pull, 0)
        self.assertEqual(agent.opens_for("anything"), 0)

    def test_malformed_assignment_is_switched_off_not_widened(self):
        got = registry._assignments("roma", {"datasift-account": {"writes": "yes", "paid_opens_per_pull": 50}})
        self.assertEqual(got["datasift-account"], {"enabled": False, "writes": False, "paid_opens_per_pull": 0})

    def test_assignment_ceiling_never_exceeds_the_agent(self):
        roma = load_agents()["roma"]
        agent = dataclasses.replace(roma, detail_opens_per_pull=10,
                                    assignments={"underwrite": {"paid_opens_per_pull": 500}})
        self.assertEqual(agent.opens_for("underwrite"), 10)


class SharedDefinition(unittest.TestCase):
    """Roma and a read-only copy of Roma hold the same installed datasift-account skill."""

    def setUp(self):
        roma = load_agents()["roma"]
        self.full = dataclasses.replace(roma, assignments={})
        self.reader = dataclasses.replace(roma, name="reader", assignments={
            "datasift-account": {"writes": False, "paid_opens_per_pull": 0, "note": "reads only"}})
        self.fake = FakeAdapter("datasift-account", "datasift_account")
        self.enterContext(patch.dict(skills._ADAPTERS, {"datasift-account": self.fake}))

    def tool(self, agent):
        return next(t for t in skills.tools_for(agent) if t.skill == "datasift-account")

    def test_same_definition_different_access(self):
        self.tool(self.full).run({"action": "create-tag", "commit": True})
        self.assertEqual(self.fake.calls[-1]["commit"], True)
        refused = self.tool(self.reader).run({"action": "create-tag", "commit": True})
        self.assertFalse(refused["ok"])
        self.assertIn("can't make changes", refused["error"])
        self.assertEqual(len(self.fake.calls), 1, "the read-only assignment reached the adapter")
        self.assertTrue(self.tool(self.reader).run({"action": "tags"})["ok"])
        self.assertEqual(self.fake.built, [self.full.detail_opens_per_pull, 0, 0])

    def test_granted_write_is_held_back_not_refused(self):
        fake = FakeAdapter("underwrite", "underwrite", {"type": "object", "properties": {"address": {}}})
        reader = dataclasses.replace(self.reader, assignments={"underwrite": {"writes": False}})
        with patch.dict(skills._ADAPTERS, {"underwrite": fake}):
            tool = next(t for t in skills.tools_for(reader) if t.skill == "underwrite")
            out = tool.run({"address": "1 Main St", "post": True})
        self.assertIs(fake.calls[-1]["post"], False)
        self.assertIn("nothing was posted", out["not_posted"])

    def test_revision_differs_per_assignment(self):
        self.assertNotEqual(skills.revision(self.full, "datasift-account"),
                            skills.revision(self.reader, "datasift-account"))


class Revocation(unittest.TestCase):
    def setUp(self):
        self.roma = load_agents()["roma"]
        self.off = dataclasses.replace(self.roma, assignments={"rehab-estimator": {"enabled": False}})

    def test_switched_off_skill_leaves_the_toolset(self):
        self.assertIn("rehab-estimator", skills.active_skills(self.roma))
        self.assertNotIn("rehab-estimator", skills.active_skills(self.off))
        self.assertFalse(any(t.skill == "rehab-estimator" for t in skills.tools_for(self.off)))

    def test_revocation_counts_on_the_next_commit_and_batch_step(self):
        tool = next(t for t in skills.tools_for(self.roma) if t.skill == "rehab-estimator")
        with patch.object(runner, "load_agents", return_value={"roma": self.off}):
            self.assertFalse(runner._still_assigned(self.roma, tool))
        with patch.object(registry, "load_agents", return_value={"roma": self.off}):
            self.assertFalse(batch._still_assigned("roma", "rehab-estimator"))

    def test_revoked_queued_job_does_not_run(self):
        out = jobs.run_skill_job(self.off, {"tool": "rehab_estimator", "skill": "rehab-estimator", "args": {}})
        self.assertFalse(out["ok"])


class VersionBinding(unittest.TestCase):
    def setUp(self):
        self.roma = load_agents()["roma"]

    def test_queued_job_on_an_older_version_pauses(self):
        out = jobs.run_skill_job(self.roma, {"tool": "datasift_account", "skill": "datasift-account",
                                             "skill_revision": "0000000000000000", "args": {"action": "tags"}})
        self.assertTrue(out.get("paused"))
        self.assertIn("Nothing ran", out["error"])

    def test_batch_step_after_a_change_stops(self):
        activity = next(iter(batch.ACTIVITIES.values()))
        record = {"agent": "roma", "revision": "old", "args": {}, "selection": []}
        with patch.object(batch, "_still_assigned", return_value=True), \
                patch.object(batch, "_revision", return_value="new"):
            self.assertIn("changed after you approved", batch._preflight(record, activity, frozen=True))
        with patch.object(batch, "_still_assigned", return_value=True), \
                patch.object(batch, "_revision", return_value="old"):
            self.assertNotIn("changed after", batch._preflight(record, dataclasses.replace(activity, allowance=None),
                                                                frozen=True))

    def test_stale_approval_after_a_settings_change_sends_nothing(self):
        fake = FakeAdapter("datasift-account", "datasift_account")
        with patch.dict(skills._ADAPTERS, {"datasift-account": fake}):
            tool = next(t for t in skills.tools_for(self.roma) if t.skill == "datasift-account")
            args = {"action": "create-tag", "title": "Probate"}
            changed = dataclasses.replace(self.roma, assignments={"datasift-account": {"note": "edited"}})
            approve = {**OPERATOR, "text": "yes go ahead", "message_id": "m-2"}
            with patch.object(runner, "load_agents", return_value={"roma": changed}), \
                    patch.object(jobs, "approved_entry", return_value={
                        "status": "previewed", "revision": skills.revision(self.roma, tool.skill)}), \
                    patch.object(jobs, "retire_write"):
                out, is_error = runner._run_commit(tool, {**args, "commit": True}, approve, agent=self.roma)
        self.assertTrue(is_error)
        self.assertIn("changed after the operator approved", json.loads(out)["error"])
        self.assertFalse(any(c.get("commit") for c in fake.calls), "the stale approval reached the adapter")


class Fingerprint(unittest.TestCase):
    def test_a_client_change_names_exactly_the_assignments_that_import_it(self):
        tmp = _scratch(self) / "clients"
        shutil.copytree(ROOT / "clients", tmp, ignore=shutil.ignore_patterns("__pycache__"))
        before = assignments.current()
        with open(tmp / "deal_packet.py", "a", encoding="utf-8") as f:
            f.write("\n# changed\n")
        with patch.object(fingerprint, "CLIENTS", tmp):
            after = assignments.current()
        touched = assignments.changes(after, before)
        users = {k for k, v in before.items() if "client:deal_packet" in v["parts"]}
        self.assertTrue(users, "no assignment imports deal_packet")
        self.assertEqual(set(touched), users)
        for name, parts in touched.items():
            # A skill that also runs another touched skill as a step names that step too, and nothing else.
            agent = name.split("/")[0]
            steps = {p for p in parts if p != "client:deal_packet"}
            self.assertIn("client:deal_packet", parts)
            self.assertLessEqual(steps, {"step:" + k.split("/")[1] for k in touched if k.startswith(agent + "/")})

    def test_an_installed_resource_change_is_noticed(self):
        roma = load_agents()["roma"]
        tmp = _scratch(self)
        shutil.copytree(roma.skills_dir / "rehab-estimator", tmp / "rehab-estimator")
        agent = dataclasses.replace(roma, skills_path=tmp)
        first = fingerprint.revision(agent, "rehab-estimator")
        (tmp / "rehab-estimator" / "SKILL.md").write_text("changed", encoding="utf-8")
        self.assertNotEqual(first, fingerprint.revision(agent, "rehab-estimator"))
        self.assertEqual(fingerprint.parts(agent, "rehab-estimator")["installed"],
                         fingerprint.tree(tmp / "rehab-estimator"))

    def test_files_are_hashed_in_the_same_order_on_windows_and_linux(self):
        names = ["SKILL.md", "ab_cases.yaml", "references/B.md", "references/a.md", "scripts/run.py", "skill.yaml"]
        expected = ["ab_cases.yaml", "references/a.md", "references/B.md", "scripts/run.py", "SKILL.md", "skill.yaml"]
        for system in (PurePosixPath, PureWindowsPath):
            paths = [system("skill", n) for n in names]
            got = sorted(paths, key=fingerprint.file_order(system("skill")))
            self.assertEqual([p.relative_to("skill").as_posix() for p in got], expected, system.__name__)

    def test_playbook_steps_are_part_of_the_parent(self):
        folder = next((ROOT / "Skills").glob("*/underwrite"))
        self.assertEqual(fingerprint.steps(folder), ["real-estate-comping", "rehab-estimator"])


class Schedules(unittest.TestCase):
    def setUp(self):
        self.roma = load_agents()["roma"]

    def agent(self, *schedules):
        return dataclasses.replace(self.roma, schedules=list(schedules))

    def test_a_lone_schedule_keeps_its_existing_claim_key(self):
        live = self.roma.schedules[0]
        self.assertEqual(scheduler.schedule_id(self.roma, live), live["skill"])

    def test_two_runs_of_one_skill_have_their_own_identity(self):
        a = {"skill": "lead-management-kpi-qa", "at": "08:54"}
        b = {"skill": "lead-management-kpi-qa", "at": "16:00"}
        agent = self.agent(a, b)
        self.assertEqual({scheduler.schedule_id(agent, a), scheduler.schedule_id(agent, b)},
                         {"lead-management-kpi-qa@08:54", "lead-management-kpi-qa@16:00"})
        self.assertEqual(scheduler.problems(agent), [])
        self.assertTrue(any("same identity" in p for p in scheduler.problems(self.agent(a, dict(a)))))

    def test_each_fires_once_across_a_restart(self):
        a = {"skill": "lead-management-kpi-qa", "at": "08:54", "channel": "roma"}
        b = {"skill": "lead-management-kpi-qa", "at": "16:00", "channel": "roma"}
        agent = self.agent(a, b)
        fired = []

        def enqueue(agent, schedule, **_):
            fired.append(scheduler.schedule_id(agent, schedule))
            return {"id": len(fired)}

        # One day far from today, so a real claim is never touched.
        day = "2031-03-04"
        with patch.object(scheduler, "load_agents", return_value={"roma": agent}), \
                patch.object(scheduler, "resolve_channel", return_value="123"), \
                patch.object(scheduler, "enqueue", side_effect=enqueue), \
                patch.object(scheduler.rate_queue, "drain", return_value=[]), \
                patch.object(scheduler.rate_queue, "hourly_update"):
            for hour, minute in ((13, 55), (14, 30), (21, 1), (21, 30)):  # 08:55, 09:30, 16:01, 16:30 New York
                scheduler._last_tick = 0.0
                scheduler._warned.clear()  # a restart forgets everything but the claims in kv_state
                scheduler.tick(datetime.fromisoformat(f"{day}T{hour:02d}:{minute:02d}:00").replace(tzinfo=timezone.utc),
                               force=True)
        self.assertEqual(fired, ["lead-management-kpi-qa@08:54", "lead-management-kpi-qa@16:00"])

    def test_inputs_are_checked_against_the_tool(self):
        rehab = {"skill": "rehab-estimator", "at": "07:00"}
        problems = scheduler.problems(self.agent(rehab))
        self.assertTrue(any("needs address" in p for p in problems), problems)
        bad = scheduler.problems(self.agent({**rehab, "inputs": {"address": "1 Main", "commit": True, "nope": 1}}))
        self.assertTrue(any("can't grant commit" in p for p in bad), bad)
        self.assertTrue(any("no input(s) nope" in p for p in bad), bad)
        wrong = scheduler.problems(self.agent({"skill": "lead-management-kpi-qa", "at": "25:00",
                                               "timezone": "Mars/Base", "days": ["funday"], "channel": ""}))
        for words in ("HH:MM", "timezone", "day(s)", "channel is empty"):
            self.assertTrue(any(words in p for p in wrong), (words, wrong))

    def test_a_schedule_for_an_unassigned_skill_is_invalid(self):
        off = dataclasses.replace(self.roma, assignments={"lm-hygiene-audit": {"enabled": False}})
        self.assertTrue(any("doesn't hold" in p for p in scheduler.problems(off)))

    def test_inactive_schedule_never_fires(self):
        agent = self.agent({"skill": "lead-management-kpi-qa", "at": "08:54", "active": False})
        with patch.object(scheduler, "load_agents", return_value={"roma": agent}), \
                patch.object(scheduler, "enqueue", side_effect=AssertionError("fired")), \
                patch.object(scheduler.rate_queue, "drain", return_value=[]), \
                patch.object(scheduler.rate_queue, "hourly_update"):
            scheduler._last_tick = 0.0
            scheduler.tick(datetime(2031, 3, 5, 13, 55, tzinfo=timezone.utc), force=True)

    def test_scheduled_run_passes_its_inputs_and_refuses_grants(self):
        seen = []
        with patch.object(skills, "run_tool", side_effect=lambda tool, args, att=None: (seen.append(args), ("{}", True))[1]), \
                patch.object(runner.config, "ANTHROPIC_API_KEY", ""):
            runner._scheduled_skill(self.roma, {"skill": "lead-management-kpi-qa", "inputs": {}})
            refused = runner._scheduled_skill(self.roma, {"skill": "lead-management-kpi-qa", "inputs": {"commit": True}})
        self.assertEqual(seen, [{}])
        self.assertIn("Nothing ran", refused.text)


if __name__ == "__main__":
    unittest.main()
