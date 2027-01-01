"""Offline: an operator's refusal to spend reaches every paid open, and caps are ceilings.

Runs the installed Atlas, Roma and buyer tools on the real DataSift client with a fake HTTP layer.
Run: python scripts/test_usage_policy.py
"""
from __future__ import annotations

import asyncio
import os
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

import datasift_account as client  # noqa: E402
import market_packet  # noqa: E402

from app import config, jobs, runner, skills, state, usage  # noqa: E402
from app.registry import load_agents  # noqa: E402
import starter_team  # noqa: E402

REFUSAL = "Pull unique buyers, demand and the farm ranking for Citrus County FL. Do not spend credits."
PLAIN = "Pull unique buyers, demand and the farm ranking for Citrus County FL."


def setUpModule():
    starter_team.use()


class FakeMap:
    """Free market reads are synthetic; every paid open is counted."""

    def __init__(self):
        self.paid: list[int] = []

    def call(self, acct, method, path, *, body=None, params=None, base="api", as_get=False, pace=True):
        if path.endswith("/property-usage/view/"):
            self.paid.append(body["dataflik_id"])
            return {"out_of_usage": False}
        if base == "map" and path.startswith("/properties/detail/"):
            return {"id": int(path.rstrip("/").rsplit("/", 1)[-1])}
        raise AssertionError(f"unexpected call {method} {path}")


def synthetic_market(monkey):
    weather = {"county": {"name": "Citrus", "state": "FL"},
               "zips": [{"zip": "34450", "investor_transactions": 12, "median_value": 200000,
                         "homes_sold_last_month": 5}], "neighborhoods": []}
    monkey(market_packet, "weather", lambda *a, **k: weather)
    monkey(market_packet, "property_counts",
           lambda *a, **k: {"zips": [{"zip": "34450", "inventory": 50}], "county_inventory": 50})
    monkey(market_packet, "compute_value_band", lambda *a, **k: {"value_band": {"low": 100000, "high": 300000}})
    monkey(market_packet, "search_investor_sales", lambda *a, **k: [{"id": n} for n in range(1, 11)])


class UsagePolicy(unittest.TestCase):
    def setUp(self):
        self.atlas = load_agents()["atlas"]
        self.tools = {t.name: t for t in skills.tools_for(self.atlas)}
        self.fake = FakeMap()
        fake = self.fake
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        for p in (patch.multiple(config, MEMORY_BUS=True, DATABASE_URL=""),
                  patch.dict(state._mem, {}, clear=True),
                  patch("dotenv.load_dotenv", return_value=False),
                  patch.object(market_packet, "CACHE", cache),
                  patch.object(client.Account, "_call", lambda acct, m, p, **kw: fake.call(acct, m, p, **kw)),
                  patch.object(client.Account, "usage_left", lambda acct: {"allowance_left": 500}),
                  patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")),
                  patch("httpx.Client.send", side_effect=AssertionError("unexpected network"))):
            self.enterContext(p)
        synthetic_market(lambda obj, name, value: self.enterContext(patch.object(obj, name, value)))

    def run_tool(self, name, payload, **args):
        with usage.scope(payload) as allowance:
            out, is_error = skills.run_tool(self.tools[name], {"county": "Citrus", "state": "FL", "property_type": "single family", **args})
        return out, is_error, allowance

    def test_refusal_makes_zero_paid_opens_with_missing_or_contradictory_args(self):
        operator = {"operator_id": "op", "text": REFUSAL}
        for name in ("unique_buyers", "demand_score", "farm_rank"):
            for args in ({}, {"spend_usage": True}):
                with self.subTest(tool=name, args=args):
                    market_packet.CACHE.joinpath("x").parent.mkdir(exist_ok=True)
                    for f in market_packet.CACHE.glob("*.json"):
                        f.unlink()
                    out, _, allowance = self.run_tool(name, operator, **args)
                    self.assertEqual(self.fake.paid, [], out[:300])
                    self.assertIn('"unique_buyers_missing": true', out)
                    self.assertNotIn('"county_demand_score": "0.00%"', out)
                    self.assertEqual(usage.receipt(allowance)["usage_reserved"], 0)

    def test_without_a_refusal_the_same_tools_do_open_details(self):
        out, _, _ = self.run_tool("unique_buyers", {"operator_id": "op", "text": PLAIN})
        self.assertEqual(len(self.fake.paid), 10, out[:300])

    def test_nested_cap_is_a_ceiling_across_child_steps(self):
        with client.Account.detail_budget(3) as outer:
            self.run_tool("unique_buyers", {"operator_id": "op", "text": PLAIN})
        self.assertEqual(len(self.fake.paid), 3)
        self.assertEqual((outer.used, outer.left()), (3, 0))
        self.assertEqual(outer.estimated, 3)  # the pull sizes itself to what's left

    def test_refusal_follows_delegated_and_background_work(self):
        operator = {"operator_id": "op", "text": REFUSAL}
        with usage.scope(operator):
            job = jobs.branch(self.atlas, self.tools["unique_buyers"], {"county": "Citrus", "state": "FL", "property_type": "single family"},
                              "unique buyers please", operator=operator)
            analysis = jobs.analysis("roma", "comps for 1 Main St", {}, "")
        self.assertTrue(job["payload"]["usage"]["refused"])
        self.assertTrue(analysis["payload"]["usage"]["refused"])
        # The background worker reads the stamped payload, not the model's words.
        payload = {**job["payload"], "text": "unique buyers please"}
        with usage.scope(payload):
            skills.run_tool(self.tools["unique_buyers"], {"county": "Citrus", "state": "FL", "property_type": "single family", "spend_usage": True})
        self.assertEqual(self.fake.paid, [])

    def test_run_agent_applies_the_refusal_and_reports_usage(self):
        async def go():
            with patch.object(runner, "_run_agent") as inner:
                async def body(agent, task_type, payload):
                    skills.run_tool(self.tools["unique_buyers"], {"county": "Citrus", "state": "FL", "property_type": "single family",
                                                                  "spend_usage": True})
                    return runner.RunResult(text="ok")
                inner.side_effect = body
                return await runner.run_agent(self.atlas, "operator_message", {"operator_id": "op", "text": REFUSAL})
        result = asyncio.run(go())
        self.assertEqual(self.fake.paid, [])
        self.assertTrue(result.evidence["usage_refused"])
        self.assertEqual(result.evidence["usage_reserved"], 0)

    def test_shared_map_detail_and_full_market_workflow_honor_the_refusal(self):
        operator = {"operator_id": "op", "text": REFUSAL}
        with usage.scope(operator):
            out, is_error = skills.run_tool(self.tools["datasift_account"],
                                            {"action": "map-detail", "args": {"property_id": [1, 2]}})
        self.assertTrue(is_error or "No property usage" in out, out[:300])
        self.assertEqual(self.fake.paid, [])
        out, _, _ = self.run_tool("market_analysis", operator, property_type="single family", spend_usage=True)
        self.assertEqual(self.fake.paid, [], out[:300])

    def test_buyer_finder_and_market_analysis_honor_the_refusal(self):
        operator = {"operator_id": "op", "text": "Find cash buyers near 34450 but do not spend any credits."}
        with usage.scope(operator):
            self.assertFalse(usage.may_spend({"spend_usage": True}, default=True))
            self.assertFalse(usage.may_spend({}, default=True))
        self.assertTrue(usage.may_spend({}, default=True))
        self.assertFalse(usage.may_spend({}, default=False))
        self.assertEqual(jobs.direct_grants({"operator_id": "op", "text": operator["text"]}, {},
                                            "siftmap_buyer_finder"), [])

    def test_the_refusal_wording_is_recognized(self):
        for text in ("Do not spend credits", "don't use any property usage", "free data only",
                     "without opening paid details", "no paid opens please", "never charge us",
                     "don't bill me", "do not bill us for this", "without billing me", "No billing for this request",
                     "Don't bill us", "Don't bill me for any requests from now on",
                     "Don't bill my account", "Don't bill our account", "Do not bill my card",
                     "Don't bill my card", "No billable lookups", "Don't bill our company",
                     "Do not bill my DataSift account", "Don't bill my CRM card",
                     "Don't invoice my account", "Don't invoice us", "Don't bill this account",
                     "Do not bill my DataSift account. Underwrite 12 Oak St.",
                     "Underwrite 12 Oak St. Do not bill my DataSift account.",
                     "Don't bill the account.", "I don't want to be billed.", "No fees.",
                     "Don't bill my team.", "Don't bill the account. Underwrite 12 Oak St.",
                     "Underwrite 12 Oak St. I don't want to be billed.",
                     "No fees. Underwrite 12 Oak St.", "Underwrite 12 Oak St. Don't bill my team.",
                     "Use 0 credits.", "Use zero credits.", "Use 0 new property usage.", "Use 0 property usage.",
                     "Use 0 credits. Underwrite 12 Oak St.", "Underwrite 12 Oak St. Use 0 credits.",
                     "Don't bill the account, the seller is in a hurry.",
                     "The seller is in a hurry, don't bill the account.",
                     "I don't want to be billed for the seller report.",
                     "Don't bill the account, the seller is in a hurry. Underwrite 12 Oak St.",
                     "Underwrite 12 Oak St. I don't want to be billed for the seller report."):
            self.assertTrue(usage.refuses(text), text)
        for text in ("spend the usage, that's fine", "how many credits do I have", "show my price book",
                     "The seller's utility bill is high", "Don't bill the seller", "the bill of sale is signed",
                     "the utility bill on my account is high", "Don't invoice the seller",
                     "Don't bill the seller. Underwrite 12 Oak St.",
                     "The seller has a high utility bill. Underwrite 12 Oak St.",
                     "Don't bill the seller, the account is fine.", "Use 10 credits.",
                     "my budget is $0.5M"):
            self.assertFalse(usage.refuses(text), text)
        self.assertTrue(usage.billing_open("What about billing? Underwrite 12 Oak St."))
        self.assertTrue(usage.billing_open("What about billing, the seller is in a hurry. Underwrite 12 Oak St."))
        self.assertFalse(usage.billing_open("Underwrite 12 Oak St."))
        self.assertEqual(usage.policy({"operator_id": "op", "text": "What about billing? Underwrite 12 Oak St."})["refused"], True)


class DemandCoverage(unittest.TestCase):
    """S09: unknown buyers are unknown demand; new buyers recompute demand and invalidate the farm."""

    def setUp(self):
        cache = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(market_packet, "CACHE", cache))
        self.enterContext(patch("urllib.request.urlopen", side_effect=AssertionError("unexpected network")))
        synthetic_market(lambda obj, name, value: self.enterContext(patch.object(obj, name, value)))
        self.account = object()
        self.types = ["sfr"]

    def buyers(self, unique):
        packet = market_packet.load_packet("Citrus", "FL", self.types)
        packet.pop("demand", None)
        packet.pop("farm", None)
        packet["buyers"] = {"county": {"name": "Citrus", "state": "FL"}, "unique_buyers_missing": False,
                            "zips": [{"zip": "34450", "unique_buyers": unique}], "neighborhoods": []}
        market_packet.save_packet("Citrus", "FL", self.types, packet)

    def demand(self):
        return market_packet.demand_score(self.account, "Citrus", "FL", self.types, spend_usage=False)

    def test_unknown_buyers_are_unknown_then_ten_buyers_recompute_to_twenty_percent(self):
        first = self.demand()
        self.assertIsNone(first["county_demand_score"])
        self.assertIsNone(first["county_unique_buyers"])
        self.assertTrue(first["unique_buyers_missing"])
        farm = market_packet.farm_rank(self.account, "Citrus", "FL", self.types, spend_usage=False)
        self.assertEqual(farm["farm"], [])
        # Ten verified unique buyers land in the same packet without clearing anything by hand.
        packet = market_packet.load_packet("Citrus", "FL", self.types)
        packet["buyers"] = {"county": {"name": "Citrus", "state": "FL"}, "unique_buyers_missing": False,
                            "zips": [{"zip": "34450", "unique_buyers": 10}], "neighborhoods": []}
        market_packet.save_packet("Citrus", "FL", self.types, packet)
        second = self.demand()
        self.assertEqual(second["county_demand_score"], 0.2)
        self.assertFalse(second["unique_buyers_missing"])
        farm = market_packet.farm_rank(self.account, "Citrus", "FL", self.types, spend_usage=False)
        self.assertEqual([row["zip"] for row in farm["farm"]], ["34450"])
        self.assertEqual(farm["demand_revision"], market_packet.revision(second))

    def test_a_measured_zero_stays_zero(self):
        self.buyers(0)
        result = self.demand()
        self.assertEqual(result["county_demand_score"], 0.0)
        self.assertEqual(result["zips"][0]["demand_score"], 0.0)
        self.assertFalse(result["unique_buyers_missing"])

    def test_cached_complete_demand_is_reused_until_buyers_change(self):
        self.buyers(10)
        self.assertEqual(self.demand()["county_demand_score"], 0.2)
        with patch.object(market_packet, "property_counts", side_effect=AssertionError("cache should hold")):
            self.assertEqual(self.demand()["county_demand_score"], 0.2)
        self.buyers(5)
        self.assertEqual(self.demand()["county_demand_score"], 0.1)


if __name__ == "__main__":
    unittest.main()
