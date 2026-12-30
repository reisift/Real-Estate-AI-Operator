"""Offline: schedule setup and the key check work for any team and any skill. Employees and the skill come
from templates/.

Run: python scripts/test_setup_schedules.py
"""
from __future__ import annotations

import contextlib
import importlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

ROOT = Path(__file__).resolve().parents[1]
for _path in (ROOT, ROOT / "clients", Path(__file__).resolve().parent):
    if str(_path) not in sys.path:
        sys.path.insert(0, str(_path))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import assignments  # noqa: E402
import catalog_doctor  # noqa: E402
import setup_schedules  # noqa: E402
import starter_team  # noqa: E402

from app import config, fingerprint, registry  # noqa: E402

SKILL = "example-tag-report"
REAL_ACCEPT = setup_schedules._accept
BOTH = ("--timezone", "America/Chicago", "--daily", "--other")


def hire(folder: Path, name: str, shown: str, **settings) -> Path:
    home = folder / name
    home.mkdir(parents=True)
    data = yaml.safe_load((ROOT / "templates" / "agent" / "agent.yaml").read_text(encoding="utf-8"))
    data.update(name=name, display_name=shown, channel=f"#{name}", role=f"{shown} specialist",
                job_for_operator=f"Handles {name} work.", introduction=f"I'm {shown}.", **settings)
    (home / "agent.yaml").write_text(yaml.safe_dump(data, sort_keys=False), encoding="utf-8")
    persona = (ROOT / "templates" / "agent" / "CLAUDE.md").read_text(encoding="utf-8")
    (home / "CLAUDE.md").write_text(persona.replace("Example", shown), encoding="utf-8")
    return home


def custom_skill(folder: Path, **settings) -> Path:
    """The template skill as it looks once routed."""
    shutil.copytree(ROOT / "templates" / "skill", folder)
    runbook = folder / "SKILL.md"
    text = runbook.read_text(encoding="utf-8")
    route = "model:\n  primary: anthropic:claude-sonnet-5-5\n  fallback: anthropic:claude-sonnet-5-5\n---"
    runbook.write_text(text.replace("\n---", "\n" + route, 1), encoding="utf-8")
    (folder / "config.json").write_text(json.dumps(settings or {"timezone": "America/New_York"}, indent=2),
                                        encoding="utf-8")
    return folder


class Schedules(unittest.TestCase):
    def setUp(self):
        (ROOT / ".cache").mkdir(exist_ok=True)
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache", ignore_cleanup_errors=True)))
        self.folder = self.base / "agents"
        hire(self.folder, "sage", "Sage")
        hire(self.folder, "maple", "Maple", detail_opens_per_pull=25)
        self.enterContext(starter_team.pointed_at(self.folder))
        self.prepare()

    def give(self, name: str, **settings) -> Path:
        return custom_skill(self.folder / name / ".claude" / "skills" / SKILL, **settings)

    def change(self, name: str, **settings) -> None:
        path = self.folder / name / "agent.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        path.write_text(yaml.safe_dump({**data, **settings}, sort_keys=False), encoding="utf-8")

    def prepare(self):
        self.source = custom_skill(self.base / "Skills" / "operations" / SKILL,
                                   timezone="America/New_York", window={"report_tz": "America/New_York"}, keep=3)
        for name in ("maple", "sage"):
            shutil.copytree(self.source, self.copy(name).parent)
        self.change("maple", assignments={SKILL: {"writes": False}}, schedules=[
            {"skill": SKILL, "at": "08:00", "timezone": "America/New_York", "channel": "maple"}])
        self.change("sage", schedules=[{"skill": SKILL, "id": "weekly", "at": "15:00", "days": ["fri"],
                                        "active": False}])
        self.installed, self.accepted, self.passes = [], [], True
        self.enterContext(patch.multiple(setup_schedules, REPO=self.base, _install=self.install,
                                         _accept=self.accept, _changed=self.changed,
                                         _behind=lambda keys: []))
        self.locked = self.now()

    def copy(self, name):
        return self.folder / name / ".claude" / "skills" / SKILL / "config.json"

    def now(self):
        return {f"{n}/{SKILL}": self.copy(n).read_text(encoding="utf-8") for n in ("maple", "sage")}

    def install(self, skill, name):
        self.installed.append(f"{name}/{skill}")
        shutil.rmtree(self.copy(name).parent)
        shutil.copytree(self.source, self.copy(name).parent)
        return True

    def changed(self):
        return {k for k, v in self.now().items() if v != self.locked[k]} | {"maple/unrelated"}

    def accept(self, keys):
        self.accepted.append(keys)
        if self.passes:
            self.locked.update({k: self.now()[k] for k in keys})
        return self.passes

    def run_it(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = setup_schedules.main(list(args))
        return code, out.getvalue()

    def test_daily_and_weekly_are_listed_apart(self):
        code, out = self.run_it()
        self.assertEqual(code, 0)
        self.assertLess(out.index(f"maple/{SKILL}"), out.index("Weekly"))
        self.assertLess(out.index("Weekly"), out.index("sage/weekly"))

    def test_one_skill_has_one_data_zone(self):
        code, out = self.run_it("--timezone", "America/Chicago", "--daily")
        self.assertEqual(code, 1)
        self.assertIn("sage/weekly", out)
        self.assertEqual(self.installed, [])

    def test_setup_moves_schedules_data_and_only_changed_assignments(self):
        before = {n: registry.load_agents()[n] for n in ("maple", "sage")}
        code, out = self.run_it("--timezone", "America/Chicago", "--daily", "--other", "--at", f"maple/{SKILL}=7:30")
        self.assertEqual(code, 0, out)
        self.assertIn("restart", out)
        after = registry.load_agents()
        self.assertEqual(after["maple"].schedules[0],
                         {"skill": SKILL, "at": "07:30", "timezone": "America/Chicago", "channel": "maple"})
        self.assertEqual(after["sage"].schedules[0]["timezone"], "America/Chicago")
        self.assertIs(after["sage"].schedules[0]["active"], False)
        for name, agent in before.items():
            self.assertEqual((after[name].assignments, after[name].detail_opens_per_pull),
                             (agent.assignments, agent.detail_opens_per_pull))
        self.assertEqual(json.loads(self.copy("sage").read_text(encoding="utf-8")),
                         {"timezone": "America/Chicago", "window": {"report_tz": "America/Chicago"}, "keep": 3})
        self.assertEqual(self.accepted, [[f"maple/{SKILL}", f"sage/{SKILL}"]])
        self.assertIn("Nothing changed", self.run_it("--timezone", "America/Chicago", "--daily", "--other")[1])

    def test_a_new_time_alone_reinstalls_nothing(self):
        self.assertEqual(self.run_it("--at", "sage/weekly=16:15")[0], 0)
        self.assertEqual(registry.load_agents()["sage"].schedules[0]["at"], "16:15")
        self.assertEqual((self.installed, self.accepted), ([], []))

    def test_a_failed_test_puts_everything_back(self):
        files = [self.folder / "maple" / "agent.yaml", self.source / "config.json", self.copy("maple")]
        before = [f.read_bytes() for f in files]
        self.passes = False
        code, out = self.run_it("--timezone", "America/Denver", "--daily", "--other")
        self.assertEqual(code, 1, out)
        self.assertEqual([f.read_bytes() for f in files], before)

    def test_bad_input_and_dry_runs_write_nothing(self):
        before = (self.folder / "maple" / "agent.yaml").read_bytes()
        for args in (("--timezone", "Mars/Olympus", "--daily"), ("--timezone", "America/Chicago"),
                     ("--at", "sage/weekly=25:00"), ("--at", "nobody/x=08:00")):
            self.assertEqual(self.run_it(*args)[0], 1, args)
        self.assertEqual(self.run_it("--at", f"maple/{SKILL}=06:00", "--dry-run")[0], 0)
        self.assertEqual((self.folder / "maple" / "agent.yaml").read_bytes(), before)

    def test_comments_and_inline_schedules_survive(self):
        raw = '# mine\r\nname: x\r\nschedules:\r\n  - skill: a  # first\r\n    at: "08:00"\r\n  - {skill: b}\r\n'
        out = setup_schedules.edit_schedules(raw, {0: {"at": "09:00", "timezone": "UTC"}, 1: {"at": "10:00"}})
        self.assertIn("# mine\r\n", out)
        self.assertIn("# first", out)


class Acceptance(Schedules):
    """Only what this schedule change touched gets accepted."""

    def other(self, name, skill, step=""):
        folder = custom_skill(self.folder / name / ".claude" / "skills" / skill)
        if step:
            (folder / "scripts" / "steps.py").write_text(f"import skill_gate\nSTEPS = ['{step}']\n", encoding="utf-8")
        return folder

    def track(self):
        """Pending changes as assignments.py sees them, against a lock taken now."""
        locked = assignments.current()
        self.enterContext(patch.object(setup_schedules, "_changed", lambda: set(assignments.changes(then=locked))))
        self.enterContext(patch.object(setup_schedules, "_accept", lambda keys: self.accepted.append(keys) or True))

    def during(self, edit):
        def install(skill, name):
            edit()
            return self.install(skill, name)
        self.enterContext(patch.object(setup_schedules, "_install", install))

    def test_an_earlier_unrelated_edit_stays_pending(self):
        folder = self.other("sage", "side-report")
        self.track()
        (folder / "notes.md").write_text("edited earlier", encoding="utf-8")
        code, out = self.run_it(*BOTH)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.accepted, [[f"maple/{SKILL}", f"sage/{SKILL}"]])
        self.assertIn("sage/side-report", setup_schedules._changed())

    def test_an_unrelated_edit_midway_stays_pending(self):
        folder = self.other("sage", "side-report")
        self.track()
        self.during(lambda: (folder / "notes.md").write_text("edited midway", encoding="utf-8"))
        code, out = self.run_it(*BOTH)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.accepted, [[f"maple/{SKILL}", f"sage/{SKILL}"]])
        self.assertIn("Left pending", out)
        self.assertIn("sage/side-report", out)

    def test_skills_that_run_it_as_a_step_are_included(self):
        self.other("maple", "weekly-pack", step=SKILL)
        self.other("maple", "monthly-pack", step="weekly-pack")
        self.other("sage", "side-report")
        self.track()
        code, out = self.run_it(*BOTH)
        self.assertEqual(code, 0, out)
        self.assertEqual(self.accepted, [sorted([f"maple/{SKILL}", f"sage/{SKILL}", "maple/weekly-pack",
                                                 "maple/monthly-pack"])])

    def test_a_pending_edit_on_a_dependent_stops_it_first(self):
        folder = self.other("maple", "weekly-pack", step=SKILL)
        self.track()
        (folder / "notes.md").write_text("edited earlier", encoding="utf-8")
        code, out = self.run_it(*BOTH)
        self.assertEqual(code, 1, out)
        self.assertIn("maple/weekly-pack", out)
        self.assertEqual((self.installed, self.accepted), ([], []))

    def test_another_edit_to_the_same_assignment_stops_and_rolls_back(self):
        pack = self.other("maple", "weekly-pack", step=SKILL)
        self.track()
        files = [self.folder / "maple" / "agent.yaml", self.source / "config.json", self.copy("maple")]
        before = [f.read_bytes() for f in files]
        edits = {
            "settings": lambda: self.change("sage", assignments={SKILL: {"writes": True}}),
            "scripts/extra.py": lambda: (self.source / "scripts" / "extra.py").write_text("X = 1\n", encoding="utf-8"),
            "installed": lambda: (pack / "notes.md").write_text("edited midway", encoding="utf-8"),
        }
        for what, edit in edits.items():
            def install(skill, name, edit=edit):
                edit()
                return self.install(skill, name)

            with self.subTest(what), patch.object(setup_schedules, "_install", install):
                code, out = self.run_it(*BOTH)
                self.assertEqual(code, 1, out)
                self.assertIn("Can't tell", out)
                self.assertIn(what, out)
                self.assertEqual(self.accepted, [])
                self.assertEqual([f.read_bytes() for f in files], before)
            self.change("sage", assignments={})
            (self.source / "scripts" / "extra.py").unlink(missing_ok=True)
            for name in ("maple", "sage"):
                self.install(SKILL, name)

    def test_a_concurrent_edit_to_the_same_file_is_kept(self):
        self.track()
        theirs = json.dumps({"timezone": "UTC", "keep": 9})
        self.during(lambda: (self.source / "config.json").write_text(theirs, encoding="utf-8"))
        code, out = self.run_it(*BOTH)
        self.assertEqual(code, 1, out)
        self.assertEqual(self.accepted, [])
        self.assertEqual((self.source / "config.json").read_text(encoding="utf-8"), theirs)

    def test_only_the_config_hash_may_move_in_the_manifest(self):
        def manifest(version, config_hash, tools=()):
            return yaml.safe_dump({"version": version, "tools": list(tools),
                                   "resources": {"config.json": config_hash, "SKILL.md": "a"}}).encode()
        self.assertTrue(setup_schedules._only_rezoned(manifest("1", "x"), manifest("2", "y")))
        self.assertFalse(setup_schedules._only_rezoned(manifest("1", "x"), manifest("2", "y", ["new"])))
        self.assertFalse(setup_schedules._only_rezoned(None, manifest("2", "y")))

    def test_acceptance_is_pinned_to_the_checked_revision(self):
        lock = self.base / "assignments.lock"
        lock.write_text("{}", encoding="utf-8")
        calls = []
        self.enterContext(patch.multiple(assignments, LOCK=lock, behind=lambda keys: [],
                                         test_problems=lambda keys: calls.append(keys) or []))
        self.enterContext(patch.object(setup_schedules, "_script", lambda name, *args: assignments.main(list(args)) == 0))
        key = f"maple/{SKILL}"
        with contextlib.redirect_stdout(io.StringIO()):
            with patch.dict(setup_schedules._PINS, {key: "older"}):
                self.assertFalse(REAL_ACCEPT([key]))
            self.assertEqual(calls, [])
            with patch.dict(setup_schedules._PINS, {key: fingerprint.revision(registry.load_agents()["maple"], SKILL)}):
                self.assertTrue(REAL_ACCEPT([key]))
        self.assertEqual(list(assignments.locked()), [key])


# The inherited cases already run once.
for _name in [n for n in vars(Schedules) if n.startswith("test_")]:
    setattr(Acceptance, _name, None)


class KeyCheck(unittest.TestCase):
    SECRET = "sk-not-for-printing"

    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory(ignore_cleanup_errors=True)))
        hire(self.repo / "agents", "maple", "Maple")
        hire(self.repo / "crew", "sage", "Sage")
        self.addCleanup(importlib.reload, catalog_doctor)
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("AGENTS_DIR", None)

    def env(self, **values):
        values = {"ANTHROPIC_API_KEY": self.SECRET, "DATASIFT_API_KEY": self.SECRET, **values}
        (self.repo / ".env").write_text("".join(f"{k}={v}\n" for k, v in values.items()), encoding="utf-8")

    def check(self):
        out = io.StringIO()
        with patch.object(catalog_doctor, "REPO", self.repo), contextlib.redirect_stdout(out):
            code = catalog_doctor.main()
        self.assertNotIn(self.SECRET, out.getvalue())
        return code, out.getvalue()

    def test_an_ordinary_clone_checks_agents(self):
        self.env(DISCORD_BOT_TOKEN_MAPLE=self.SECRET)
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("ELEVENLABS_VOICE_ID_MAPLE", out)

    def test_the_environment_picks_the_team(self):
        os.environ["AGENTS_DIR"] = str(self.repo / "crew")
        checker = importlib.reload(catalog_doctor)
        with starter_team.pointed_at(self.repo / "crew"):
            self.assertEqual(config._agent_folders(), ("sage",))
        self.assertEqual((checker.DISCORD, checker.VOICE_OWN), (["DISCORD_BOT_TOKEN_SAGE"], ["ELEVENLABS_VOICE_ID_SAGE"]))
        self.env(AGENTS_DIR="agents")
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("missing DISCORD_BOT_TOKEN_SAGE", out)
        self.assertNotIn("MAPLE", out)

    def test_dotenv_picks_the_team_when_the_environment_doesnt(self):
        self.env(AGENTS_DIR='"crew"  # the other team', DISCORD_BOT_TOKEN_SAGE=self.SECRET,
                 ELEVENLABS_VOICE_ID_SAGE=self.SECRET)
        code, out = self.check()
        self.assertEqual(code, 0, out)
        self.assertIn("set     ELEVENLABS_VOICE_ID_SAGE", out)
        self.assertNotIn("MAPLE", out)

    def test_an_empty_team_fails_without_showing_the_setting(self):
        self.env(AGENTS_DIR=self.SECRET)
        code, out = self.check()
        self.assertEqual(code, 1, out)
        self.assertIn("No employees found", out)


if __name__ == "__main__":
    unittest.main()
