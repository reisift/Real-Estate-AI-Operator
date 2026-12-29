"""Offline: the skill and agent templates in templates/ work as copied.

The template script, its adapter text and its A/B fixture agree: the adapter builds a tool, the
tool returns exactly the result the A/B cases grade, and the cases validate. The agent template
loads with no paid opens, no schedules and no assignments problems.
Run: python scripts/test_skill_template.py
"""
from __future__ import annotations

import dataclasses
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
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import datasift_account  # noqa: E402
from ab_test_skill import validate  # noqa: E402

from app import config, registry, scheduler, skills  # noqa: E402

TEMPLATE = ROOT / "templates" / "skill"
AGENT = ROOT / "templates" / "agent"
FIXTURE = json.loads((TEMPLATE / "fixture.json").read_text(encoding="utf-8"))
CASES = yaml.safe_load((TEMPLATE / "ab_cases.yaml").read_text(encoding="utf-8"))


class FakeAccount:
    def __init__(self, *_, **__):
        pass

    def tags(self, search: str = "", **_):
        return [t for t in FIXTURE["tags"] if not search or search.lower() in t["title"].lower()]


class BrokenAccount:
    def __init__(self, *_, **__):
        raise datasift_account.DataSiftAuthError("DATASIFT_API_KEY is not set")


class SkillTemplate(unittest.TestCase):
    def setUp(self):
        (ROOT / ".cache").mkdir(exist_ok=True)
        tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache")))
        shutil.copytree(TEMPLATE, tmp / "example-tag-report")
        namespace = dict(vars(skills))
        exec(compile((TEMPLATE / "adapter.py.txt").read_text(encoding="utf-8"), "adapter.py.txt", "exec"), namespace)
        agent = registry._load_one(AGENT)
        self.folder, self.adapter = tmp / "example-tag-report", namespace["_example_tag_report"]
        self.tool = self.adapter(dataclasses.replace(agent, skills_path=tmp))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        skills._modules.clear()

    def test_cases_validate(self):
        validate(CASES)
        self.assertEqual(CASES["tool"], self.tool.name)

    def test_tool_returns_exactly_the_graded_result(self):
        with patch.object(datasift_account, "Account", FakeAccount):
            got = self.tool.run(CASES["cases"][0]["args"])
        self.assertEqual(got, CASES["cases"][0]["result"])

    def test_failed_read_returns_the_graded_failure(self):
        with patch.object(datasift_account, "Account", BrokenAccount):
            got = self.tool.run(CASES["cases"][1]["args"])
        self.assertEqual(got, CASES["cases"][1]["result"])

    def test_the_sample_test_passes_and_fails_with_the_script(self):
        """templates/skill/test_example.py.txt, run as if it were in scripts/ and the skill in Skills/."""
        import skill_paths

        source = (TEMPLATE / "test_example.py.txt").read_text(encoding="utf-8")
        sample = {"__name__": "test_example_tag_report", "__file__": str(ROOT / "scripts" / "test_example.py")}

        def run():
            skills._modules.clear()
            result = unittest.TestResult()
            unittest.defaultTestLoader.loadTestsFromTestCase(sample["ExampleTagReport"]).run(result)
            return result

        with patch.object(skill_paths, "find_skill_dir", return_value=self.folder), \
                patch.dict(skills._ADAPTERS, {"example-tag-report": self.adapter}), \
                patch.dict(os.environ), patch.object(sys, "path", list(sys.path)):
            exec(compile(source, "test_example.py.txt", "exec"), sample)
            good = run()
            self.assertEqual((good.testsRun, good.failures, good.errors), (2, [], []))
            script = self.folder / "scripts" / "tag_report.py"
            script.write_text(script.read_text(encoding="utf-8").replace("-(t.get", "(t.get"), encoding="utf-8")
            self.assertEqual(len(run().failures), 1, "the sample test didn't notice a broken script")

    def test_case_args_are_tool_inputs(self):
        props = set(self.tool.schema["input_schema"]["properties"])
        for case in CASES["cases"]:
            self.assertLessEqual(set(case["args"]), props, case["name"])

    def test_runbook_has_no_route_until_the_ab_step(self):
        text = (TEMPLATE / "SKILL.md").read_text(encoding="utf-8")
        front = yaml.safe_load(text.split("---", 2)[1])
        self.assertEqual(front["name"], "example-tag-report")
        self.assertNotIn("model", front)


class AgentTemplate(unittest.TestCase):
    def test_new_agent_starts_unable_to_spend_or_run_alone(self):
        agent = registry._load_one(AGENT)
        self.assertEqual(agent.detail_opens_per_pull, 0)
        self.assertEqual(agent.schedules, [])
        self.assertEqual(agent.assignments, {})
        self.assertEqual(agent.model, config.AGENT_MODEL)
        self.assertEqual(scheduler.problems(agent), [])
        self.assertEqual(registry.assignment_problems(agent.name, {}), [])


if __name__ == "__main__":
    unittest.main()
