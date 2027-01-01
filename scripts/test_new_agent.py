"""Offline: hire one more employee by following guides/HOW_TO_ADD_AN_AGENT.md in a scratch copy.

The copy is the team as it is now, however many are on it, and the new hire gets a name nobody has.
It starts from templates/agent, then gets one specialist skill, then the shared account reader, with
the real installer and lock. At each stage the checks that cover every employee run in the copy. The
template never brings a schedule, a paid open or a write with it.
Run: python scripts/test_new_agent.py
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
COPY = ("agents", "app", "brain", "clients", "reference", "scripts", "Skills", "templates")
EVERY_EMPLOYEE = ("test_live_team",)
# Runs inside the copy: what the new hire can do now, with DataSift faked at the HTTP call.
PROBE = """
import json, sys
from unittest.mock import patch
sys.path[:0] = [".", "clients", "scripts"]
import assignments, datasift_account as client
from app import jobs, scheduler, skills
from app.registry import load_agents

agents = load_agents()
hire = agents[sys.argv[1]]
tools = {t.name: t for t in skills.tools_for(hire)}
out = {
    "agents": len(agents), "installed": sum(len(a.installed_skills()) for a in agents.values()),
    "tools": sorted(tools), "opens": hire.detail_opens_per_pull, "schedules": hire.schedules,
    "problems": scheduler.problems(hire), "changed": sorted(assignments.changes()),
    "locked": sorted(k for k in assignments.locked() if k.startswith(hire.name + "/")),
}
sent = []

def call(self, method, path, *args, **kwargs):
    sent.append(method)
    return {"count": 3, "results": [{"id": 1, "title": "Vacant"}]}

with patch.object(client.Account, "_call", call), patch("urllib.request.urlopen", side_effect=AssertionError("network")):
    ask = {"tool": "datasift_account", "skill": "datasift-account", "args": {"action": "lists"}}
    out["account_read"] = jobs.run_skill_job(hire, ask)["ok"]
    if "datasift_account" in tools:
        note = {"action": "create-filter-folder", "args": {"title": "Review"}}
        out["preview_commit"] = tools["datasift_account"].run(note)["result"]["commit"]
        out["direct_commit"] = tools["datasift_account"].run({**note, "commit": True})["ok"]
    if "market_weather" in tools:
        paid = []
        with patch.object(client.Account, "map_detail", side_effect=lambda *a, **k: paid.append(a)):
            result = tools["market_weather"].run({"market": "Wake County, NC"})
        out["weather_answered"], out["paid"] = isinstance(result, dict), len(paid)
out["sent"] = sorted(set(sent))
print("PROBE" + json.dumps(out, default=str))
"""


class NewEmployee(unittest.TestCase):
    def setUp(self):
        (ROOT / ".cache").mkdir(exist_ok=True)
        self.copy = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache", ignore_cleanup_errors=True)))
        for name in COPY:
            shutil.copytree(ROOT / name, self.copy / name, ignore=shutil.ignore_patterns("__pycache__", ".env*"))
        for path in ROOT.glob("*"):
            if path.suffix in (".md", ".yaml", ".toml") and path.is_file():
                shutil.copy(path, self.copy / path.name)
        self.before = self.probe_team()
        taken = {p.name for p in (self.copy / "agents").iterdir()} | {k.split("/", 1)[0] for k in self.before["known"]}
        self.hire = next(n for n in ("newhire", *(f"newhire{i}" for i in range(2, 100))) if n not in taken)
        self.python("scripts/create_agent.py", self.hire, "--role", "Offer reviewer",
                    "--job", "Review offer notes supplied in chat.", "--learn", "Which questions unblock offers?",
                    "--measure", "Written replies per offer reviewed.")

    def python(self, *args, ok=True) -> str:
        keep = {k: v for k, v in os.environ.items() if k not in ("AGENTS_DIR", "LIVE_TEAM")
                and not any(mark in k.upper() for mark in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DATABASE_URL"))}
        env = {**keep, "MEMORY_BUS": "1", "PYTHON_DOTENV_DISABLED": "1", "PYTHONIOENCODING": "utf-8",
               "DATASIFT_API_KEY": "offline", "PYTHONPATH": str(self.copy / "scripts")}
        done = subprocess.run([sys.executable, *args], cwd=self.copy, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        if ok:
            self.assertEqual(done.returncode, 0, f"{args[:3]}\n{done.stdout[-3000:]}\n{done.stderr[-3000:]}")
        return done.stdout + done.stderr

    def probe_team(self) -> dict:
        code = ("import json, sys; sys.path[:0] = ['.', 'clients', 'scripts']; import assignments; "
                "from app.registry import load_agents; now = assignments.current(); "
                "print(json.dumps({'now': now, 'changed': sorted(assignments.changes(now)), "
                "'agents': len(load_agents()), 'known': sorted({*now, *assignments.locked()})}))")
        return json.loads(self.python("-c", code).strip().splitlines()[-1])

    def probe(self) -> dict:
        return json.loads(self.python("-c", PROBE, self.hire).rsplit("PROBE", 1)[1])

    def stage(self, tools: list[str], installed: int, changed: list[str]) -> dict:
        """What has to hold at every stage, whatever the new hire has."""
        got = self.probe()
        self.assertEqual((got["agents"], got["installed"]), (self.before["agents"] + 1, len(self.before["now"]) + installed))
        self.assertEqual(got["tools"], tools)
        self.assertEqual((got["opens"], got["schedules"], got["problems"]), (0, [], []))
        self.assertEqual(sorted(set(got["changed"]) - set(self.before["changed"])), changed)
        self.assertLessEqual(set(got["sent"]), {"GET"}, "a read stage sent a write")
        self.python("-m", "unittest", *EVERY_EMPLOYEE)
        return got

    def add(self, skill: str) -> None:
        self.python("scripts/install_skill.py", skill, self.hire)
        self.assertIn(f"{self.hire}/{skill}", self.probe()["changed"], "a new assignment has to be tested before it's locked")
        self.python("scripts/assignments.py", "accept", f"{self.hire}/{skill}")

    def test_blank_then_one_specialist_then_the_shared_reader(self):
        blank = self.stage([], 0, [])
        self.assertFalse(blank["account_read"], "a blank employee answered an account read")

        self.add("market-weather")
        specialist = self.stage(["market_weather"], 1, [])
        self.assertFalse(specialist["account_read"], "one specialist skill opened the whole account")
        self.assertEqual((specialist["weather_answered"], specialist["paid"]), (True, 0))

        self.add("datasift-account")
        reader = self.stage(["datasift_account", "market_weather"], 2, [])
        self.assertTrue(reader["account_read"])
        self.assertEqual((reader["preview_commit"], reader["direct_commit"]), (False, False))
        self.assertEqual(reader["locked"], [f"{self.hire}/datasift-account", f"{self.hire}/market-weather"])

        after = self.probe_team()["now"]
        self.assertEqual({k: v for k, v in after.items() if not k.startswith(self.hire + "/")}, self.before["now"],
                         "the new hire changed another employee's assignment")


class LearningSetup(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        keep = {k: v for k, v in os.environ.items()
                if not any(mark in k.upper() for mark in ("KEY", "TOKEN", "SECRET", "PASSWORD", "DATABASE_URL"))}
        self.env = {**keep, "AGENTS_DIR": str(self.base), "PYTHON_DOTENV_DISABLED": "1",
                    "MEMORY_BUS": "1", "PYTHONIOENCODING": "utf-8"}

    def create(self, name, display, learn, ok=True):
        cmd = [sys.executable, "scripts/create_agent.py", name, "--display-name", display,
               "--role", "Follow-up coach", "--job", "Review replies supplied in chat.",
               "--learn", learn, "--measure", "Replies per 100 conversations.", "--reviewer", "Sales lead"]
        result = subprocess.run(cmd, cwd=ROOT, env=self.env, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode == 0, ok, result.stdout + result.stderr)
        if not ok:
            self.assertIn("error:", result.stderr)

    def test_role_and_learning_are_local_to_the_hire(self):
        self.create("casey", "Casey Lee", "What drives a second call?")
        self.create("jules", "Jules", "Which reminders get replies?")
        # Use the real prompt builder in a fresh process with a custom roster.
        probe = """
import sys
sys.path[:0] = ["clients", "scripts"]
from app import brain, runner
from app.registry import load_agents
team = load_agents()
for name, a in team.items():
    profile = ' '.join(runner._shared_context(a))
    for expected in ('Follow-up coach', 'Review replies supplied in chat.', 'Replies per 100 conversations.', 'Sales lead'):
        assert expected in profile, expected
    assert ('What drives a second call?' in profile) == (name == 'casey')
    assert ('Which reminders get replies?' in profile) == (name == 'jules')
    assert not a.installed_skills() and not a.schedules and not a.assignments and not a.detail_opens_per_pull
assert set(team) == {'casey', 'jules'} and team['casey'].display_name == 'Casey Lee'
assert 'What drives a second call?' not in brain.render()
assert 'What drives a second call?' not in str(brain.search('second call'))
# A pre-existing employee without a profile keeps the original prompt.
from app.registry import Agent
legacy = Agent(name="legacy", cwd=team["casey"].cwd.parent / "legacy", role="Legacy role")
assert "# Your agent profile" not in " ".join(runner._shared_context(legacy))
assert "# Your agent profile" not in " ".join(runner._shared_context())
"""
        result = subprocess.run([sys.executable, "-c", probe], cwd=ROOT, env=self.env,
                                capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])

    def test_no_overwrite_or_ambiguous_identity(self):
        self.create("casey", "Casey Lee", "What worked?")
        goal = self.base / "casey" / "brain" / "learning.md"
        goal.write_text("Keep my edited goal.", encoding="utf-8")
        self.create("casey", "Replacement", "Another goal", ok=False)
        self.create("new", "casey lee", "Another goal", ok=False)
        self.assertEqual(goal.read_text(encoding="utf-8"), "Keep my edited goal.")
        self.assertTrue((self.base / "casey" / "brain" / "identity.yaml").is_file())
        self.assertFalse((self.base / "new").exists())

    def test_bad_folder_or_blank_answer_creates_nothing(self):
        for name, learn in (("../unsafe", "Question"), ("con", "Question"), ("new", "  ")):
            self.create(name, "New", learn, ok=False)
        self.assertEqual(list(self.base.iterdir()), [])

    def test_identity_conflict_does_not_publish_or_lock_existing_hire(self):
        self.create("birch", "Birch", "Which questions help?")
        folder = self.base / "birch"
        (folder / "brain" / "identity.yaml").write_text("id: cedar\nreviewer: Sales lead\n", encoding="utf-8")
        self.create("cedar", "Cedar", "Which reminders help?", ok=False)
        self.assertFalse((self.base / "cedar").exists())
        probe = """
import sys
sys.path[:0] = ["clients", "scripts"]
from app.learning import identity_ready
from app.registry import load_agents
team = load_agents()
assert "cedar" not in team
assert identity_ready(team["birch"])
"""
        result = subprocess.run(
            [sys.executable, "-c", probe], cwd=ROOT, env=self.env,
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
