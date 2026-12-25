"""Offline: a playbook skill never runs a step its agent can't run (S05).

Runs the real adapters against the canonical skills (a temporary skills folder) and, when it is
current, the installed copy.
Run: python scripts/test_skill_dependencies.py
"""
from __future__ import annotations

import dataclasses
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))
os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import market_packet  # noqa: E402
import skill_gate  # noqa: E402

from app import skills  # noqa: E402
from app.registry import load_agents  # noqa: E402
import starter_team  # noqa: E402

CANONICAL = {p.name: p for p in (ROOT / "Skills").glob("*/*") if (p / "SKILL.md").is_file()}


def canonical_agent(agent, tmp: Path):
    """The same agent and its installed skill names, with the canonical skill code."""
    if tmp.is_dir():
        return dataclasses.replace(agent, skills_path=tmp)
    for name in agent.installed_skills():
        shutil.copytree(CANONICAL[name], tmp / name, ignore=shutil.ignore_patterns("__pycache__"))
        # Keep the installed routing (model.primary) so only the test's switch decides.
        shutil.copy2(agent.skills_dir / name / "SKILL.md", tmp / name / "SKILL.md")
    return dataclasses.replace(agent, skills_path=tmp)


def no_market_reads(test):
    for name in ("weather", "property_counts", "compute_value_band", "search_investor_sales"):
        test.enterContext(patch.object(market_packet, name, side_effect=AssertionError(f"{name} ran")))


def setUpModule():
    starter_team.use()


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.agents = load_agents()
        # Inside the checkout (gitignored): skill scripts find clients/ by walking up from their folder.
        (ROOT / ".cache").mkdir(exist_ok=True)
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".cache")))
        cache = self.tmp / "cache"
        self.enterContext(patch.object(market_packet, "CACHE", cache))
        self.enterContext(patch("dotenv.load_dotenv", return_value=False))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        skills._modules.clear()

    def tool(self, agent_name, tool_name, off: set[str]):
        agent = canonical_agent(self.agents[agent_name], self.tmp / agent_name)
        real = skills.is_routed
        self.enterContext(patch.object(skills, "is_routed", lambda a, s: s not in off and real(a, s)))
        # The parent itself must still be on; only its steps are switched off.
        return next(t for t in skills.tools_for(agent) if t.name == tool_name)

    def test_required_market_weather_off_blocks_without_running_any_step(self):
        no_market_reads(self)
        tool = self.tool("atlas", "market_analysis", {"market-weather"})
        for name in [m for m in sys.modules if m.startswith("ma_")]:
            sys.modules.pop(name)
        result = tool.run({"county": "Citrus", "state": "FL", "property_type": "single family"})
        self.assertFalse(result["ok"])
        self.assertTrue(result["blocked"])
        self.assertEqual(result["step"], "market_weather")
        self.assertIn("switched off", result["error"])
        self.assertFalse([m for m in sys.modules if m.startswith("ma_")], "a step was imported")

    def test_optional_step_off_is_reported_as_partial_coverage(self):
        weather = {"county": {"name": "Citrus", "state": "FL"}, "window": "12 months",
                   "zips": [{"zip": "34450", "investor_transactions": 3, "median_value": 200000}],
                   "neighborhoods": [], "ok": True}
        tool = self.tool("atlas", "market_analysis", {"unique-buyers"})
        sys.modules.pop("ma_unique_buyers", None)
        with patch.object(market_packet, "weather", return_value=weather), \
                patch.object(market_packet, "property_counts", return_value={"zips": [], "county_inventory": 0}), \
                patch.object(market_packet, "compute_value_band", return_value={"value_band": {}}), \
                patch.object(market_packet, "search_investor_sales", side_effect=AssertionError("paid sweep")):
            result = tool.run({"county": "Citrus", "state": "FL", "property_type": "single family"})
        self.assertTrue(result["ok"], result)
        self.assertIn("unique_buyers", result["coverage"]["blocked"])
        self.assertTrue(result["coverage"]["partial"])
        self.assertNotIn("ma_unique_buyers", sys.modules)
        self.assertTrue(any("unique-buyers skill is switched off" in line for line in result["missing"]))

    def test_underwrite_with_a_required_step_off_runs_nothing(self):
        for off in ({"rehab-estimator"}, {"real-estate-comping"}):
            with self.subTest(off=off):
                skills._modules.clear()
                for name in [m for m in sys.modules if m.startswith("uw_")]:
                    sys.modules.pop(name)
                tool = self.tool("roma", "underwrite", off)
                result = tool.run({"address": "123 Pine St, Tampa, FL 33602", "mode": "quick"})
                self.assertFalse(result["ok"])
                self.assertTrue(result["blocked"])
                self.assertIn(next(iter(off)), result["error"])
                self.assertFalse([m for m in sys.modules if m.startswith("uw_")], "a step was imported")

    def test_a_cached_result_from_a_switched_off_step_is_not_used(self):
        import deal_packet
        with patch.object(deal_packet, "load", return_value={"comps": {"ok": True}, "rehab": {"ok": True}}):
            tool = self.tool("roma", "underwrite", {"rehab-estimator"})
            result = tool.run({"address": "123 Pine St, Tampa, FL 33602"})
        self.assertTrue(result.get("blocked"), result)

    def test_command_line_runs_without_a_gate_check_routing(self):
        folder = self.tmp / "solo"
        (folder / "x" / "scripts").mkdir(parents=True)
        (folder / "x" / "SKILL.md").write_text("---\nname: x\n---\n", encoding="utf-8")
        self.assertIn("switched off", skill_gate.blocked("x", folder))
        (folder / "x" / "SKILL.md").write_text("---\nname: x\nmodel:\n  primary: anthropic:m\n---\n", encoding="utf-8")
        self.assertEqual(skill_gate.blocked("x", folder), "")
        self.assertIn("not installed", skill_gate.blocked("missing", folder))
        with skill_gate.allowed({"y"}):
            self.assertIn("not assigned", skill_gate.blocked("x", folder))


if __name__ == "__main__":
    unittest.main()
