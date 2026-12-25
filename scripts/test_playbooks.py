"""Offline: both playbooks. Underwrite offer math, buyer ranking and approval; market analysis order,
one paid unique-buyers pull, approval across a type follow-up; playbook prompt wiring.

Run: python scripts/test_playbooks.py
"""
from __future__ import annotations

import importlib.util
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "clients"))

os.environ.setdefault("MEMORY_BUS", "1")
os.environ.setdefault("PYTHON_DOTENV_DISABLED", "1")

import buyer_list  # noqa: E402
import deal_packet  # noqa: E402

from app import jobs, privacy, runner  # noqa: E402
from app.registry import load_agents, missing_playbooks  # noqa: E402
import starter_team  # noqa: E402

NOW = datetime(2026, 12, 21, tzinfo=timezone.utc)
CUTOFF = NOW - timedelta(days=183)
COMPS = {
    "arv": {"anchor_value": 300_000},
    "as_is": {"anchor_value": 210_000},
    "wholesale": {"anchor_value": 160_000},
    "usable_count": 6,
    "dom": {"avg_days_on_market": 45},
    "subject": {"estimated_value": 280_000},
}
REHAB = {"recommended": "medium", "recommended_buffered": 41_250, "interior_plus_capex_add_on": 58_850}
OPERATOR = {"operator_id": "op1", "text": "Quick underwrite 12 Example Way"}


def setUpModule():
    starter_team.use()


class OfferMath(unittest.TestCase):
    def test_rough_and_full_mao(self):
        n = deal_packet.offer(COMPS, REHAB)
        self.assertEqual(n["arv_source"], "comps")
        self.assertEqual(n["rough_mao"], 136_150)
        self.assertEqual(n["capex_add_on"], 17_600)
        self.assertEqual(n["full"]["months"], 4.5)
        self.assertEqual(n["full"]["wholesale_mao"], n["full"]["flipper_max"] - 15_000)
        self.assertEqual(n["flags"], [])

    def test_estimate_arv_is_flagged(self):
        n = deal_packet.offer({**COMPS, "arv": {}}, REHAB)
        self.assertEqual((n["arv_source"], n["arv"]), ("estimate", 280_000))
        self.assertTrue(any("not a verified" in f for f in n["flags"]))

    def test_operator_arv_wins(self):
        n = deal_packet.offer(COMPS, REHAB, arv=320_000)
        self.assertEqual((n["arv_source"], n["rough_mao"]), ("operator", 150_150))

    def test_no_arv_no_math(self):
        n = deal_packet.offer({"arv": {}, "subject": {}}, REHAB)
        self.assertNotIn("rough_mao", n)
        self.assertNotIn("full", n)

    def test_tags(self):
        self.assertEqual(deal_packet.tags("quick", {}), ["QUICK-SCREEN"])
        self.assertEqual(deal_packet.tags("full", {"rehab_tier": "full_gut"}), ["UNDERWRITTEN", "UW-FULL-GUT"])


def _leg(buyer, when, tags, price=200_000, cash=True, hold=None):
    return {"buyer_name": buyer, "sale_date": when, "sale_price": price, "is_cash_sale": cash,
            "tags": tags, "hold_days_to_next": hold}


class BuyerRanking(unittest.TestCase):
    def legs(self, tagged, owner=None):
        detail = {"sale_history": [{}] * len(tagged), "living_square_feet": 1_000,
                  "owner_info": owner or {}, "address": "1 Test St"}
        with patch.object(buyer_list, "classify_sale_history", return_value=tagged):
            return buyer_list.legs_from_detail(detail, CUTOFF, NOW)

    def test_flip_buy_counts_when_resale_lands_in_window(self):
        buys, _ = self.legs([
            _leg("FLIP CO LLC", "2026-03-01", ["FLIP", "CORPORATION_BUYER"], hold=120),
            _leg("JANE RETAIL", "2026-09-01", [], price=320_000, cash=False),
        ])
        self.assertEqual([b["entity"] for b in buys], ["FLIP CO LLC"])
        self.assertEqual(buys[0]["strategy"], "Flipper")
        self.assertEqual(buys[0]["ppsf"], 200.0)

    def test_ibuyers_kept_apart_institutional_and_family_skipped(self):
        buys, ibuys = self.legs([
            _leg("OPENDOOR PROPERTY TRUST", "2026-08-01", ["CORPORATION_BUYER"], hold=60),
            _leg("INVITATION HOMES LP", "2026-10-01", ["INSTITUTIONAL_BUYER", "RENTAL"], hold=30),
            _leg("SMITH JOHN", "2026-11-01", ["INTERFAMILY"]),
        ])
        self.assertEqual(buys, [])
        self.assertEqual([r["entity"] for r in ibuys], ["OPENDOOR PROPERTY TRUST"])

    def test_wholesale_buyer_and_portfolio_on_newest_leg_only(self):
        buys, _ = self.legs([
            _leg("QUICK ASSIGN LLC", "2026-07-01", ["WHOLESALE", "CORPORATION_BUYER"], hold=10),
            _leg("END BUYER LLC", "2026-07-11", ["CORPORATION_BUYER"]),
        ], owner={"total_properties": 14})
        by_name = {b["entity"]: b for b in buys}
        self.assertEqual(by_name["QUICK ASSIGN LLC"]["strategy"], "Wholesaler")
        self.assertNotIn("portfolio_size", by_name["QUICK ASSIGN LLC"])
        self.assertEqual(by_name["END BUYER LLC"]["strategy"], "Wholesale Buyer")
        self.assertEqual(by_name["END BUYER LLC"]["portfolio_size"], 14)

    def test_old_buy_outside_window_dropped(self):
        buys, _ = self.legs([_leg("OLD FLIPS LLC", "2025-01-01", ["FLIP", "CORPORATION_BUYER"])])
        self.assertEqual(buys, [])

    def test_tiers(self):
        self.assertEqual(buyer_list.tier(3, 0, None), "Tier 1 hot")
        self.assertEqual(buyer_list.tier(1, 10, None), "Tier 1 hot")
        self.assertEqual(buyer_list.tier(2, 0, None), "Tier 2 warm")
        self.assertEqual(buyer_list.tier(1, 4, "ACTIVE_PORTFOLIO"), "Tier 2 warm")
        self.assertEqual(buyer_list.tier(1, 0, None), "Tier 3 cold")

    def test_rank_threads_llc_names_and_counts_every_tier(self):
        raw = [
            {"entity": "ACME HOMES LLC", "date": "2026-10-01", "price": 150_000, "ppsf": 100.0,
             "cash": True, "financing_known": True, "strategy": "Flipper", "address": "1 A St"},
            {"entity": "ACME HOMES, L.L.C.", "date": "2026-11-01", "price": 170_000, "ppsf": 110.0,
             "cash": True, "financing_known": True, "strategy": "Flipper", "address": "2 B St"},
            {"entity": "SOLO BUYS LLC", "date": "2026-09-01", "price": 120_000, "ppsf": 90.0,
             "cash": False, "financing_known": True, "strategy": "Buy-and-Hold", "address": "3 C St"},
        ]
        ranked = buyer_list.rank(raw, now=NOW)
        self.assertEqual(ranked[0]["deal_count"], 2)
        self.assertEqual(ranked[0]["tier"], "Tier 2 warm")
        summary = buyer_list.summarize(raw, ranked, [])
        self.assertEqual(summary["tiers"], {"Tier 1 hot": 0, "Tier 2 warm": 1, "Tier 3 cold": 1})


class CompBuyers(unittest.TestCase):
    COMPS = {
        "wholesale": {"source": "real_comps", "candidates": [
            {"buyer_name": "ACME HOMES LLC", "sub_type": "Flip Acquisition", "address": "5 Comp Rd",
             "sale_price": 150_000, "sale_date": "2026-06-01", "ppsf": 100.0},
            {"buyer_name": "OPENDOOR PROPERTY TRUST", "sub_type": "Flip Acquisition", "address": "6 Comp Rd",
             "sale_price": 160_000, "sale_date": "2026-06-02"},
        ]},
        "as_is": {"candidates": [
            {"buyer_name": "FARAWAY RENTALS LLC", "sub_type": "Rental Cash", "address": "7 Comp Rd",
             "sale_price": 140_000, "sale_date": "2025-11-01"},
            {"buyer_name": "INVITATION HOMES LP", "sub_type": "Investor Buy", "address": "8 Comp Rd",
             "sale_price": 170_000, "sale_date": "2026-05-01"},
        ]},
    }

    def test_investor_comp_buyers_only(self):
        rows = buyer_list.comp_buyers(self.COMPS)
        self.assertEqual(sorted(r["entity"] for r in rows), ["ACME HOMES LLC", "FARAWAY RENTALS LLC"])
        rental = next(r for r in rows if r["entity"] == "FARAWAY RENTALS LLC")
        self.assertEqual((rental["strategy"], rental["cash"]), ("Buy-and-Hold", True))

    def test_formula_fallback_buyers_are_retail(self):
        comps = {**self.COMPS, "wholesale": {**self.COMPS["wholesale"], "source": "formula_fallback"}}
        self.assertEqual([r["entity"] for r in buyer_list.comp_buyers(comps)], ["FARAWAY RENTALS LLC"])

    def test_merge_flags_existing_adds_missing_and_lists_first(self):
        area = [
            {"entity": "BIG FLIPS LLC", "deal_count": 6, "addresses": ["1 A St"], "tier": "Tier 1 hot"},
            {"entity": "ACME HOMES, L.L.C.", "deal_count": 2, "addresses": ["2 B St"], "tier": "Tier 2 warm"},
        ]
        merged = buyer_list.merge_comp_buyers(area, buyer_list.comp_buyers(self.COMPS), now=NOW)
        self.assertEqual([b["entity"] for b in merged], ["ACME HOMES, L.L.C.", "FARAWAY RENTALS LLC", "BIG FLIPS LLC"])
        self.assertEqual(merged[0]["bought_comp"], ["5 Comp Rd"])
        self.assertEqual(merged[0]["deal_count"], 2)
        self.assertNotIn("bought_comp", area[1])

    def test_note_marks_comp_buyers(self):
        buyers = {"buyers": [{"entity": "ACME HOMES LLC", "bought_comp": ["5 Comp Rd"]}, {"entity": "BIG FLIPS LLC"}]}
        text = deal_packet.note("12 Example Way", "full", deal_packet.offer(COMPS, REHAB), buyers)
        self.assertIn("Top buyers nearby: ACME HOMES LLC (bought a comp), BIG FLIPS LLC.", text)


class DirectGrants(unittest.TestCase):
    def grants(self, text, address="12 Example Way", tool="underwrite", **extra):
        return jobs.direct_grants({**OPERATOR, "text": text, **extra}, {"address": address}, tool)

    def test_own_words_with_street_grants_spend_and_post(self):
        self.assertEqual(self.grants("Quick underwrite 12 Example Way"), ["commit_map", "post"])

    def test_street_must_be_in_their_words(self):
        self.assertEqual(self.grants("Underwrite the one we talked about"), [])

    def test_hold_back_post(self):
        self.assertEqual(self.grants("Full underwrite 12 Example Way but don't post it"), ["commit_map"])

    def test_no_spend_means_no_underwrite(self):
        self.assertEqual(self.grants("Underwrite 12 Example Way without spending credits"), [])

    def test_delegated_and_questions_get_nothing(self):
        self.assertEqual(self.grants("Underwrite 12 Example Way", delegated=True), [])
        self.assertEqual(self.grants("Underwrite 12 Example Way", handed_off_by="atlas"), [])
        self.assertEqual(self.grants("How does underwrite work on 12 Example Way?"), [])

    def test_buyer_finder_spend_only(self):
        self.assertEqual(self.grants("Find buyers around 30001", address="", tool="siftmap_buyer_finder"), ["commit_map"])
        self.assertEqual(self.grants("Find buyers around 30001, free opens only", address="",
                                     tool="siftmap_buyer_finder"), [])

    def test_apply_direct_overrides_model_args(self):
        args = jobs.apply_direct("underwrite", {"post": True, "spend_usage": True}, [])
        self.assertEqual((args["post"], args["spend_usage"]), (False, False))


def _market_module():
    path = ROOT / "Skills" / "marketing" / "market-analysis" / "scripts" / "market_analysis.py"
    spec = importlib.util.spec_from_file_location("test_market_analysis", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class MarketAnalysis(unittest.TestCase):
    def setUp(self):
        self.ma = _market_module()
        self.calls = []

    def fake(self, fail=()):
        def run(name, **kwargs):
            self.calls.append((name, kwargs.get("spend_usage")))
            if name in fail:
                return {"ok": False, "error": f"{name} broke"}
            out = {"ok": True, "digest": f"# {name}", "county": {"name": "Wake", "state": "NC"}}
            if name == "farm_rank":
                out["farm"] = [{"rank": 1, "zip": "27610"}]
            return out
        return run

    def test_order_and_one_paid_pull(self):
        with patch.object(self.ma, "_run", self.fake()):
            out = self.ma.run_safely("Wake", "NC", "sfr")
        self.assertEqual([c[0] for c in self.calls], [
            "market_weather", "property_counts", "value_band", "unique_buyers", "demand_score", "farm_rank", "buy_box",
        ])
        self.assertEqual(dict(self.calls)["unique_buyers"], True)
        self.assertEqual(out["farm"], [{"rank": 1, "zip": "27610"}])
        self.assertTrue(out["_attach_text"].index("# farm_rank") < out["_attach_text"].index("# buy_box"))
        self.assertTrue(any("Closed-deal overlay" in m for m in out["missing"]))

    def test_failed_unique_buyers_is_not_paid_for_again(self):
        with patch.object(self.ma, "_run", self.fake(fail=("unique_buyers",))):
            out = self.ma.run_safely("Wake", "NC", "sfr")
        spend = dict(self.calls)
        self.assertEqual((spend["demand_score"], spend["farm_rank"]), (False, False))
        self.assertTrue(any(m.startswith("unique buyers: ") for m in out["missing"]))

    def test_no_usage_never_spends(self):
        with patch.object(self.ma, "_run", self.fake()):
            self.ma.run_safely("Wake", "NC", "sfr", spend_usage=False)
        self.assertFalse(any(spend for _, spend in self.calls))

    def test_overlays_only_when_asked(self):
        with patch.object(self.ma, "_run", self.fake()):
            out = self.ma.run_safely("Wake", "NC", "sfr", closed_deals="1 A St\n2 B St", leads=True)
        names = [c[0] for c in self.calls]
        self.assertEqual(names[-2:], ["closed_deal_overlay", "leads_overlay"])
        self.assertEqual(dict(self.calls)["closed_deal_overlay"], False)
        self.assertFalse(any("Closed-deal overlay" in m for m in out["missing"]))

    def test_weather_failure_stops_and_type_is_asked(self):
        with patch.object(self.ma, "_run", self.fake(fail=("market_weather",))):
            out = self.ma.run_safely("Wake", "NC", "sfr")
        self.assertEqual((out["ok"], out["step"]), (False, "market_weather"))
        self.assertTrue(self.ma.run_safely("Wake", "NC", "").get("needs_type"))


class MarketApproval(unittest.TestCase):
    PRIOR = "Operator: Run a market analysis on Wake NC\nYou: Single family only?"

    def grants(self, text, **extra):
        return jobs.direct_grants({**OPERATOR, "text": text, **extra}, {"county": "Wake", "state": "NC"}, "market_analysis")

    def test_ask_approves_usage(self):
        self.assertEqual(self.grants("Run a market analysis on Wake NC"), ["commit_map"])
        self.assertEqual(self.grants("Where should we market in Wake County NC?"), ["commit_map"])
        self.assertEqual(self.grants("Market analysis on Wake NC, don't spend usage"), [])
        self.assertEqual(self.grants("Run a market analysis on Wake NC", delegated=True), [])
        self.assertEqual(self.grants("How does a market analysis work?"), [])

    def test_type_answer_carries_the_request(self):
        payload = {**OPERATOR, "text": "yes"}
        operator = runner._direct_operator(payload, "market_analysis", "yes", self.PRIOR)
        self.assertEqual(jobs.direct_grants(operator, {}, "market_analysis"), ["commit_map"])
        self.assertIs(runner._direct_operator(payload, "farm_rank", "yes", self.PRIOR), payload)

    def test_gate_sends_full_asks_to_the_one_tool(self):
        self.assertTrue(runner.skill_was_requested("Run a market analysis on Wake NC", "market-analysis"))
        self.assertFalse(runner.skill_was_requested("Run a market analysis on Wake NC", "farm-rank"))
        self.assertTrue(runner.skill_was_requested("single family", "market-analysis", prior=self.PRIOR))
        self.assertFalse(runner.skill_was_requested("what do you think about market analysis?", "market-analysis"))

    def test_gate_lets_direct_underwrite_and_buyer_asks_through(self):
        self.assertTrue(runner.skill_was_requested("underwrite 10987 Copper Hill Dr", "underwrite"))
        self.assertTrue(runner.skill_was_requested("Run a quick screen on 12 Main St", "underwrite"))
        self.assertTrue(runner.skill_was_requested("find me buyers for 12 Main St", "siftmap-buyer-finder"))
        self.assertTrue(runner.skill_was_requested("underwrite 12 Main St"))
        self.assertFalse(runner.skill_was_requested("what do you think about underwriting 12 Main?", "underwrite"))
        self.assertFalse(runner.skill_was_requested("underwrite 12 Main St", "siftmap-buyer-finder"))


class ScoreAddon(unittest.TestCase):
    def test_missing_addon_is_not_unlocked_not_an_error(self):
        import market_packet
        from datasift_account import CRMError
        refusal = CRMError('HTTP 400 on POST /properties/search/: ["User has neither a standard DataFlik subscription or the Off Market Investor AI Score Addon."]')

        def counts(account, county, state, types, **kwargs):
            if kwargs.get("extra"):
                raise refusal
            return 500
        with patch.object(market_packet, "_map_count", counts):
            self.assertFalse(market_packet.sees_off_market_score(object(), "Duval", "FL", ["sfr"]))

    def test_other_errors_still_raise(self):
        import market_packet
        from datasift_account import CRMError
        with patch.object(market_packet, "_map_count", side_effect=[500, CRMError("HTTP 500 on POST /properties/search/")]):
            with self.assertRaises(CRMError):
                market_packet.sees_off_market_score(object(), "Duval", "FL", ["sfr"])


def _sale(buyer: str, *flags: str, score: int = 0) -> dict:
    return {"buyer_id": buyer, "investor_off_market_score": score,
            "distressor_data": {code: {"is_active": True} for code in flags}}


class BuyBox(unittest.TestCase):
    def test_year_range_is_average_plus_minus_25_and_never_the_last_10_years(self):
        import market_packet
        self.assertEqual({k: market_packet.year_range([1960, 1970, 1980], 2026)[k] for k in ("low", "high")},
                         {"low": 1945, "high": 1995})
        self.assertEqual(market_packet.year_range([2000, 2010], 2026)["high"], 2016)

    def test_sqft_range_rounds_down_to_250(self):
        import market_packet
        box = market_packet.sqft_range(list(range(900, 2600, 10)))
        self.assertEqual((box["low"], box["high"], box["in_filter"]), (1000, 2250, False))

    def test_pyramid_ranks_fewest_doors_first_and_expands_outward(self):
        import market_packet
        rows = ([_sale(f"a{i}", "is_high_equity", "is_absentee_owners") for i in range(30)]
                + [_sale(f"h{i}", "is_high_equity") for i in range(50)]
                + [_sale("same", "is_absentee_owners") for _ in range(5)]
                + [_sale(f"n{i}") for i in range(15)])
        records = {"": 10_000, "is_high_equity": 5_000, "is_absentee_owners": 1_500,
                   "is_absentee_owners,is_high_equity": 5_900}
        out = market_packet.stack_situations(
            rows, lambda extra: records[extra.get("distressors_include", "")], {"value_min": 1},
            score_unlocked=False,
        )
        self.assertEqual(out["base"]["investor_sales"], 100)
        # Absentee has fewer doors per sale (1500/35 = 42.9) than High equity (5000/80 = 62.5)
        self.assertEqual([s["layers"][0] for s in out["situations"]], ["Absentee", "High equity"])
        self.assertEqual(out["situations"][0]["unique_buyers"], 31)
        self.assertEqual([r["layers"] for r in out["stack"]], [["Absentee"], ["Absentee", "High equity"]])
        wide = out["stack"][1]
        self.assertEqual((wide["records"], wide["investor_sales"], wide["unique_buyers"]), (5_900, 85, 81))
        self.assertEqual((wide["records_share"], wide["sales_share"]), ("59.0%", "85.0%"))
        self.assertEqual(wide["siftmap_filters"]["distressors_include_min_match"], 1)
        self.assertEqual(wide["siftmap_filters"]["value_min"], 1)
        self.assertNotIn("siftmap_filters", out["situations"][0])

    def test_buckets_are_mutually_exclusive_and_track_equity_ai_score(self):
        import market_packet
        rows = ([_sale(f"v{i}", "is_vacant_property", "is_high_equity") for i in range(10)]
                + [_sale(f"s{i}", "is_high_equity", "is_absentee_owners", "is_tired_landlord") for i in range(12)]
                + [_sale(f"o{i}", "is_high_equity", "is_absentee_owners") for i in range(12)]
                + [_sale(f"e{i}", "is_high_equity", score=55 if i < 6 else 10) for i in range(12)])
        out = market_packet.stack_situations(rows, lambda _extra: 500, {}, score_unlocked=False)
        by_name = {b["layers"][0].split(" (")[0]: b for b in out["buckets"]}
        self.assertEqual(by_name["Vacant"]["investor_sales"], 10)
        self.assertEqual(by_name["Stacked"]["investor_sales"], 12)
        self.assertEqual(by_name["Ouchies"]["investor_sales"], 12)
        self.assertEqual(by_name["Equity only"]["investor_sales"], 12)
        self.assertEqual(by_name["Equity only"]["sold_ai_score_40_plus"], 6)
        self.assertEqual(by_name["Stacked"]["siftmap_filters"]["extra_equity_percent_min"], market_packet.EQUITY_MIN)
        self.assertEqual(by_name["Stacked"]["siftmap_filters"]["distressors_exclude"], "is_vacant_property")

    def test_event_situations_are_ranked_never_stacked(self):
        import market_packet
        rows = ([_sale(f"f{i}", "is_final_judgment", "is_high_equity") for i in range(40)]
                + [_sale(f"h{i}", "is_high_equity") for i in range(60)])
        records = {"": 9_000, "is_high_equity": 4_000, "is_final_judgment": 50,
                   "is_high_equity,is_final_judgment": 40}
        out = market_packet.stack_situations(
            rows, lambda extra: records[extra.get("distressors_include", "")], {}, score_unlocked=False,
        )
        judgment = next(s for s in out["situations"] if s["codes"] == ["is_final_judgment"])
        self.assertTrue(judgment["turns_over"])
        self.assertEqual([r["codes"] for r in out["stack"]], [["is_high_equity"]])

    def test_score_layer_only_when_unlocked(self):
        import market_packet
        rows = [_sale(f"s{i}", "is_absentee_owners", score=60) for i in range(20)]
        locked = market_packet.stack_situations(rows, lambda extra: 100, {}, score_unlocked=False)
        self.assertNotIn(market_packet.SCORE_LAYER, {s["codes"][0] for s in locked["situations"]})
        unlocked = market_packet.stack_situations(rows, lambda extra: 100, {}, score_unlocked=True)
        self.assertIn(market_packet.SCORE_LAYER, {s["codes"][0] for s in unlocked["situations"]})


class PdfClaim(unittest.TestCase):
    def test_failed_pdf_upload_drops_the_documents_claim(self):
        uw = _load_skill("Skills/sales/underwrite/scripts/underwrite.py", "test_uw_post")
        note = "Underwrite: 1 A St\nReport: Underwrite 1-a-st.pdf on Documents.\n- Roma"
        account = type("A", (), {
            "upload_document": lambda self, *a, **k: (_ for _ in ()).throw(uw.CRMError("Presign did not return an object.")),
            "add_note": lambda self, uuid, text, commit: {"ok": True},
            "add_tag": lambda self, uuids, tags, commit: {"ok": True},
        })()
        with patch.object(uw, "Account", return_value=account):
            writes, final = uw._post("uuid", True, "full", {"rehab_tier": "medium"}, note, Path("x.pdf"), "Underwrite 1-a-st.pdf")
        self.assertFalse(writes[0]["ok"])
        self.assertIn("did not upload", final)
        self.assertNotIn("on Documents", final)
        self.assertTrue(all(w["ok"] for w in writes[1:]))


def _load_skill(relative, name):
    spec = importlib.util.spec_from_file_location(name, ROOT / relative)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DocumentUpload(unittest.TestCase):
    def test_record_without_numeric_id_still_uploads_by_uuid(self):
        import tempfile

        import datasift_account as ds

        uuid = "7415246f-bc30-44b8-aac3-a48257820a81"
        posted = []
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / "report.pdf"
            pdf.write_bytes(b"%PDF-1.3 test")
            account = ds.Account.__new__(ds.Account)
            with patch.object(ds.Account, "record", lambda self, r: {"uuid": uuid, "dataflik_id": 29117066}), \
                    patch.object(ds.Account, "_get", lambda self, path: {"storage_key": "k", "presigned_post": {"url": "u"}}), \
                    patch.object(ds.Account, "_post_presigned_file", staticmethod(lambda *a: None)), \
                    patch.object(ds.Account, "_call", lambda self, method, path, body=None, **k: posted.append((path, body)) or {"uuid": "d1"}):
                out = account.upload_document(uuid, str(pdf), commit=True)
        self.assertTrue(out["commit"])
        self.assertEqual(posted[0][0], f"{ds.API}/property/{uuid}/document/")
        self.assertNotIn("prop", posted[0][1])
        self.assertEqual(posted[0][1]["storage_key"], "k")


class Drain(unittest.TestCase):
    def test_draining_lane_stops_claiming_and_waits_for_running_jobs(self):
        import asyncio

        from app import dispatcher

        finished = []

        async def job():
            await asyncio.sleep(0.05)
            finished.append(True)

        async def scenario():
            dispatcher._drain = asyncio.Event()
            claimed = []

            def claim_batch(agents, worker, free, foreground=None):
                claimed.append(free)
                return [] if claimed[1:] else [{"id": "t1", "claimed_by": "c1", "target_agent": "atlas"}]

            def handle(agent, task):
                dispatcher._begin_drain()
                return job()

            with patch.object(dispatcher.bus, "claim_batch", claim_batch), \
                    patch.object(dispatcher, "handle", handle), \
                    patch.object(dispatcher, "load_agents", lambda: {"atlas": object()}):
                await asyncio.wait_for(dispatcher._lane("work", 2, foreground=False), 2)
            return claimed

        try:
            claimed = asyncio.run(scenario())
        finally:
            dispatcher._drain = None
        self.assertEqual(claimed, [2])
        self.assertEqual(finished, [True])


class Wiring(unittest.TestCase):
    def test_owners_carry_their_playbooks(self):
        agents = load_agents()
        self.assertIn("underwrite", agents["roma"].playbooks)
        self.assertIn("market-analysis", agents["atlas"].playbooks)
        for agent in agents.values():
            self.assertEqual(missing_playbooks(agent), [])
        prompt = runner._playbooks(agents["roma"])
        self.assertIn("# Your playbooks", prompt)
        self.assertIn("playbooks/underwrite.md", prompt)

    def test_pdf_bytes_skip_phone_masking(self):
        blob = "NTU1LTEyMy00NTY3"
        out = privacy.mask_phones({"_attach_files": [{"name": "x.pdf", "content_b64": blob}], "text": "555-123-4567"})
        self.assertEqual(out["_attach_files"][0]["content_b64"], blob)
        self.assertNotEqual(out["text"], "555-123-4567")


class PropertyIdentityAndApproval(unittest.TestCase):
    def test_deal_packet_separates_cities_and_units_and_reuses_repeat(self):
        import json
        import tempfile
        raleigh = "100 Sample Street, Raleigh, NC 27601"
        tampa = "100 Sample Street, Tampa, FL 33602"
        unit_a = "100 Sample Street, Apt 1, Raleigh, NC 27601"
        unit_b = "100 Sample Street, Apt 2, Raleigh, NC 27601"
        self.assertNotEqual(deal_packet.key(raleigh), deal_packet.key(tampa))
        self.assertNotEqual(deal_packet.key(unit_a), deal_packet.key(unit_b))
        with tempfile.TemporaryDirectory() as tmp:
            with patch.object(deal_packet, "CACHE", Path(tmp)):
                deal_packet.save(raleigh, "comps", {
                    "ok": True, "crm_uuid": "raleigh-id", "arv": {"anchor_value": 250000},
                    "subject": {"formatted": raleigh, "city": "Raleigh", "state": "NC", "zip": "27601"},
                })
                self.assertEqual(deal_packet.load(tampa), {})
                self.assertEqual(deal_packet.load(unit_b), {})
                self.assertEqual(deal_packet.load(raleigh)["comps"]["crm_uuid"], "raleigh-id")
                # Legacy ambiguous entry without saved_address or subject.formatted is rejected.
                legacy = Path(tmp) / f"{deal_packet.key(tampa)}.json"
                legacy.write_text(json.dumps({"comps": {"ok": True, "crm_uuid": "bad", "saved_at": 9999999999}}))
                self.assertEqual(deal_packet.load(tampa), {})

    def test_conflicting_subject_never_posts_fresh_or_cached(self):
        import json
        import tempfile
        import time
        from types import SimpleNamespace
        uw = _load_skill("Skills/sales/underwrite/scripts/underwrite.py", "test_uw_identity")
        tampa = "12 Example Way, Tampa, FL 33601"
        raleigh = "12 Example Way, Raleigh, NC 27601"
        writes: list = []
        account = SimpleNamespace(
            add_note=lambda uuid, text, commit: writes.append(("note", uuid)) or {"ok": True},
            add_tag=lambda uuids, tags, commit: writes.append(("tag", uuids[0])) or {"ok": True},
            upload_document=lambda *a, **k: writes.append(("pdf", a[0])) or {"ok": True},
        )

        def comps_for(subject_addr, crm):
            return {**COMPS, "ok": True, "crm_uuid": crm,
                    "subject": {**COMPS["subject"], "formatted": subject_addr, "zip": subject_addr[-5:]}}

        def run(comps_result, rehab_subject=None):
            fake = {
                "real-estate-comping": SimpleNamespace(run_safely=lambda address, **k: comps_result),
                "rehab-estimator": SimpleNamespace(
                    run_safely=lambda address, **k: {**REHAB, "ok": True, "subject": rehab_subject or {"label": address}}),
            }
            with patch.object(uw, "_sibling", lambda skill, script: fake[skill]), \
                 patch.object(uw, "Account", return_value=account):
                return uw.run_safely(tampa, mode="quick", post=True)

        with tempfile.TemporaryDirectory() as tmp, patch.object(deal_packet, "CACHE", Path(tmp)):
            for _ in range(2):
                out = run(comps_for(raleigh, "raleigh-id"))
                self.assertFalse(out["ok"])
                self.assertEqual(out["step"], "comps")
                self.assertEqual(deal_packet.load(tampa), {})
            # A cache file written before the fix: saved under Tampa, subject Raleigh.
            (Path(tmp) / f"{deal_packet.key(tampa)}.json").write_text(json.dumps({"comps": {
                **comps_for(raleigh, "raleigh-id"), "saved_address": tampa, "saved_at": time.time()}}))
            self.assertEqual(deal_packet.load(tampa), {})
            out = run(comps_for(raleigh, "raleigh-id"))
            self.assertFalse(out["ok"])
            # Rehab supplying a Raleigh record ID is rejected too.
            out = run(comps_for(tampa, None), {"label": raleigh, "crm_uuid": "raleigh-id"})
            self.assertFalse(out["ok"])
            self.assertEqual(out["step"], "rehab")
            # Two parts, two different records: nothing is posted.
            for cached in Path(tmp).glob("*.json"):
                cached.unlink()
            out = run(comps_for(tampa, "tampa-id"), {"label": tampa, "crm_uuid": "other-id"})
            self.assertTrue(out["ok"])
            self.assertIsNone(out["crm_uuid"])
            self.assertEqual(writes, [])
            # Control: the matching full address posts to its own record and is cached.
            for cached in Path(tmp).glob("*.json"):
                cached.unlink()
            out = run(comps_for(tampa, "tampa-id"))
            self.assertTrue(out["ok"])
            self.assertEqual(out["crm_uuid"], "tampa-id")
            self.assertEqual({w[1] for w in writes}, {"tampa-id"})
            self.assertTrue(writes)
            self.assertEqual(deal_packet.load(tampa)["comps"]["crm_uuid"], "tampa-id")

    def test_address_match_units_localities_and_notation(self):
        import address_match as am
        full = "12 Example Way Unit 2, Tampa, FL 33601"
        self.assertEqual(am.compare(full, "12 Example Way #2, Tampa, Florida 33601"), "match")
        self.assertEqual(am.compare(full, "12 Example Way Apt 2, Tampa, FL 33601-1234"), "match")
        self.assertEqual(am.compare(full, "12 Example Way Unit 3, Tampa, FL 33601"), "conflict")
        self.assertEqual(am.compare(full, "12 Example Way, Tampa, FL 33601"), "unknown")
        self.assertEqual(am.compare(full, "12 Example Way Unit 2"), "unknown")
        self.assertEqual(am.compare("12 Example Way", "12 Example Way, Tampa, FL 33601"), "match")
        self.assertEqual(am.compare("12 Example Street", "12 Example St, Tampa, FL"), "match")
        self.assertEqual(am.compare("12 Example Way, Tampa", "12 Example Way, Raleigh, NC"), "conflict")

    def test_direct_grants_bind_full_address(self):
        op = {**OPERATOR, "text": "Underwrite 100 Sample Street, Raleigh, NC 27601"}
        self.assertEqual(jobs.direct_grants(op, {"address": "100 Sample Street, Raleigh, NC 27601"}, "underwrite"),
                         ["commit_map", "post"])
        self.assertEqual(jobs.direct_grants(op, {"address": "100 Sample Avenue, Raleigh, NC 27601"}, "underwrite"), [])
        self.assertEqual(jobs.direct_grants(op, {"address": "100 Sample Street, Tampa, FL 33602"}, "underwrite"), [])
        self.assertEqual(jobs.direct_grants(
            {**OPERATOR, "text": "Underwrite 100 Sampleton Street, Raleigh, NC 27601"},
            {"address": "100 Sample Street, Raleigh, NC 27601"}, "underwrite",
        ), [])
        self.assertEqual(jobs.direct_grants(
            {**OPERATOR, "text": "underwrite 100 sample street raleigh nc 27601"},
            {"address": "100 Sample Street, Raleigh, NC 27601"}, "underwrite",
        ), ["commit_map", "post"])

    def test_direct_grants_need_every_unit_city_and_zip_the_operator_typed(self):
        def grants(said, tool_address):
            return jobs.direct_grants({**OPERATOR, "text": said}, {"address": tool_address}, "underwrite")

        said = "Underwrite 12 Example Way Unit 2, Tampa, FL 33601"
        for dropped in ("12 Example Way", "12 Example Way, Tampa, FL 33601", "12 Example Way Unit 2",
                        "12 Example Way Unit 2, Tampa, FL", "12 Example Way Unit 3, Tampa, FL 33601",
                        "12 Example Way Unit 2, Orlando, FL 33601"):
            self.assertEqual(grants(said, dropped), [], dropped)
        for same in ("12 Example Way Unit 2, Tampa, FL 33601", "12 Example Way #2, Tampa, FL 33601",
                     "12 Example Way Apt. 2, Tampa, Florida 33601", "12 Example Way, Unit 2, Tampa, FL 33601-0001"):
            self.assertEqual(grants(said, same), ["commit_map", "post"], same)
        self.assertEqual(grants("underwrite 12 example way #2 tampa fl 33601 please", "12 Example Way Apt 2, Tampa, FL 33601"),
                         ["commit_map", "post"])
        self.assertEqual(grants("Underwrite 12 Example Way, 33601", "12 Example Way, Tampa, FL"), [])
        self.assertEqual(grants("Underwrite 12 Example Way", "12 Example Way"), ["commit_map", "post"])
        self.assertEqual(grants("Underwrite 12 Example Way, don't post it", "12 Example Way"), ["commit_map"])


if __name__ == "__main__":
    unittest.main()
