"""Offline: a lock needs tests that ran, passed and called the skill's own script.

Zero tests, a skip, a failure, a missing declaration, or a test that only names the skill all leave
reference/assignments.lock exactly as it was. A removed assignment gets a removal check instead.
Run: python scripts/test_skill_tests.py
"""
from __future__ import annotations

import dataclasses
import io
import json
import os
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import assignments  # noqa: E402
import skill_tests  # noqa: E402
import starter_team  # noqa: E402

from app import registry, skills  # noqa: E402
from app.registry import load_agents  # noqa: E402

AUDIT, TAGS, UNDERWRITE = "roma/acq-hygiene-audit", "quinn/account-tags", "roma/underwrite"
SAMPLE = """
import sys, unittest
from pathlib import Path
ROOT = Path({root!r})
sys.path[:0] = [str(ROOT), str(ROOT / "clients")]
from app import skills
from app.registry import load_agents

def script(agent, skill, name):
    return skills._load_module(load_agents()[agent].skills_dir / skill / "scripts" / name)

class Runs(unittest.TestCase):
    def test_audit(self):
        self.assertTrue(callable(script("roma", "acq-hygiene-audit", "{audit}").{audit_fn}))
        try:
            script("roma", "acq-hygiene-audit", "{audit}").{audit_fn}()
        except Exception:
            pass

class Mentions(unittest.TestCase):
    def test_only_names_it(self):
        self.assertTrue("acq-hygiene-audit")

class Skips(Runs):
    @unittest.skip("needs a database")
    def test_audit(self):
        pass

class Fails(Runs):
    def test_audit(self):
        super().test_audit()
        self.fail("wrong count")

class Empty(unittest.TestCase):
    pass
"""


def setUpModule():
    starter_team.use()


class Scratch(unittest.TestCase):
    """assignments.accept against a scratch lock and scratch tests."""

    def setUp(self):
        (ROOT / ".cache").mkdir(exist_ok=True)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache")))
        folder = load_agents()["roma"].skills_dir / "acq-hygiene-audit" / "scripts"
        name = next(p.name for p in sorted(folder.glob("*.py")) if "def run_safely(" in p.read_text(encoding="utf-8"))
        (self.tmp / "gate_sample.py").write_text(textwrap.dedent(SAMPLE).format(
            root=str(ROOT), audit=name, audit_fn="run_safely"), encoding="utf-8")
        self.enterContext(patch.dict(os.environ, {"PYTHONPATH": str(self.tmp)}))
        self.enterContext(patch.object(assignments, "LOCK", self.tmp / "assignments.lock"))
        # What the gate itself does with a skill's own tests. The team's tests: test_custom_team.py.
        self.enterContext(patch.object(assignments, "TEAM_TESTS", ()))
        self.now = assignments.current()
        self.save({k: v for k, v in self.now.items() if k != AUDIT})

    def save(self, lock):
        assignments.LOCK.write_text(json.dumps(lock, indent=1, sort_keys=True), encoding="utf-8")
        self.before = assignments.LOCK.read_bytes()

    def accept(self, keys, declared=None):
        out = io.StringIO()
        with redirect_stdout(out), patch.object(skill_tests, "declared", return_value=declared or {}):
            code = assignments.accept(keys)
        return code, out.getvalue()

    def refused(self, keys, declared, why):
        code, out = self.accept(keys, declared)
        self.assertEqual(code, 1, out)
        self.assertIn(why, out)
        self.assertEqual(assignments.LOCK.read_bytes(), self.before, "a refused accept changed the lock")


class Gate(Scratch):
    def test_nothing_that_fails_to_prove_the_skill_is_locked(self):
        for tests, why in (([], "has no offline tests"), (["gate_sample.Empty"], "No tests ran"),
                           (["gate_sample.Mentions"], "never ran"), (["gate_sample.Skips"], "needs a database"),
                           (["gate_sample.Fails"], "wrong count"), (["gate_sample.Missing"], "Missing")):
            with self.subTest(tests=tests):
                self.refused([AUDIT], {"acq-hygiene-audit": tests}, why)

    def test_one_skipped_test_next_to_a_passing_one_still_blocks(self):
        self.refused([AUDIT], {"acq-hygiene-audit": ["gate_sample.Runs", "gate_sample.Skips"]}, "needs a database")

    def test_a_test_that_runs_the_script_locks_only_that_assignment(self):
        self.save({k: v for k, v in self.now.items() if k not in (AUDIT, TAGS)})
        code, out = self.accept([AUDIT], {"acq-hygiene-audit": ["gate_sample.Runs"]})
        self.assertEqual(code, 0, out)
        lock = assignments.locked()
        self.assertEqual(lock[AUDIT], self.now[AUDIT])
        self.assertNotIn(TAGS, lock)

    def test_one_bad_target_holds_back_the_good_one(self):
        self.save({k: v for k, v in self.now.items() if k not in (AUDIT, TAGS)})
        self.refused([AUDIT, TAGS], {"acq-hygiene-audit": ["gate_sample.Runs"]}, "account-tags has no offline tests")

    def test_a_parent_needs_its_steps_tests_too(self):
        self.save({k: v for k, v in self.now.items() if k != UNDERWRITE})
        declared = skill_tests.declared()
        for step in ("real-estate-comping", "rehab-estimator", "siftmap-buyer-finder"):
            with self.subTest(step=step):
                self.refused([UNDERWRITE], {k: v for k, v in declared.items() if k != step}, f"{step} has no offline tests")

    def test_an_edit_while_the_tests_run_blocks_the_lock(self):
        later = {**self.now, AUDIT: {**self.now[AUDIT], "revision": "edited"}}
        with patch.object(assignments, "current", side_effect=[self.now, later]):
            self.refused([AUDIT], {"acq-hygiene-audit": ["gate_sample.Runs"]}, "changed while the tests ran")

    def test_an_unknown_name_is_an_error(self):
        self.refused(["roma/acq-hygiene"], {}, "No such assignment")

    def test_a_locked_copy_that_is_behind_skills_is_said_so(self):
        with patch.object(assignments, "behind", return_value=[AUDIT]):
            code, out = self.accept([AUDIT], {"acq-hygiene-audit": ["gate_sample.Runs"]})
        self.assertEqual(code, 0)
        self.assertIn(f"older than Skills/ for: {AUDIT}", out)


class Removal(Scratch):
    """A removed assignment has no tool to test. What's checked is that nothing still needs it."""

    def without(self, agent, skill, **changes):
        """load_agents() as if the skill's installed copy had been deleted."""
        agents = load_agents()
        real = registry.Agent.installed_skills
        gone = dataclasses.replace(agents[agent], **changes)

        def installed(a):
            return [s for s in real(a) if (a.name, s) != (agent, skill)]

        self.enterContext(patch.object(registry.Agent, "installed_skills", installed))
        self.enterContext(patch.object(registry, "load_agents", return_value={**agents, agent: gone}))
        self.save(self.now)

    def test_a_clean_removal_drops_only_its_lock_and_runs_no_tool(self):
        self.without("quinn", "account-tags")
        with patch.object(skill_tests, "run_apart", side_effect=AssertionError("ran a removed skill's tests")):
            code, out = self.accept([TAGS])
        self.assertEqual(code, 0, out)
        self.assertEqual(set(self.now) - set(assignments.locked()), {TAGS})

    def test_leftover_settings_block_it(self):
        self.without("quinn", "account-tags", assignments={"account-tags": {"writes": False}})
        self.refused([TAGS], {}, "still has settings")

    def test_a_leftover_schedule_blocks_it(self):
        self.without("roma", "acq-hygiene-audit")
        self.refused([AUDIT], {}, "still schedules it")

    def test_a_playbook_that_still_runs_it_blocks_it(self):
        self.without("roma", "rehab-estimator")
        self.refused(["roma/rehab-estimator"], {}, "underwrite runs it as a step")


class Coverage(unittest.TestCase):
    def test_every_skill_names_its_tests(self):
        self.assertEqual(skill_tests.undeclared(sorted(skills._ADAPTERS)), [])
        self.assertEqual(set(skill_tests.declared()), set(skills._ADAPTERS))


if __name__ == "__main__":
    unittest.main()
