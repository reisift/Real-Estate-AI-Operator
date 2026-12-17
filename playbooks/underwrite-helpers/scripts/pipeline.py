#!/usr/bin/env python3
"""
pipeline.py — Florida Cash Real Estate Underwriting Pipeline
============================================================
Orchestrates the full underwriting workflow for a single property address.
Each step reads from and writes to deal.json in the deal folder.
The pipeline can be run end-to-end or restarted from any step.

Usage:
    python pipeline.py "9289 92nd Way N, Pinellas Park, FL 33782"
    python pipeline.py "123 Main St, Tampa, FL" --steps 5,6,7,8,9
    python pipeline.py "123 Main St, Tampa, FL" --deal-dir ./Reports/123-main-st

Step Map:
    1  CRM Lookup (DataSift)          → seller_intel, capex_assessment (partial)
    2  Assessor Cross-Check           → subject_property (authoritative GLA, owner, taxes)
    25 GLA Anomaly Guard              → halt if subject GLA is wildly out-of-band vs zip
    3  Open-Source Comps              → comps[], comp_analysis, arv_calculation
    4  SiftMap Buyer Sweep            → buyers[], flip comp enrichment, wholesale_anchor
    5  Rehab Scenarios + Estimate     → rehab_scenario_matrix, rehab_estimate (if avail)
    6  Offer Math (pure Python)       → offer_analysis, holding_costs, property_debts totals
    7  Auto-Generate Caveats          → caveats[]
    8  Deal Snapshot & Offer Ladder   → deal_snapshot, flipper_margin, wholesale_exit, offer_ladder,
                                         rehab_scenarios, capex_breakdown, close_and_list
    9  Render HTML Report             → report.html
"""

import json
import os
import re
import sys
import argparse
import subprocess
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode, quote

# Steps 1 and 4 used to be browser-driven — they're now API-first via the REISift
# internal JWT session (dossier.py + buyer_finder.py). Step 2 (assessor) still reads
# from the county appraiser's website via browser automation or the agent's manual
# entry, since no uniform API exists across Florida counties.


# ─── Pipeline Tunables (update mode + timeouts) ───────────────────────────────
# Keep these at the top so calibration is obvious. Tyler's rule (April 2026):
# "if we ran it not within seven days, then we should re-run it."
COMPS_STALE_DAYS_THRESHOLD = 7        # comps older than this trigger a re-run in update mode
ASSESSOR_STALE_DAYS_THRESHOLD = 30    # assessor data rarely changes — tolerate stale longer
ASSESSOR_TIMEOUT_SECONDS = 180        # soft timeout for Step 2; logs a caveat if exceeded


# ─── Canonical Deal Schema ─────────────────────────────────────────────────────
# This is the single source of truth for all field names.
# Every pipeline step reads from and writes to a deal dict matching this schema.
# Null values are acceptable everywhere — the renderer displays them as "—".

DEAL_SCHEMA = {
    "meta": {
        "address": "",
        "created_at": "",
        "last_updated": "",
        "pipeline_steps_completed": [],
        "pipeline_version": "2.0",
        # Per-step completion timestamps (used by update-mode staleness checks)
        # Shape: {"<step_num>": {"started_at": ISO, "completed_at": ISO, "duration_s": float}}
        "step_timings": {},
        # Convenience flat timestamps (readable + easy to reference from skills)
        "datasift_pulled_at": "",
        "assessor_pulled_at": "",
        "comps_pulled_at":    "",
        # Mode the pipeline last ran in: "full" | "update" | "partial"
        "run_mode": "full"
    },

    # ── Subject Property (Step 2 is authoritative source for all fields) ──────
    "subject_property": {
        "address": "",
        "city": "",
        "state": "FL",
        "zip": "",
        "county": "",
        "beds": None,
        "baths": None,
        "gla": None,            # Assessor GLA is authoritative — use this for all PPSF math
        "year_built": None,
        "lot_size_sqft": None,
        "property_type": "Single Family",
        "legal_owner": "",
        "homestead": None,
        "last_sale_price": None,
        "last_sale_date": ""
    },

    # ── Seller Intel (Step 1: DataSift CRM) ──────────────────────────────────
    "seller_intel": {
        "asking_price": None,
        "target_price": None,           # Tyler's target offer, if known upfront
        "motivation_level": "unknown",  # high / medium / low / unknown
        "occupancy": "unknown",         # vacant / tenant / owner / unknown
        "call_history_summary": "",
        "title_flags": [],              # e.g. ["probate", "lien", "open_permit"]
        "contact_notes": "",
        "other_properties": "",         # seller has other properties they may sell
        "reisift_property_id": "",      # captured from CRM record URL

        # Lead-management fields (Step 1 — from DataSift detail + activity log)
        "property_status": "",          # CRM pipeline stage: Qualified / Hot / Warm / Cold / sold / new_lead
        "assignee": "",                 # e.g. "Quinton Taylor" — who manages this lead
        "assignee_uuid": "",            # CRM user UUID, for writeback
        "last_contact": "",             # ISO timestamp of the most recent activity event
        "last_contact_type": "",        # event type of the last event (owner.call.answered, etc.)
        "activity_summary": {           # roll-up from dossier.summarize_activity_log()
            "total_events": 0,
            "calls": 0,
            "sms": 0,
            "status_changes": 0,
            "messages": 0,
            "card_moves": 0,
            "exports": 0,
        },
        "recent_activity": [],          # last N events (trimmed, for quick scan)

        # Used by the future "underwriting update" mode to decide when to re-comp
        "datasift_last_pulled_at": "",  # ISO timestamp of when Step 1 ran
    },

    # ── Property Debts (Steps 1+2 — deducted from MAO dollar-for-dollar) ─────
    "property_debts": {
        "back_taxes": None,
        "mortgage_arrears": None,
        "code_enforcement_liens": None,
        "unpermitted_work_cost": None,
        "probate_estate_costs": None,
        "hoa_arrears": None,
        "other": None,
        "total_encumbrances": None,     # sum of all above; computed in Step 6
        "notes": "",
        "confirmed": False              # False = unconfirmed; show contingency caveat
    },

    # ── CapEx Assessment (Steps 1+2+5 — condition data from CRM/assessor) ────
    "capex_assessment": {
        "roof":         {"condition": "unknown", "age_years": None, "notes": ""},
        "hvac":         {"condition": "unknown", "age_years": None, "notes": ""},
        "water_heater": {"condition": "unknown", "age_years": None, "notes": ""},
        "plumbing":     {"condition": "unknown", "age_years": None, "notes": ""},
        "electrical":   {"condition": "unknown", "age_years": None, "notes": ""},
        "junk_removal": {"estimated_cost": None, "notes": ""},
        "estimated_capex_cost": None    # total expected capex spend (separate from rehab)
    },

    # ── Comparable Sales (Step 3: Redfin/Zillow + Step 4: SiftMap enrichment) ─
    # Each comp is a dict. Required fields listed below.
    "comps": [
        # {
        #   "address": "",
        #   "sale_date": "",              # YYYY-MM-DD
        #   "sale_price": null,
        #   "gla": null,
        #   "beds": null,
        #   "baths": null,
        #   "year_built": null,
        #   "ppsf": null,
        #   "list_date": "",
        #   "days_on_market": null,
        #   "distance_miles": null,
        #   "source": "redfin|zillow|siftmap",
        #
        #   -- Comp classification (As-Is / ARV / Wholesale) --
        #   "comp_type": "as_is|arv|wholesale",
        #   "sub_type": "rental_cash|rental_financed|brrr|post_flip_llc|high_owner_occupant|low_mls_sale",
        #   "financing_type": "cash|financed|unknown",
        #
        #   -- Flip enrichment (from SiftMap History tab) --
        #   "is_flip": false,
        #   "prior_purchase_price": null,
        #   "prior_purchase_date": "",
        #   "prior_purchase_ppsf": null,
        #
        #   -- Adjustments --
        #   "total_adjustments": null,
        #   "adjusted_value": null
        # }
    ],

    # ── Comp Analysis (Step 3 — derived from comps) ───────────────────────────
    "comp_analysis": {
        "as_is": {
            "count": None,
            "median_ppsf": None,
            "cash_count": None,
            "financed_count": None,
            "ppsf_range": {"low": None, "high": None}
        },
        "arv": {
            "count": None,
            "median_ppsf": None,
            "post_flip_count": None,
            "owner_occupant_count": None,
            "ppsf_range": {"low": None, "high": None}
        },
        "wholesale": {
            "ppsf": None,
            "value": None,
            # Source options:
            #   "pre_flip_purchase_price" — from SiftMap History tab (best)
            #   "brrr_purchase"           — BRRR investor acquisition price
            #   "55pct_formula"           — fallback: ARV × 55%
            "source": "",
            "comp_count": None          # how many real data points drove this
        }
    },

    # ── ARV Calculation (Steps 3+4) ───────────────────────────────────────────
    "arv_calculation": {
        "as_is_ppsf": None,                 # As-Is median PPSF
        "arv_ppsf": None,                   # ARV median PPSF
        "market_premium_pct": None,         # (ARV - As-Is) / As-Is × 100
        "wholesale_anchor_ppsf": None,      # investor buy-price PPSF
        "wholesale_anchor_value": None,     # wholesale_anchor_ppsf × GLA
        "wholesale_anchor_source": "",
        "subject_gla": None,
        "base_arv": None,                   # renovated_ppsf × GLA
        "feature_adjustments": None,        # bed/bath/garage/lot deltas
        "final_arv": None,
        "confidence_level": "",             # high / medium / low
        "confidence_band_pct": None,
        "as_is_value": None,                # ARV - rehab_mid_buffered (seller framing tool)
        "median_dom_comp_set": None,
        "active_listings_ceiling_flag": False,
        "active_listings_ceiling_notes": ""
    },

    # ── Market Overview (Step 3) ──────────────────────────────────────────────
    "market_overview": {
        "avg_dom": None,
        "median_dom": None,
        "sale_to_list_ratio": None,
        "active_listings_at_arv": None,
        "market_trend": ""              # appreciating / stable / declining
    },

    # ── Rehab (Step 5) ────────────────────────────────────────────────────────
    # Detailed line-item estimate (if condition data available via rehab-estimator skill)
    "rehab_estimate": None,
    "wholetail_estimate": None,

    # Scenario matrix — always computed (Step 5)
    "rehab_scenario_matrix": {
        "lipstick": {
            "ppsf": 15,
            "label": "Lipstick / Cosmetic",
            "covers": "Paint, hardware, fixtures, clean, landscaping",
            "base_cost": None,
            "buffered_cost": None,          # base × 1.10 (10% contingency)
            "mao": None,
            "rehabber_all_in": None,
            "all_in_pct_arv": None
        },
        "medium": {
            "ppsf": 25,
            "label": "Medium Rehab",
            "covers": "Kitchen update, bath refresh, flooring, paint, fixtures",
            "base_cost": None,
            "buffered_cost": None,
            "mao": None,
            "rehabber_all_in": None,
            "all_in_pct_arv": None
        },
        "full_gut": {
            "ppsf": 50,
            "label": "Full Gut",
            "covers": "Full renovation: kitchen, baths, flooring, roof/HVAC/electrical/plumbing",
            "base_cost": None,
            "buffered_cost": None,
            "mao": None,
            "rehabber_all_in": None,
            "all_in_pct_arv": None
        }
    },

    # ── Holding Cost Model (Step 6 — pure Python) ────────────────────────────
    "holding_costs": {
        "hold_period_months": None,
        "rehab_period_months": 3,
        "dom_based_sell_months": None,
        "monthly_financing_cost": None,
        "total_financing_cost": None,
        "monthly_carrying_cost": 400,
        "total_carrying_cost": None,
        "total_holding_cost": None,
        "buying_costs_pct": 0.02,
        "selling_costs_pct": 0.09,
        "interest_rate_annual": 0.12,
        "points_pct": 0.02
    },

    # ── Offer Analysis (Step 6 — pure Python) ────────────────────────────────
    "offer_analysis": {
        "conservative_mao": None,      # ARV×70% - mid_rehab - $15K
        "stretch_mao": None,           # ARV×70% - mid_rehab - $10K
        "adjusted_mao": None,          # conservative_mao - total_encumbrances
        "rental_tier_mao": None,       # as_is_value×70% - lipstick_buffered - $15K
        "wholesale_tier_mao": None,    # wholesale_anchor_value - $15K
        "opening_offer": None,         # 5% below adjusted_mao, rounded to nearest $1K
        "seller_ask": None,
        "seller_gap_dollars": None,
        "seller_gap_pct": None,
        "seller_gap_signal": "",       # green / yellow / red
        "recommended_exit": "",        # wholesale / flip / close_and_list / pass
        "flip_net_profit": None,
        "flip_roi_pct": None,
        "flipper_profit_target_pct": 0.20,  # 20% of ARV is flipper's minimum
        "close_and_list_opportunity": False,
        "close_and_list_net": None,
        "close_and_list_threshold": 1.5
    },

    # ── Buyers (Step 4 — SiftMap) ─────────────────────────────────────────────
    "buyers": [
        # {
        #   "name": "",
        #   "type": "flipper|landlord|developer",
        #   "last_purchase_address": "",
        #   "last_purchase_date": "",
        #   "last_purchase_price": null,
        #   "last_purchase_ppsf": null,
        #   "properties_in_area": null,
        #   "notes": ""
        # }
    ],

    # ── Close-and-List (Step 4 — optional) ───────────────────────────────────
    "close_and_list": {
        # Populated if evidence shows investors buying and relisting as-is.
        # Triggers the Close-and-List section in the report.
        # "list_price": null,
        # "transaction_costs_pct": 0.055,
        # "holding_months": null,
        # "net_proceeds": null,
        # "vs_wholesale_fee": null,
        # "signal": ""     # strong / moderate / weak
    },

    # ── Caveats (Step 7 — auto-generated) ────────────────────────────────────
    "caveats": []
}


# ─── Step Functions ────────────────────────────────────────────────────────────

def step1_datasift_lookup(deal: dict) -> dict:
    """
    Step 1: CRM Lookup (DataSift / REISift) — API-first via dossier.py

    Tool: Shared/clients/dossier.py → build_dossier(address)

    The REISift internal API is reachable with the stored JWT session. The
    dossier orchestrator runs the CRM-anchored flow (Flow A) by default and
    falls back to a cold SiftMap lookup (Flow B) when the address isn't in
    the CRM. Browser automation is a LAST-RESORT fallback only when the API
    auth is dead.

    Populates:
      deal["seller_intel"]
        - call history, motivation, occupancy, title flags, phones
        - property_status         — CRM pipeline stage (Qualified/Hot/Warm/Cold/...)
        - assignee                — teammate name currently assigned the lead
        - assignee_uuid           — for writeback at Step 7
        - last_contact            — ISO timestamp of most recent activity
        - last_contact_type       — event type (owner.call.completed, etc.)
        - activity_summary        — rollup counts (calls/sms/status_changes/
                                    messages/card_moves/exports) + last event
        - recent_activity         — trimmed activity-log list for the report
        - datasift_last_pulled_at — timestamp the dossier was retrieved
                                    (consumed by Step 2's stale-comps check)
      deal["capex_assessment"]    — condition signals from call notes (keyword scan)
      deal["property_debts"]      — tax delinquent value from CRM record
      deal["subject_property"]    — partial beds/baths/sqft/year (Step 2 is authoritative)
    """
    print("  → Run: datasift-record-lookup skill (API via dossier.py)")
    print("  → Parse Lead Management: status, assignee, last contact")
    print("  → Parse Activity Log: roll up call/sms/status/message counts")
    print("  → Parse Message Board: condition, capex, debts, motivation")
    print("  → Parse Custom Fields: team-entered underwriting data")
    print("  → Parse SiftMap panel: beds/baths/sqft/year/AI scores/tags")
    # [SKILL HOOK — datasift-record-lookup populates seller_intel from dossier dict]
    return deal


def step2_assessor_lookup(deal: dict) -> dict:
    """
    Step 2: County Assessor Cross-Check
    Tool: Browser automation → county appraiser website

    Populates (authoritative — overrides SiftMap on conflicts):
      deal["subject_property"]["gla"]          — AUTHORITATIVE sqft (use for all PPSF math)
      deal["subject_property"]["legal_owner"]
      deal["subject_property"]["year_built"]
      deal["subject_property"]["beds"] / ["baths"]
      deal["subject_property"]["lot_size_sqft"]
      deal["subject_property"]["last_sale_price"] / ["last_sale_date"]
      deal["property_debts"]["back_taxes"]      — from tax delinquency records

    Florida county appraisers:
      Hillsborough (Tampa):    https://www.hcpafl.org
      Pinellas (St Pete):      https://www.pcpao.gov
      Orange (Orlando):        https://www.ocpafl.org
      Duval (Jacksonville):    https://www.coj.net/departments/property-appraiser
      Miami-Dade:              https://www.miamidade.gov/pa
      Broward:                 https://www.bcpa.net
    """
    print("  → Navigate to county assessor for subject county")
    print("  → Search by address; confirm GLA, year built, owner, tax status, sale history")
    print("  → Use assessor GLA as authoritative source if different from SiftMap")
    # [BROWSER AUTOMATION HOOK]
    return deal


class ManualReviewRequired(Exception):
    """
    Raised when the pipeline cannot auto-value a deal and a Manual Review
    document should be generated in place of the standard PDF report.

    Caught by run_pipeline, which writes MANUAL_REVIEW.html/pdf into the
    deal folder and exits cleanly instead of completing Steps 4–9.
    """
    def __init__(self, trigger: str, reasons: list, waterfall_rungs=None):
        self.trigger = trigger                   # "structural_anomaly" | "zero_comps"
        self.reasons = reasons
        self.waterfall_rungs = waterfall_rungs
        super().__init__(f"Manual review required ({trigger})")


def step2_5_structural_guard(deal: dict) -> dict:
    """
    Step 2.5: Structural Anomaly Guard — pre-comp, pure Python, slim.

    Only trips on a STRUCTURAL signal that invalidates single-family PPSF
    comping at the source:

      - buildings_count >= 2  → multi-building config (duplex, SFH + ADU,
                                house + garage apartment). The reported GLA
                                combines structures and breaks SFH comping.

    Statistical GLA / lot-size checks against a zip-wide median are no
    longer run here — zips span multiple neighborhoods with very different
    product sizes, so the zip median is a noisy denominator. The comp-set
    sanity check (Step 3.5) handles GLA drift against the actual comp pool.

    If this guard trips → raises ManualReviewRequired; run_pipeline writes
    a Manual Review doc and exits the pipeline cleanly.
    """
    from gla_anomaly_check import structural_anomaly_check

    sp = deal.get("subject_property", {})
    buildings = sp.get("buildings_count")   # populated by Step 1/2 (SiftMap / assessor)

    result = structural_anomaly_check(buildings)
    deal.setdefault("meta", {})["manual_review"] = result

    if result["anomaly"]:
        print(f"  ✗ STRUCTURAL ANOMALY — {len(result['reasons'])} rule(s) tripped:")
        for r in result["reasons"]:
            print(f"     · {r}")
        print(f"  → {result['recommendation']}")
        raise ManualReviewRequired(
            trigger="structural_anomaly",
            reasons=result["reasons"],
        )
    else:
        if buildings is not None:
            print(f"  ✓ No structural anomaly (buildings_count={buildings}) — proceed to comping")
        else:
            print("  ✓ No structural anomaly (buildings_count not reported) — proceed to comping")
    return deal


def step3_5_comp_set_sanity(deal: dict) -> dict:
    """
    Step 3.5: Comp-Set Sanity Check — post-comp, against the ACTUAL comp set.

    Runs after the comp waterfall (Step 3) returns comps. Compares the subject
    against the median GLA and lot size of the comp pool itself — not a
    zip-wide median. Since the waterfall already filters by sqft ±, this
    should normally pass; when it trips it usually means the waterfall had
    to widen into county-scope and pulled a different product class.

    This step does NOT halt the pipeline. It logs sanity flags to the deal's
    caveats list so the final report's Caveats section can surface them.

    If Step 3 returned zero comps, that's handled upstream (raises
    ManualReviewRequired(trigger="zero_comps")) — we don't reach here.
    """
    from gla_anomaly_check import comp_set_sanity_check

    sp = deal.get("subject_property", {})
    gla      = sp.get("gla")
    lot_sqft = sp.get("lot_size_sqft")
    comps    = deal.get("comps") or []

    if not gla:
        print("  ⚠ subject GLA missing — sanity check skipped")
        return deal

    result = comp_set_sanity_check(
        subject_gla=gla,
        subject_lot_sqft=lot_sqft,
        comps=comps,
    )

    # Persist the full sanity result so the report can render the ratios
    deal.setdefault("meta", {})["comp_set_sanity"] = result

    if result["sanity_ok"]:
        if result["comp_median_gla"]:
            print(
                f"  ✓ Subject sits inside the comp cohort "
                f"(subject {gla:,.0f} sf vs comp median "
                f"{result['comp_median_gla']:,.0f} sf, n={result['sample_size']})"
            )
        else:
            print("  ✓ Sanity check skipped (small comp sample)")
    else:
        print(f"  ⚠ Comp-set sanity flagged {len(result['flags'])} item(s):")
        for f in result["flags"]:
            print(f"     · {f}")
        # Surface to caveats for the report
        caveats = deal.setdefault("caveats", [])
        for f in result["flags"]:
            if f not in caveats:
                caveats.append(f)

    return deal


def step3_comps_open_source(deal: dict) -> dict:
    """
    Step 3: Comparable Sales — Redfin + Zillow (As-Is / ARV / Wholesale)
    Tool: real-estate-comping skill (browser automation)

    Populates:
      deal["comps"]                      — full comp list with comp_type, sub_type, financing, DOM
      deal["comp_analysis"]["as_is"]     — As-Is/Rental comps analysis
      deal["comp_analysis"]["arv"]       — Renovated/ARV comps analysis
      deal["comp_analysis"]["wholesale"] — Investor acquisition PPSF (Wholesale Anchor)
      deal["arv_calculation"]            — final_arv, as_is_ppsf, arv_ppsf
      deal["market_overview"]            — median_dom, active listings

    Key outputs from the comping skill:
      As-Is:      unrenovated sales; classify cash vs. financed
      ARV:        renovated sales; classify post-flip vs. owner-occupant
      Wholesale:  prior purchase prices of ARV flips before renovation

    Each comp must include:
      comp_type, sub_type, financing_type, days_on_market, ppsf
    """
    print("  → Run: real-estate-comping skill (As-Is / ARV / Wholesale method)")
    print("  → Pull As-Is (unrenovated) and ARV (renovated) comps from Redfin + Zillow")
    print("  → Check Zillow price history for pre-flip purchase prices (Wholesale Anchor)")
    print("  → Record DOM per comp; flag active listings at or below ARV")
    # [BROWSER AUTOMATION HOOK]
    return deal


def step4_siftmap_buyer_sweep(deal: dict) -> dict:
    """
    Step 4: SiftMap Buyer Sweep — API-first via buyer_finder.run_buyer_sweep()

    Tool: Acquisitions/Underwriter/scripts/buyer_finder.py

    Single sweep across flip + wholesale + wholetail investor transactions in
    the subject's zip. Each buyer is classified on two axes:

      1. tag_classifier() — primary strategy from txn_type + role
            acquirer:   Flipper | Wholesaler | Wholetailer
            end_buyer:  Investor End-Buyer | Wholesale Buyer (kept only if
                        the name looks like a business entity)

      2. classify_portfolio() — Tyler's portfolio-buyer filter
            ACTIVE_PORTFOLIO   → owns >3 properties AND bought in last 6mo
            PORTFOLIO_DORMANT  → owns >3 properties but hasn't bought recently
            None               → regular classification only

    Populates:
      deal["buyers"]         — ranked, tiered aggregate rows (one per entity)
      deal["buyer_sweep"]    — full sweep payload (raw_txns, summary, geo)

    Tiering (for dispositions outreach):
      TIER_1_HOT   — 3+ deals OR portfolio ≥10, ACTIVE_PORTFOLIO
                     entities with 3+ deals/≥10 portfolio auto-promote
      TIER_2_WARM  — 2 deals OR portfolio 5-9, or any ACTIVE_PORTFOLIO
      TIER_3_COLD  — single-deal buyers, small portfolio

    Ranking: deals desc → portfolio size desc → cash ratio desc → recency desc.
    """
    from buyer_finder import run_buyer_sweep

    sp = deal.get("subject_property", {})
    subject_addr = (
        sp.get("full_address")
        or sp.get("address")
        or deal.get("meta", {}).get("address")
        or deal.get("address")
        or ""
    )
    if not subject_addr:
        print("  ⚠ No subject address on deal — cannot run buyer sweep")
        return deal

    print(f"  → Resolving geo for {subject_addr}")
    sweep = run_buyer_sweep(subject_addr)

    deal["buyers"] = sweep["buyers"]
    deal.setdefault("meta", {})["buyer_sweep"] = {
        "geo":      sweep["geo"],
        "summary":  sweep["summary"],
        "raw_txns": sweep["raw_txns"],
    }

    s = sweep["summary"]
    print(
        f"  ✓ Buyer sweep complete — "
        f"{s['unique_entities']} entities across {s['total_transactions']} txns "
        f"({s['cash_transactions']} cash)"
    )
    print(
        f"     Active portfolio buyers: {s['active_portfolio_count']}  |  "
        f"Dormant: {s['dormant_portfolio_count']}"
    )
    tier_counts = s.get("tier_counts") or {}
    print(
        f"     Tiers — Hot: {tier_counts.get('TIER_1_HOT', 0)}  "
        f"Warm: {tier_counts.get('TIER_2_WARM', 0)}  "
        f"Cold: {tier_counts.get('TIER_3_COLD', 0)}"
    )
    return deal


def step5_rehab_and_scenarios(deal: dict) -> dict:
    """
    Step 5: Rehab Cost Estimation + Scenario Matrix
    Tool: rehab-estimator skill (if condition data available); scenario matrix always runs.

    Always computes: rehab_scenario_matrix (lipstick / medium / full_gut)
    Additionally computes: rehab_estimate (if CRM/photo/inspection data available)

    10% contingency buffer applied to all estimates.
    All MAO values in scenario matrix use mid_scenario (medium rehab) as default.
    """
    gla = deal["subject_property"].get("gla") or 0
    arv = deal["arv_calculation"].get("final_arv") or 0

    if not gla or not arv:
        print("  ⚠ GLA or ARV missing — scenario matrix will show nulls")

    for scenario_key, ppsf in [("lipstick", 15), ("medium", 25), ("full_gut", 50)]:
        base_cost     = gla * ppsf if gla else None
        buffered_cost = round(base_cost * 1.10, 0) if base_cost else None
        mao           = round((arv * 0.70) - buffered_cost - 15000, 0) if (arv and buffered_cost) else None
        all_in        = round((mao or 0) + (buffered_cost or 0), 0) if mao else None
        all_in_pct    = round(all_in / arv * 100, 1) if (all_in and arv) else None

        deal["rehab_scenario_matrix"][scenario_key].update({
            "base_cost":     round(base_cost, 0) if base_cost else None,
            "buffered_cost": buffered_cost,
            "mao":           mao,
            "rehabber_all_in": all_in,
            "all_in_pct_arv":  all_in_pct
        })

    print(f"  ✓ Scenario matrix computed (GLA: {gla:,.0f} SF | ARV: ${arv:,.0f})" if gla and arv
          else "  ⚠ Scenario matrix computed with missing inputs")

    # If condition data available → prompt to run rehab-estimator skill
    capex = deal.get("capex_assessment", {})
    has_condition_data = any(
        capex.get(s, {}).get("condition") != "unknown"
        for s in ["roof", "hvac", "water_heater", "plumbing", "electrical"]
    )
    if has_condition_data:
        print("  → Condition data detected — consider running rehab-estimator skill for line-item estimate")
    else:
        print("  → No condition data — scenario matrix is the only estimate (Full Gut safeguard applies)")

    return deal


def step6_offer_math(deal: dict) -> dict:
    """
    Step 6: Compute all offer math — pure Python, no browser automation.

    Computes:
      deal["property_debts"]["total_encumbrances"]
      deal["holding_costs"]          — full holding cost model
      deal["offer_analysis"]         — MAO at all tiers, seller gap, flip profit
      deal["arv_calculation"]["as_is_value"]
    """
    arv  = deal["arv_calculation"].get("final_arv") or 0
    gla  = deal["subject_property"].get("gla") or 0
    dom  = deal["arv_calculation"].get("median_dom_comp_set") or 75

    # Mid-scenario rehab as default basis for MAO
    mid_rehab = deal["rehab_scenario_matrix"]["medium"].get("buffered_cost") or 0

    # Lipstick rehab for rental tier MAO
    lipstick_rehab = deal["rehab_scenario_matrix"]["lipstick"].get("buffered_cost") or 0

    # ── Encumbrances ──────────────────────────────────────────────────────────
    debts = deal.get("property_debts", {})
    total_enc = sum(filter(None, [
        debts.get("back_taxes"),
        debts.get("mortgage_arrears"),
        debts.get("code_enforcement_liens"),
        debts.get("unpermitted_work_cost"),
        debts.get("probate_estate_costs"),
        debts.get("hoa_arrears"),
        debts.get("other")
    ]))
    deal["property_debts"]["total_encumbrances"] = total_enc if total_enc else None

    # ── MAO Calculations ──────────────────────────────────────────────────────
    conservative_mao = round((arv * 0.70) - mid_rehab - 15000, 0) if arv else None
    stretch_mao      = round((arv * 0.70) - mid_rehab - 10000, 0) if arv else None
    adjusted_mao     = round(conservative_mao - total_enc, 0) if (conservative_mao and total_enc) else conservative_mao

    # Rental tier MAO (As-Is value × 70% - lipstick rehab - $15K)
    ca               = deal.get("comp_analysis", deal.get("bucket_analysis", {}))
    as_is_bucket     = ca.get("as_is", ca.get("bucket_a", {}))
    as_is_ppsf       = as_is_bucket.get("median_ppsf") or 0
    rental_value     = as_is_ppsf * gla if (as_is_ppsf and gla) else None
    rental_tier_mao  = round((rental_value * 0.70) - lipstick_rehab - 15000, 0) if rental_value else None

    # Wholesale tier MAO (investor buy price - $15K)
    wholesale_bucket = ca.get("wholesale", ca.get("wholesale_anchor", {}))
    wholesale_anchor = wholesale_bucket.get("value") or 0
    wholesale_tier_mao = round(wholesale_anchor - 15000, 0) if wholesale_anchor else None

    # Opening offer: 5% below adjusted MAO, rounded to nearest $1,000
    opening = round(round((adjusted_mao or 0) * 0.95, 0) / 1000) * 1000 if adjusted_mao else None

    # ── As-Is Value ───────────────────────────────────────────────────────────
    as_is = round(arv - mid_rehab, 0) if (arv and mid_rehab) else None
    deal["arv_calculation"]["as_is_value"] = as_is

    # ── Holding Costs ─────────────────────────────────────────────────────────
    hc = deal["holding_costs"]
    sell_months     = round(dom / 30, 1)
    hold_months     = round(3 + sell_months, 1)
    purchase        = adjusted_mao or 0

    monthly_fin     = round(purchase * 0.01, 0)    # 12% APR / 12
    total_fin       = round(monthly_fin * hold_months, 0)
    monthly_carry   = hc.get("monthly_carrying_cost", 400)
    total_carry     = round(monthly_carry * hold_months, 0)
    buying_costs    = round(purchase * hc.get("buying_costs_pct", 0.02), 0)
    selling_costs   = round(arv * hc.get("selling_costs_pct", 0.09), 0)

    hc.update({
        "hold_period_months":    hold_months,
        "dom_based_sell_months": sell_months,
        "monthly_financing_cost": monthly_fin,
        "total_financing_cost":   total_fin,
        "total_carrying_cost":    total_carry,
        "total_holding_cost":     round(total_fin + total_carry, 0)
    })

    # ── Flip Profit ───────────────────────────────────────────────────────────
    total_costs  = purchase + mid_rehab + total_fin + total_carry + buying_costs + selling_costs
    flip_profit  = round(arv - total_costs, 0) if arv else None
    flip_roi     = round(flip_profit / arv * 100, 1) if (flip_profit and arv) else None

    # Flipper profit target: 20% of ARV OR ≥ rehab cost (whichever is greater)
    flipper_target_pct  = deal["offer_analysis"].get("flipper_profit_target_pct", 0.20)
    flipper_target_arv  = round(arv * flipper_target_pct, 0) if arv else None
    flipper_target_rehab = mid_rehab  # dollar-for-dollar rehab check

    # ── Seller Gap ────────────────────────────────────────────────────────────
    seller_ask    = deal["seller_intel"].get("asking_price")
    gap_dollars   = round(seller_ask - (adjusted_mao or 0), 0) if seller_ask else None
    gap_pct       = round(gap_dollars / seller_ask * 100, 1) if (seller_ask and gap_dollars is not None) else None

    if gap_pct is None:
        signal = "unknown"
    elif gap_pct <= 0:
        signal = "green"
    elif gap_pct <= 20:
        signal = "yellow"
    else:
        signal = "red"

    # ── Close-and-List Opportunity ────────────────────────────────────────────
    cal_data = deal.get("close_and_list", {})
    as_is_value = rental_value
    our_offer = opening or 0
    cal_net = None
    cal_opportunity = False
    if as_is_value and our_offer:
        transaction_costs = as_is_value * cal_data.get("transaction_costs_pct", 0.055)
        cal_holding = total_carry  # same hold assumptions
        cal_net = round(as_is_value - our_offer - transaction_costs - cal_holding, 0)
        min_wholesale = 15000 * deal["offer_analysis"].get("close_and_list_threshold", 1.5)
        cal_opportunity = (cal_net is not None and cal_net >= min_wholesale)

    deal["offer_analysis"].update({
        "conservative_mao":   conservative_mao,
        "stretch_mao":        stretch_mao,
        "adjusted_mao":       adjusted_mao,
        "rental_tier_mao":    rental_tier_mao,
        "wholesale_tier_mao": wholesale_tier_mao,
        "opening_offer":      opening,
        "seller_ask":         seller_ask,
        "seller_gap_dollars": gap_dollars,
        "seller_gap_pct":     gap_pct,
        "seller_gap_signal":  signal,
        "flip_net_profit":    flip_profit,
        "flip_roi_pct":       flip_roi,
        "close_and_list_opportunity": cal_opportunity,
        "close_and_list_net": cal_net
    })

    if cal_opportunity and cal_data:
        deal["close_and_list"]["net_proceeds"]    = cal_net
        deal["close_and_list"]["vs_wholesale_fee"] = round(cal_net / 15000, 1) if cal_net else None

    print(f"  ✓ MAO: ${conservative_mao:,.0f} → Adjusted: ${adjusted_mao:,.0f} | "
          f"Gap: {gap_pct}% ({signal})" if conservative_mao else "  ⚠ Offer math incomplete — ARV missing")
    return deal


def step7_generate_caveats(deal: dict) -> dict:
    """
    Step 7: Auto-generate caveats from deal data.
    Pure Python — scans deal dict for risk flags and null values.
    """
    caveats = []
    capex = deal.get("capex_assessment", {})

    # CapEx unknowns
    unknown_systems = [
        s.replace("_", " ").title()
        for s in ["roof", "hvac", "water_heater", "plumbing", "electrical"]
        if capex.get(s, {}).get("condition") == "unknown"
    ]
    if unknown_systems:
        caveats.append(
            f"CapEx unknown for: {', '.join(unknown_systems)}. "
            f"Use Full Gut scenario (${50}/sqft) until confirmed. "
            f"Offer should include inspection contingency."
        )

    # CapEx needs replacement
    needs_replacement = [
        s.replace("_", " ").title()
        for s in ["roof", "hvac", "water_heater", "plumbing", "electrical"]
        if capex.get(s, {}).get("condition") == "needs_replacement"
    ]
    if needs_replacement:
        caveats.append(
            f"Systems flagged for replacement: {', '.join(needs_replacement)}. "
            f"Verify cost estimates — these are not captured in standard $/sqft scenarios."
        )

    # Unconfirmed property debts
    debts = deal.get("property_debts", {})
    if debts.get("total_encumbrances") and not debts.get("confirmed"):
        caveats.append(
            "Property encumbrances are unconfirmed. Adjusted MAO reflects estimated deductions. "
            "Do not proceed to contract without verifying exact amounts with county/title."
        )

    # Probate
    if "probate" in deal.get("seller_intel", {}).get("title_flags", []):
        caveats.append(
            "Probate involved. Confirm executor has full authority to sell. "
            "Estimate timeline and costs (attorney fees, filing fees) before committing."
        )

    # Open permits / unpermitted work
    if "open_permit" in deal.get("seller_intel", {}).get("title_flags", []):
        caveats.append(
            "Open permits detected. Unpermitted work can block sale or require remediation. "
            "Verify with county building department."
        )

    # Active listings ceiling
    if deal.get("arv_calculation", {}).get("active_listings_ceiling_flag"):
        caveats.append(
            deal["arv_calculation"].get("active_listings_ceiling_notes") or
            "Active listings at or below ARV detected. Monitor inventory — "
            "sitting days on similar listings could compress your exit price."
        )

    # Seller gap is red
    if deal.get("offer_analysis", {}).get("seller_gap_signal") == "red":
        gap_pct = deal["offer_analysis"].get("seller_gap_pct")
        caveats.append(
            f"Seller gap is {gap_pct:.1f}% — do not set appointment until seller "
            f"has been educated on as-is value. Add to long-term follow-up."
        )

    # ARV confidence
    if deal["arv_calculation"].get("confidence_level") == "low":
        caveats.append(
            "ARV confidence is LOW — fewer than 3 strong comps. "
            "Use the conservative end of the confidence band for offer decisions."
        )

    # Wholesale anchor is formula-derived (not real comp data)
    ca = deal.get("comp_analysis", deal.get("bucket_analysis", {}))
    wholesale_bucket = ca.get("wholesale", ca.get("wholesale_anchor", {}))
    if wholesale_bucket.get("source") == "55pct_formula":
        caveats.append(
            "Wholesale Anchor (Tier 3) derived from formula (ARV×55%) — "
            "no real investor buy-price comps found. Treat as a floor estimate only."
        )

    deal["caveats"] = caveats
    print(f"  ✓ {len(caveats)} caveat(s) generated")
    return deal


def step8_deal_snapshot(deal: dict) -> dict:
    """
    Step 8: Deal Snapshot, Flipper-Margin Matrix, Wholesale Exit, Offer Ladder.
    Pure Python — no browser.

    Populates the 7 sections the renderer reads AFTER base math (Step 6):
      deal["deal_snapshot"]             — 4 exec-summary cards (Opening/Target/Walkaway/Flip Walk-Away)
      deal["flipper_margin_analysis"]   — 3×3 buy-price matrix (rehab tiers × net targets)
      deal["wholesale_exit_summary"]    — Market Ceiling + per-scenario caps
      deal["offer_ladder"]              — aggressive/target/walk-away offers net of encumbrances
      deal["rehab_scenarios"]           — Best/Likely/Worst with interior + CapEx stack
      deal["capex_breakdown"]           — FL market cost-range reference table
      deal["close_and_list_analysis"]   — populated if offer_analysis.close_and_list_opportunity is True

    Methodology note: Wholesale Exit is market-ceiling-anchored, not ARV×70%.
    Market Ceiling = Wholesale Anchor PPSF × subject GLA. On tight supply of flip
    comps (e.g. tiny SF or atypical property), the market ceiling will cap the
    exit below the flipper-margin math — and the lower of the two wins.
    """
    sp     = deal.get("subject_property", {})
    arv_c  = deal.get("arv_calculation", {})
    mat    = deal.get("rehab_scenario_matrix", {})
    offer  = deal.get("offer_analysis", {})
    hc     = deal.get("holding_costs", {})
    debts  = deal.get("property_debts", {})
    capex  = deal.get("capex_assessment", {})

    GLA         = sp.get("gla") or 0
    ARV         = arv_c.get("final_arv") or 0
    ANCHOR_PPSF = arv_c.get("wholesale_anchor_ppsf") or 0
    AS_IS_VAL   = arv_c.get("as_is_value") or 0

    if not (GLA and ARV and ANCHOR_PPSF):
        print("  ⚠ Missing GLA/ARV/Anchor PPSF — cannot build deal snapshot")
        return deal

    # ── Load methodology config (rehab + financing) at top of step8 ──────────
    import os as _os
    _CFG_PATH = _os.path.join(
        _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__))),
        "config", "rehab_methodology.json"
    )
    try:
        with open(_CFG_PATH) as _f:
            _METHOD_CFG = json.load(_f)
    except Exception:
        _METHOD_CFG = {}

    # ── Self-heal holding cost field aliases ──────────────────────────────────
    # Canonical builds may use shorthand keys. Map to renderer's canonical keys.
    if hc:
        # Aliases: short-name → canonical name (only set canonical if missing)
        alias = [
            ("selling_pct",         "selling_costs_pct"),
            ("buying_pct",          "buying_costs_pct"),
            ("total_hold_cost",     "total_holding_cost"),
            ("monthly_total",       "monthly_carrying_cost"),
            ("period_months",       "rehab_period_months"),
        ]
        for short, canon in alias:
            if short in hc and canon not in hc:
                hc[canon] = hc[short]
        # Pct values may be expressed as integers (8 = 8%) — normalize to fractions
        for pct_key in ("selling_costs_pct", "buying_costs_pct"):
            v = hc.get(pct_key)
            if v is not None and v > 1:
                hc[pct_key] = round(v / 100, 4)

    # ── Compute holding costs if step6 didn't run (or fields are incomplete) ──
    rehab_months   = hc.get("rehab_period_months", 3)
    median_dom     = arv_c.get("median_dom_comp_set") or 75
    sell_months    = round(median_dom / 30, 1)
    hold_months    = hc.get("hold_period_months") or round(rehab_months + sell_months, 1)
    hc.setdefault("hold_period_months", hold_months)
    hc.setdefault("dom_based_sell_months", sell_months)
    hc.setdefault("rehab_period_months", rehab_months)
    hc.setdefault("monthly_carrying_cost", hc.get("monthly_carrying_cost") or 400)
    hc.setdefault("selling_costs_pct", 0.09)
    hc.setdefault("buying_costs_pct", 0.02)
    deal["holding_costs"] = hc

    ca = deal.get("comp_analysis", {})
    ws_bucket = ca.get("wholesale", {}) if isinstance(ca, dict) else {}
    COMP_COUNT = ws_bucket.get("comp_count") or 0

    # Rehab tiers (already buffered at 10%)
    # Self-healing: prefer buffered_cost (canonical key), fall back to total / estimated_cost
    # so legacy/manual JSONs that only set 'total' still feed offer math correctly.
    def _rehab(tier_dict):
        if not isinstance(tier_dict, dict):
            return 0
        return (
            tier_dict.get("buffered_cost")
            or tier_dict.get("total")
            or tier_dict.get("estimated_cost")
            or 0
        )
    REHAB_BEST   = _rehab(mat.get("lipstick", {}))
    REHAB_LIKELY = _rehab(mat.get("medium",   {}))
    REHAB_WORST  = _rehab(mat.get("full_gut", {}))

    # ── Compute deal-cycle costs in 3 BUCKETS (Tyler's mental model) ──────────
    # Bucket 1: Buy Closing (one-time)
    #   - Title fee on hard-money buy: 1.5% × purchase
    #   - Origination points: 2% × loan amount (purchase + rehab)
    #
    # Bucket 2: Carrying (monthly × hold period — financing IS carrying)
    #   - Property tax + insurance + utilities (monthly_carrying_cost)
    #   - Interest = 12% APR / 12 × loan amount per month
    #   → all summed and multiplied by hold_months
    #
    # Bucket 3: Sell Closing (one-time)
    #   - Title + buyer commission + seller commission ≈ 9% × ARV
    #
    # Total holding = Buy Closing + Carrying + Sell Closing
    _FIN_CFG  = _METHOD_CFG.get("financing", {})
    _BUY_CFG  = _METHOD_CFG.get("buy_closing", {})
    _SELL_CFG = _METHOD_CFG.get("sell_closing", {})
    APR_PCT          = float(_FIN_CFG.get("apr", 0.12))
    POINTS_PCT       = float(_FIN_CFG.get("points_pct", 0.02))
    LOAN_INC_REH     = bool(_FIN_CFG.get("loan_includes_rehab", True))
    BUY_TITLE_PCT    = float(_BUY_CFG.get("title_pct", 0.015))
    SELL_PCT         = float(_SELL_CFG.get("total_pct", 0.09))
    BUY_PCT          = BUY_TITLE_PCT  # exposed to flipper-margin downstream

    # Purchase proxy for holding-cost preview = wholesale anchor.
    # Final flip math per tier uses each tier's own buy + rehab.
    purchase_proxy = AS_IS_VAL or round(ANCHOR_PPSF * GLA)
    rehab_for_loan = REHAB_LIKELY if LOAN_INC_REH else 0
    loan_amount    = purchase_proxy + rehab_for_loan

    # Bucket 1 — Buy closing (one-time)
    buy_title_fee  = round(purchase_proxy * BUY_TITLE_PCT)
    points_fee     = round(loan_amount * POINTS_PCT)
    buy_closing    = buy_title_fee + points_fee

    # Bucket 2 — Carrying (monthly × hold months, financing IS carrying)
    monthly_carry_base = hc.get("monthly_carrying_cost") or 400  # tax/ins/util
    monthly_interest   = round(loan_amount * APR_PCT / 12)
    monthly_total      = monthly_carry_base + monthly_interest
    total_carrying     = round(monthly_total * hold_months)

    # Bucket 3 — Sell closing (one-time)
    sell_closing = round(ARV * SELL_PCT)
    SELL_COST    = sell_closing

    # Aggregate
    total_deal_cycle_cost = buy_closing + total_carrying + sell_closing

    hc["loan_amount"]              = loan_amount
    hc["financing_apr"]            = APR_PCT
    hc["points_pct"]               = POINTS_PCT
    hc["points_fee"]               = points_fee
    hc["buy_title_pct"]            = BUY_TITLE_PCT
    hc["buy_title_fee"]            = buy_title_fee
    hc["buy_closing_total"]        = buy_closing
    hc["monthly_carrying_base"]    = monthly_carry_base   # tax+ins+util only
    hc["monthly_interest"]         = monthly_interest
    hc["monthly_total"]            = monthly_total        # all-in monthly
    hc["total_carrying_cost"]      = total_carrying       # monthly × months
    hc["sell_pct"]                 = SELL_PCT
    hc["sell_closing_total"]       = sell_closing
    hc["total_holding_cost"]       = total_carrying       # tax/ins/util/interest × months
    hc["total_deal_cycle_cost"]    = total_deal_cycle_cost  # all 3 buckets combined
    # Legacy renderer aliases
    hc["monthly_financing_cost"]   = monthly_interest
    hc["total_financing_cost"]     = round(monthly_interest * hold_months) + points_fee
    hc["selling_costs_pct"]        = SELL_PCT
    hc["buying_costs_pct"]         = BUY_TITLE_PCT
    # Downstream flipper math: HOLD_COST = carrying + points (everything not
    # tied to buy_price× or ARV×). buy_title and sell_closing computed separately.
    HOLD_COST = total_carrying + points_fee

    # Encumbrances — total from Step 6
    ENCUMB = debts.get("total_encumbrances") or 0

    # Fee tiers — FCRE standard (wholesale spread targets)
    FEE_AGGRESSIVE = 50000
    FEE_TARGET     = 30000
    FEE_MIN        = 15000

    # Market Ceiling: what investors will pay at the wholesale-anchor PPSF × GLA
    MARKET_CEIL = round(ANCHOR_PPSF * GLA)

    # ── Recommended scenario: worst if any CapEx system flagged unknown or needs replacement ──
    # Self-healing: also accept free-text 'status' strings since canonical builds may set
    # status=Unknown / status="No central A/C" / status="full rewire" without setting condition.
    UNKNOWN_KEYWORDS = ("unknown", "verify", "tbd", "?")
    REPLACE_KEYWORDS = (
        "none", "replace", "rewire", "repipe", "new ", "new\n", "fire damage",
        "galvaniz", "panel — full", "install central", "needs ",
    )
    def _capex_flagged(sys_dict):
        if not isinstance(sys_dict, dict):
            return False
        cond = (sys_dict.get("condition") or "").lower().strip()
        if cond in ("unknown", "needs_replacement"):
            return True
        status = (sys_dict.get("status") or "").lower().strip()
        if not status:
            return False
        # Skip explicit 'good' / 'N/A' / tear-down signals
        if any(k in status for k in ("n/a", "tear-down", "tear down", "recent", "replaced", "good")):
            return False
        if any(k in status for k in UNKNOWN_KEYWORDS + REPLACE_KEYWORDS):
            return True
        return False
    flagged = any(
        _capex_flagged(capex.get(s, {}))
        for s in ["roof", "hvac", "water_heater", "plumbing", "electrical"]
    )
    RECOMMENDED = "worst" if flagged else "likely"
    REHAB_ASSUMED = {"best": REHAB_BEST, "likely": REHAB_LIKELY, "worst": REHAB_WORST}[RECOMMENDED]

    # ── 1. Flipper-Margin Matrix ──────────────────────────────────────────────
    #   max_buy = (ARV - rehab - sell - hold - target_net) / (1 + buy_pct)
    def flipper_max_buy(rehab, target_net):
        num = ARV - rehab - SELL_COST - HOLD_COST - target_net
        return max(0, round(num / (1 + BUY_PCT)))

    TARGETS = [30000, 40000, 50000]
    matrix = {}
    for key, rehab, lbl in [("best", REHAB_BEST, "Lipstick"),
                            ("likely", REHAB_LIKELY, "Medium Rehab"),
                            ("worst", REHAB_WORST, "Full Gut")]:
        row = {"rehab": rehab, "rehab_label": lbl}
        for t in TARGETS:
            row[f"net_{t}"] = flipper_max_buy(rehab, t)
        matrix[key] = row

    flipper_margin_analysis = {"targets": TARGETS, "matrix": matrix}

    # ── 2. Wholesale Exit Summary — per-scenario cap ──────────────────────────
    def exit_for(rehab):
        flipper30 = flipper_max_buy(rehab, 30000)
        price  = min(MARKET_CEIL, flipper30)
        capped = "Market Ceiling" if MARKET_CEIL <= flipper30 else "Flipper $30K margin"
        return {"price": price, "capped_by": capped,
                "market_ceiling": MARKET_CEIL, "flipper_30k_max": flipper30}

    exits = {k: exit_for(r) for k, r in
             [("best", REHAB_BEST), ("likely", REHAB_LIKELY), ("worst", REHAB_WORST)]}

    wholesale_exit_summary = {
        "market_ceiling":            MARKET_CEIL,
        "market_ceiling_comp_count": COMP_COUNT,
        "recommended_scenario":      RECOMMENDED,
        "recommended_exit":          exits[RECOMMENDED],
        **exits,
    }

    WHOLESALE_EXIT = exits[RECOMMENDED]["price"]

    # ── 3. Offer Ladder ───────────────────────────────────────────────────────
    # OFFER to seller = WHOLESALE_EXIT - our fee   (GROSS purchase price).
    # Encumbrances (mortgage, liens, back taxes) are paid off at closing from
    # the seller's proceeds via title — they do NOT reduce our offer in a
    # standard cash purchase. Subject-to deals are a separate workflow.
    #
    # Seller NET = offer - encumbrances  (what the seller walks with after payoff).
    def offer_at_fee(fee):
        return max(0, round(WHOLESALE_EXIT - fee))

    aggressive_offer = offer_at_fee(FEE_AGGRESSIVE)
    target_offer     = offer_at_fee(FEE_TARGET)
    walk_away        = offer_at_fee(FEE_MIN)
    opening          = aggressive_offer

    # Flip Walk-Away: highest price where flip still clears $30K net at worst rehab
    FLIP_WALK_AWAY = flipper_max_buy(REHAB_WORST, 30000)

    offer_ladder = {
        "encumbrances":         ENCUMB,
        "recommended_scenario": RECOMMENDED,
        "fee_tiers": {"aggressive": FEE_AGGRESSIVE, "target": FEE_TARGET, "min": FEE_MIN},
        "opening_offer":        opening,
        # Gross offer to seller (contract price). Encumbrances are informational.
        "adjusted": {
            "aggressive_offer": aggressive_offer,
            "target_offer":     target_offer,
            "max_offer":        walk_away,
            # Legacy keys kept for backwards compat; now identical to gross.
            "aggressive_offer_after_debts": aggressive_offer,
            "target_offer_after_debts":     target_offer,
            "max_offer_after_debts":        walk_away,
        },
        # Seller's net cash walk after mortgage/liens paid off at closing.
        "seller_net": {
            "aggressive": max(0, round(aggressive_offer - ENCUMB)),
            "target":     max(0, round(target_offer     - ENCUMB)),
            "max":        max(0, round(walk_away        - ENCUMB)),
        },
        "ladders": {k: {"exit_price": exits[k]["price"]} for k in ["best", "likely", "worst"]},
    }

    # ── 4. Deal Snapshot — "What You Make at Each Buy Price" cards ────────────
    WS_LOW  = WHOLESALE_EXIT
    WS_HIGH = round(WHOLESALE_EXIT * 1.15)   # +15% upper band headroom

    def card(label, buy_price):
        rehab = REHAB_ASSUMED
        buy_costs = round(buy_price * BUY_PCT)
        flip_net = round(ARV - buy_price - rehab - SELL_COST - HOLD_COST - buy_costs)
        flip_roi = round(flip_net / buy_price * 100, 1) if buy_price else 0
        return {
            "label":              label,
            "purchase_price":     buy_price,
            "rehab_cost":         rehab,
            "wholesale_low":      WS_LOW,
            "wholesale_high":     WS_HIGH,
            "wholesale_fee_low":  WS_LOW  - buy_price,
            "wholesale_fee_high": WS_HIGH - buy_price,
            "flip_net":           flip_net,
            "flip_roi":           flip_roi,
        }

    deal_snapshot = {
        "wholesale_low":   WS_LOW,
        "wholesale_high":  WS_HIGH,
        "wholesale_max":   WS_HIGH,
        "rehab_assumed":   REHAB_ASSUMED,
        "arv":             ARV,
        "flip_walk_away":  FLIP_WALK_AWAY,
        "opening":   card("Opening Offer",       opening),
        "target":    card("Target Offer",        target_offer),
        "walkaway":  card("Wholesale Walk-Away", walk_away),
        "flip_walk": card("Flip Walk-Away",      FLIP_WALK_AWAY),
    }

    # ── 5. Rehab Scenarios — FCRE METHODOLOGY ─────────────────────────────────
    # Interior $/sf is FIXED per tier — values defined in
    #   Acquisitions/Underwriter/config/rehab_methodology.json
    # CapEx items pulled from this property's capex_assessment.
    # CapEx amount is CONSTANT across tiers; what changes is which interior labor scope.
    # Total = interior labor + this property's full CapEx stack + buffer.
    _PPSF = _METHOD_CFG.get("interior_ppsf", {"lipstick": 15, "medium": 25, "full_gut": 50})
    INTERIOR_PPSF = {
        "best":   _PPSF.get("lipstick", 15),
        "likely": _PPSF.get("medium",   25),
        "worst":  _PPSF.get("full_gut", 50),
    }
    _INTERIOR_BUFFER = 1.0 + (_METHOD_CFG.get("interior_buffer_pct", 0.10))
    _JUNK_DEFAULT    = int(_METHOD_CFG.get("junk_removal_default", 1500))
    tier_label    = {"best": "low", "likely": "mid", "worst": "high"}
    labels_map = {
        "roof":         "Roof Replacement",
        "hvac":         "HVAC / AC Unit",
        "water_heater": "Water Heater",
        "plumbing":     "Plumbing Repipe",
        "electrical":   "Electrical Panel / Rewire",
        "junk_removal": "Junk / Estate Cleanout",
    }
    # Pull CapEx from this deal's capex_assessment — fixed costs based on
    # actual property condition. junk_removal default = $1,500 if not specified.
    capex_items_input = {
        k: int((capex.get(k) or {}).get("estimated_cost") or 0)
        for k in ("roof", "hvac", "water_heater", "plumbing", "electrical")
    }
    capex_items_input["junk_removal"] = int(
        (capex.get("junk_removal") or {}).get("estimated_cost") or _JUNK_DEFAULT
    )
    fixed_capex_total = sum(capex_items_input.values())

    def scenario(key, label, covers):
        ppsf            = INTERIOR_PPSF[key]
        interior_base   = ppsf * GLA if GLA else 0
        interior_buf    = round(interior_base * _INTERIOR_BUFFER)
        capex_total     = fixed_capex_total              # fixed across tiers
        total_buffered  = interior_buf + capex_total
        total_eff       = round(total_buffered / GLA) if GLA else 0
        items = {
            k: {"label": labels_map[k], "cost": v}
            for k, v in capex_items_input.items()
        }
        return {
            "label":                label,
            "interior_ppsf":        ppsf,
            "interior_buffered":    interior_buf,
            "capex_buffered":       capex_total,
            "capex_total":          capex_total,
            "capex_tier":           tier_label[key],
            "total_buffered":       total_buffered,
            "total_ppsf_effective": total_eff,
            "desc":                 covers,
            "capex_items":          items,
        }

    rehab_scenarios = {
        "best":   scenario("best",   "Lipstick",
                           "$15/sf interior — paint, flooring, deep clean, fixtures, minor patch. Does NOT include CapEx system replacements unless flagged in CapEx assessment."),
        "likely": scenario("likely", "Medium Rehab",
                           "$25/sf interior — kitchen cabinets+counter+appliances, bath refresh, flooring throughout, paint, light fixture swap. CapEx as-needed per assessment."),
        "worst":  scenario("worst",  "Full Gut",
                           "$50/sf interior — kitchen + baths gut, flooring, drywall, doors, trim, exterior paint, full systems. Includes full CapEx stack."),
    }

    # Refresh REHAB_BEST/LIKELY/WORST so downstream offer math uses the new
    # methodology-correct totals (interior + capex), not the legacy hardcoded values.
    REHAB_BEST   = rehab_scenarios["best"]["total_buffered"]
    REHAB_LIKELY = rehab_scenarios["likely"]["total_buffered"]
    REHAB_WORST  = rehab_scenarios["worst"]["total_buffered"]
    REHAB_ASSUMED = {"best": REHAB_BEST, "likely": REHAB_LIKELY, "worst": REHAB_WORST}[RECOMMENDED]
    # Mirror back into rehab_scenario_matrix so renderer/offer-ladder views align.
    if isinstance(mat, dict):
        for tier_key, scen_key in [("lipstick","best"),("medium","likely"),("full_gut","worst")]:
            if tier_key in mat:
                mat[tier_key]["buffered_cost"] = rehab_scenarios[scen_key]["total_buffered"]
                mat[tier_key]["interior_ppsf"] = INTERIOR_PPSF[scen_key]
                mat[tier_key]["interior_cost"] = rehab_scenarios[scen_key]["interior_buffered"]
                mat[tier_key]["capex_cost"]    = rehab_scenarios[scen_key]["capex_buffered"]

    # ── 6. CapEx Breakdown — FL market replacement cost ranges ─────────────────
    capex_breakdown = {
        "items": {
            "roof":         {"label": "Roof Replacement",         "low": 6000, "mid": 7500, "high": 9000},
            "hvac":         {"label": "HVAC / AC Unit",           "low": 7000, "mid": 9500, "high": 12000},
            "water_heater": {"label": "Water Heater",             "low": 1000, "mid": 1500, "high": 2000},
            "plumbing":     {"label": "Plumbing Repipe",          "low": 8000, "mid": 11000, "high": 15000},
            "electrical":   {"label": "Electrical Panel / Rewire","low": 7000, "mid": 9000, "high": 12000},
        },
        "junk_flat": 1500,
    }

    # ── 7. Close-and-List Analysis — only emitted if opportunity is real ───────
    cal_opp = offer.get("close_and_list_opportunity", False)
    close_and_list_analysis = {}
    if cal_opp and AS_IS_VAL:
        buy_costs   = round(walk_away * BUY_PCT)
        sell_costs  = round(AS_IS_VAL * SELL_PCT)
        net_proceed = AS_IS_VAL - walk_away - REHAB_BEST - buy_costs - sell_costs - HOLD_COST
        close_and_list_analysis = {
            "list_price":       AS_IS_VAL,
            "net_proceeds":     round(net_proceed),
            "vs_wholesale_fee": round(net_proceed / 15000, 2) if net_proceed > 0 else 0,
        }

    # ── Sync offer_analysis with market-ceiling-anchored values ───────────────
    offer["wholesale_exit"]    = WHOLESALE_EXIT
    offer["walk_away_price"]   = walk_away
    offer["target_offer"]      = target_offer
    offer["opening_offer"]     = opening        # overrides legacy ARV×70% MAO
    offer["recommended_exit"]  = "wholesale_or_flip"

    # ── Write back ────────────────────────────────────────────────────────────
    deal["deal_snapshot"]           = deal_snapshot
    deal["flipper_margin_analysis"] = flipper_margin_analysis
    deal["wholesale_exit_summary"]  = wholesale_exit_summary
    deal["offer_ladder"]            = offer_ladder
    deal["rehab_scenarios"]         = rehab_scenarios
    deal["capex_breakdown"]         = capex_breakdown
    deal["close_and_list_analysis"] = close_and_list_analysis
    deal["offer_analysis"]          = offer

    print(f"  ✓ Market Ceiling: ${MARKET_CEIL:,} ({ANCHOR_PPSF}/sf × {GLA}sf, {COMP_COUNT} comp{'s' if COMP_COUNT != 1 else ''})")
    print(f"  ✓ Wholesale Exit ({RECOMMENDED}): ${WHOLESALE_EXIT:,} — capped by {exits[RECOMMENDED]['capped_by']}")
    print(f"  ✓ Offer Ladder: Opening ${opening:,} → Target ${target_offer:,} → Walk-Away ${walk_away:,}")
    print(f"  ✓ Flip Walk-Away: ${FLIP_WALK_AWAY:,} (floor if no wholesale buyer)")
    return deal


def step9_render_report(deal: dict, deal_dir: Path, output_html: str = None) -> str:
    """
    Step 9: Render the HTML + PDF underwriting report.

    HTML is the single source of truth — the PDF is produced by converting
    the HTML via WeasyPrint. Any section added to render_html_report.py
    automatically appears in the PDF too.

    Output files (always in deal_dir unless --output overrides HTML path):
      underwriting_report.html
      underwriting_report.pdf
    """
    # Resolve output paths
    if not output_html:
        output_html = str(deal_dir / "underwriting_report.html")
    output_pdf = str(Path(output_html).with_suffix(".pdf"))

    # Write deal.json (renderer reads this)
    deal_json_path = deal_dir / "deal.json"
    with open(deal_json_path, "w") as f:
        json.dump(deal, f, indent=2, default=str)

    # ── Render HTML ──────────────────────────────────────────────────────────
    renderer_path = Path(__file__).parent / "render_html_report.py"
    if not renderer_path.exists():
        raise FileNotFoundError(
            f"render_html_report.py not found at {renderer_path}."
        )
    result = subprocess.run(
        [sys.executable, str(renderer_path), str(deal_json_path), output_html],
        capture_output=True, text=True
    )
    if result.returncode != 0:
        print(f"  ✗ HTML renderer error:\n{result.stderr}")
        raise RuntimeError("HTML render failed")
    print(f"  ✓ HTML rendered: {output_html}")

    # ── Convert HTML → PDF (same source of truth) ────────────────────────────
    try:
        from weasyprint import HTML as _HTML
        _HTML(filename=output_html).write_pdf(output_pdf)
        print(f"  ✓ PDF rendered:  {output_pdf}")
    except ImportError:
        print("  ⚠ weasyprint not installed — skipping PDF generation")
        print("    Install: pip install weasyprint --break-system-packages")
    except Exception as e:
        print(f"  ✗ PDF render error: {e}")

    return output_html


# ─── SiftMap URL Builder ───────────────────────────────────────────────────────
#
# Generates pre-built SiftMap URLs for all three buyer/comp sweeps.
# Navigate directly to these URLs instead of clicking through the filter UI.
#
# WORKFLOW FOR ADDRESS-BASED URLS:
#   1. Navigate to the URL → map centers on subject; results show 0 (subject
#      doesn't match investor filter criteria — this is expected)
#   2. Click the X on the address in the search bar to clear it
#   3. All other filters stay applied; results load from the visible map radius
#      around the subject address (~0.5–1 mile depending on zoom level)
#
# WHY TWO LOCATION TYPES:
#   Address-based → precise radius centered on subject (Sweeps 1 & 3)
#   Zip-based     → broader pool for flip comp coverage (Sweep 2)
#
# REISift Property ID:
#   Captured during Step 1 (DataSift CRM lookup) from the record page URL:
#   app.reisift.io/records/properties/<ID>
#   Store in deal["seller_intel"]["reisift_property_id"]
#   If missing, falls back to zip-based location for all sweeps.

# Florida county FIPS lookup (add counties as needed)
FL_COUNTY_FIPS = {
    "alachua":      ("12001", "Alachua"),
    "brevard":      ("12009", "Brevard"),
    "broward":      ("12011", "Broward"),
    "collier":      ("12021", "Collier"),
    "duval":        ("12031", "Duval"),
    "escambia":     ("12033", "Escambia"),
    "hillsborough": ("12057", "Hillsborough"),
    "lake":         ("12069", "Lake"),
    "lee":          ("12071", "Lee"),
    "leon":         ("12073", "Leon"),
    "manatee":      ("12081", "Manatee"),
    "miami-dade":   ("12086", "Miami-Dade"),
    "orange":       ("12095", "Orange"),
    "osceola":      ("12097", "Osceola"),
    "palm beach":   ("12099", "Palm Beach"),
    "pasco":        ("12101", "Pasco"),
    "pinellas":     ("12103", "Pinellas"),
    "polk":         ("12105", "Polk"),
    "sarasota":     ("12115", "Sarasota"),
    "seminole":     ("12117", "Seminole"),
    "st. johns":    ("12109", "St. Johns"),
    "volusia":      ("12127", "Volusia"),
}


def _get_county_fips(county_name: str) -> tuple:
    """Return (fips, canonical_name) for a Florida county. Falls back to Hillsborough."""
    key = county_name.lower().strip()
    return FL_COUNTY_FIPS.get(key, ("12057", county_name or "Hillsborough"))


def _location_zip(zip_code: str, state: str, county: str) -> str:
    """Build the JSON location blob for a zip-based SiftMap search."""
    fips, county_name = _get_county_fips(county)
    loc = {
        "searchType": "zip",
        "title":  f"{zip_code}, {state}",
        "value":  f"{zip_code}, {state}",
        "zip":    zip_code,
        "state":  state,
        "counties": [{"fips": fips, "county_name": county_name}]
    }
    return json.dumps(loc, separators=(",", ":"))


def _location_address(address: str, city: str, state: str,
                       county: str, reisift_id: str) -> str:
    """Build the JSON location blob for an address-based SiftMap search."""
    fips, county_name = _get_county_fips(county)
    loc = {
        "searchType": "address",
        "title":   address,
        "value":   address,
        "address": address,
        "city":    city,
        "state":   state,
        "id":      reisift_id,
        "counties": [{"fips": fips, "county_name": county_name}]
    }
    return json.dumps(loc, separators=(",", ":"))


def build_siftmap_url(params: dict) -> str:
    """
    Build a complete SiftMap URL from a flat params dict.
    The location value is passed pre-encoded as a JSON string.
    All other values are plain strings.
    """
    base = "https://beta.reisift.io/siftmap?"
    parts = []
    for k, v in params.items():
        if v is None or v == "":
            continue
        # location blob gets double-encoded: JSON string → URL-encoded
        encoded_v = quote(str(v), safe="") if k == "location" else quote(str(v), safe=",")
        parts.append(f"{k}={encoded_v}")
    return base + "&".join(parts)


def build_step4_urls(deal: dict) -> dict:
    """
    Generate the three SiftMap sweep URLs for Step 4.

    Sweep 1 — Cash Buyer List (address-centered)
      Who's buying in the area with cash as a business entity?
      Result: active buyer names + acquisition $/sqft for buyer list

    Sweep 2 — Flip/Wholesale Anchor Comps (zip-based, broader pool)
      Closed investor transactions: flip + wholetail + wholesale
      Result: investor buy prices → Wholesale Anchor PPSF

    Sweep 3 — Pending Investor Pipeline (address-centered)
      Who's actively under contract in the area right now?
      Result: market velocity signal + additional buyer intel

    Returns dict with keys: sweep1_url, sweep2_url, sweep3_url
    All address-based URLs require clearing the address from the search bar
    after navigating — see workflow note at top of this section.
    """
    sp   = deal.get("subject_property", {})
    si   = deal.get("seller_intel", {})

    zip_code    = sp.get("zip") or ""
    state       = sp.get("state") or "FL"
    county      = sp.get("county") or ""
    city        = sp.get("city") or ""
    full_address = sp.get("address") or ""
    reisift_id  = si.get("reisift_property_id") or ""

    beds       = sp.get("beds") or 3
    baths      = sp.get("baths") or 2
    gla        = sp.get("gla") or 1500
    year_built = sp.get("year_built") or 1990

    # 6-month lookback date
    from datetime import date, timedelta
    date_min = (date.today() - timedelta(days=182)).strftime("%Y-%m-%d")

    # Sqft ±20%, rounded to nearest 100
    sqft_min = int(round(gla * 0.80, -2))
    sqft_max = int(round(gla * 1.20, -2))

    # Year ±10
    year_min = year_built - 10
    year_max = year_built + 10

    # Decide location type: address-based if we have a REISift ID, else zip
    has_id = bool(reisift_id and zip_code)
    use_address = has_id and bool(full_address and city)

    loc_address = (
        _location_address(full_address, city, state, county, reisift_id)
        if use_address else
        _location_zip(zip_code, state, county)
    )
    loc_zip = _location_zip(zip_code, state, county) if zip_code else loc_address

    # ── Common property-match params ─────────────────────────────────────────
    base_params = {
        "beds_min":               max(1, beds - 1),
        "beds_max":               beds + 1,
        "bath_max":               baths + 1,
        "type_single_family":     "true",
        "type_townhouse":         "true",
        "extra_building_sqft_min": sqft_min,
        "extra_building_sqft_max": sqft_max,
        "extra_year_built_min":    year_min,
        "extra_year_built_max":    year_max,
    }

    # ── Sweep 1: Cash Business Entity Buyers (address-centered) ──────────────
    sweep1_params = {
        **base_params,
        "location":                             loc_address,
        "extra_last_sale_date_min":             date_min,
        "extra_owner_type":                     "business",
        "extra_cash_buyer":                     "true",
        "extra_owners_with_multiple_properties":"true",
        "extra_properties_owned_min":           "3",
        "extra_collapse_by_owner":              "show_one_property_per_owner",
    }

    # ── Sweep 2: Flip/Wholetail/Wholesale Comps → Wholesale Anchor (zip) ─────
    sweep2_params = {
        **base_params,
        "location":                             loc_zip,
        "extra_last_sale_investor_transaction_type": "flip,wholetail,wholesale",
        "extra_last_sale_date_min":             date_min,
    }

    # ── Sweep 3: Pending Investor Pipeline (address-centered) ────────────────
    sweep3_params = {
        **base_params,
        "location":                             loc_address,
        "extra_last_sale_investor_transaction_type": "pending",
        "extra_owners_with_multiple_properties":"true",
        "extra_properties_owned_min":           "3",
    }

    return {
        "sweep1_url": build_siftmap_url(sweep1_params),
        "sweep2_url": build_siftmap_url(sweep2_params),
        "sweep3_url": build_siftmap_url(sweep3_params),
        "location_type": "address" if use_address else "zip",
        "date_min": date_min,
    }


# ─── Orchestration ─────────────────────────────────────────────────────────────

def address_to_folder_name(address: str) -> str:
    """
    Convert a full address into a clean folder name using just the street address + city.

    "9289 92nd Way N, Pinellas Park, FL 33782"  → "9289 92nd Way N - Pinellas Park"
    "2627 E 38th Ave, Tampa, FL 33610"           → "2627 E 38th Ave - Tampa"
    "123 Main St"                                → "123 Main St"
    """
    parts = [p.strip() for p in address.split(",")]
    if len(parts) >= 2:
        street = parts[0]
        city   = parts[1]
        folder = f"{street} - {city}"
    else:
        folder = parts[0]
    # Strip characters that are problematic on Windows/Mac filesystems
    folder = re.sub(r'[<>:"/\\|?*]', '', folder).strip()
    return folder[:80]


def address_to_slug(address: str) -> str:
    """Hyphenated lowercase slug — used internally for IDs, not folder names."""
    return re.sub(r"[^a-z0-9]+", "-", address.lower()).strip("-")[:60]


def load_or_init_deal(deal_dir: Path, address: str) -> dict:
    """Load existing deal.json or initialize from schema."""
    deal_path = deal_dir / "deal.json"
    if deal_path.exists():
        with open(deal_path) as f:
            deal = json.load(f)
        steps_done = deal.get("meta", {}).get("pipeline_steps_completed", [])
        print(f"  ↩ Loaded existing deal (steps completed: {steps_done})")
    else:
        import copy
        deal = copy.deepcopy(DEAL_SCHEMA)
        deal["meta"]["address"] = address
        deal["meta"]["created_at"] = datetime.now().isoformat()
        deal["subject_property"]["address"] = address
        print(f"  ✦ Initialized new deal")
    return deal


def save_deal(deal: dict, deal_dir: Path):
    """Persist deal state after each step."""
    deal["meta"]["last_updated"] = datetime.now().isoformat()
    with open(deal_dir / "deal.json", "w") as f:
        json.dump(deal, f, indent=2, default=str)


# ─── Update-mode helpers ──────────────────────────────────────────────────────
# "Underwriting update" mode: the deal already exists, and we want to refresh it
# without re-running slow steps unnecessarily. Tyler's rule:
#   - DataSift (Step 1) is ALWAYS re-pulled — CRM state moves daily
#   - Comps (Steps 2.5/3/3.5) are re-pulled only if older than
#     COMPS_STALE_DAYS_THRESHOLD (default 7 days)
#   - Assessor (Step 2) rarely changes — skip unless older than
#     ASSESSOR_STALE_DAYS_THRESHOLD or `subject_property.gla` is missing
#   - Steps 4 (buyer sweep) + 5/6/7/8/9 always re-run (fast math/IO)

def _parse_iso(ts: str):
    """Tolerant ISO timestamp parser — returns None on failure."""
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts[:19].replace("T", " "))
    except (ValueError, AttributeError):
        return None


def _age_days(ts: str, *, now=None) -> float | None:
    """How many days old is this timestamp? Returns None if unparseable."""
    dt = _parse_iso(ts)
    if dt is None:
        return None
    ref = now or datetime.now()
    return (ref - dt).total_seconds() / 86400.0


def is_comps_stale(deal: dict, *, threshold_days: int = COMPS_STALE_DAYS_THRESHOLD) -> bool:
    """True if the saved comp pull is older than the threshold (or missing)."""
    ts = (deal.get("meta") or {}).get("comps_pulled_at") or ""
    age = _age_days(ts)
    if age is None:
        return True   # never pulled → treat as stale
    return age > threshold_days


def is_assessor_stale(deal: dict, *, threshold_days: int = ASSESSOR_STALE_DAYS_THRESHOLD) -> bool:
    """True if the assessor pull is older than the threshold, or GLA is missing."""
    if not (deal.get("subject_property") or {}).get("gla"):
        return True   # no GLA means Step 2 never completed → must re-run
    ts = (deal.get("meta") or {}).get("assessor_pulled_at") or ""
    age = _age_days(ts)
    if age is None:
        return True
    return age > threshold_days


def resolve_update_steps(deal: dict, *, comps_stale_days: int = COMPS_STALE_DAYS_THRESHOLD) -> list[int]:
    """
    Given an existing deal, decide which steps the update-mode run should execute.

    Returns a sorted list of step numbers. The logic:
      - Step 1 (DataSift):          ALWAYS included
      - Step 2 (Assessor):          included only if `is_assessor_stale()`
      - Step 2.5 (Structural Guard): included iff Step 2 is re-run (depends on buildings_count)
      - Step 3 / 3.5 (Comps):       included only if `is_comps_stale()`
      - Steps 4–9:                   ALWAYS included (fast enough to always refresh)
    """
    steps = [1]

    assessor_needs_refresh = is_assessor_stale(deal)
    if assessor_needs_refresh:
        steps.extend([2, 25])

    comps_need_refresh = is_comps_stale(deal, threshold_days=comps_stale_days)
    if comps_need_refresh:
        # Structural guard must re-run with new assessor data; otherwise skipping
        # is fine (we already have buildings_count on file).
        if not assessor_needs_refresh and 25 not in steps:
            steps.append(25)
        steps.extend([3, 35])

    steps.extend([4, 5, 6, 7, 8, 9])
    return sorted(set(steps))


# ─── Step Pre-Flight Checklists ────────────────────────────────────────────────
# Printed before each browser step as a visible checklist Claude must verify
# before touching the browser. If any item is not confirmed, recover to a clean
# state before proceeding.

STEP_PREFLIGHT = {
    # Steps 1 and 4 are API-first — no browser preflight needed. dossier.py and
    # buyer_finder.py handle auth + errors internally.
    2: [
        "You know which Florida county this address is in (check zip code if unsure)",
        "Navigate to the correct county appraiser website (see Step 2 docstring for URLs)",
        "Search bar on the assessor site is ready for address entry",
        "You will use the assessor's GLA figure as authoritative — do not use SiftMap sqft if different",
        f"Soft timeout: {ASSESSOR_TIMEOUT_SECONDS}s — flag a caveat if the site is slow",
    ],
    3: [
        "Browser is open to redfin.com — NOT an old Redfin search result page",
        "Search bar is ready for address entry",
        "You know the assessor-confirmed GLA from Step 2 (used for all PPSF calculations)",
        "You will classify every comp as As-Is (unrenovated) or ARV (renovated) — not skip any",
        "For every ARV comp: check Zillow price history for a prior purchase price (Wholesale Anchor)",
    ],
}

# ─── Step Output Validators ────────────────────────────────────────────────────
# Defines required fields and warnings after each browser step.
# Format: { step_num: [(json_path, description, severity)] }
# severity: "BLOCK" = pipeline stops if missing | "WARN" = proceed with warning

def _get_nested(deal: dict, path: str):
    """Get a nested value from deal dict using dot notation. Returns None if missing."""
    keys = path.split(".")
    val = deal
    for k in keys:
        if isinstance(val, dict):
            val = val.get(k)
        else:
            return None
    return val

STEP_VALIDATORS = {
    1: [
        ("subject_property.beds",           "Beds count from SiftMap",              "WARN"),
        ("subject_property.gla",            "GLA from SiftMap (Step 2 will confirm)","WARN"),
        ("seller_intel.motivation_level",   "Seller motivation level",              "WARN"),
        ("seller_intel.occupancy",          "Property occupancy status",            "WARN"),
        ("seller_intel.call_history_summary","Call history summary",                "WARN"),
        ("seller_intel.property_status",    "CRM pipeline status (Hot/Warm/Cold/etc.)", "WARN"),
        ("seller_intel.assignee",           "CRM lead assignee (teammate owning the lead)", "WARN"),
        ("seller_intel.datasift_last_pulled_at", "DataSift pull timestamp (needed by Step 2 staleness check)", "WARN"),
    ],
    2: [
        ("subject_property.gla",            "Assessor GLA — ALL PPSF MATH DEPENDS ON THIS", "BLOCK"),
        ("subject_property.year_built",     "Year built (assessor)",                "BLOCK"),
        ("subject_property.legal_owner",    "Legal owner of record",                "WARN"),
        ("subject_property.county",         "County name (needed for assessor routing)", "WARN"),
    ],
    3: [
        ("comps",                           "Comparable sales list",                "BLOCK"),
        ("arv_calculation.final_arv",       "Final ARV",                            "BLOCK"),
        ("comp_analysis.as_is.median_ppsf", "As-Is median PPSF",                    "BLOCK"),
        ("comp_analysis.arv.median_ppsf",   "ARV median PPSF",                      "BLOCK"),
        ("arv_calculation.median_dom_comp_set",  "Median DOM from comp set",        "WARN"),
        ("comp_analysis.wholesale.ppsf",    "Wholesale Anchor PPSF",                "WARN"),
    ],
    4: [
        ("comp_analysis.wholesale.source",  "Wholesale Anchor source (even if formula fallback)", "WARN"),
        # buyers[] is allowed to be empty — market may have no active buyers
    ],
}


def validate_step_output(deal: dict, step_num: int) -> bool:
    """
    Validate deal dict after a browser step completes.
    Returns True if all BLOCK fields are populated.
    Prints warnings for WARN fields that are null.
    Prints errors and returns False if any BLOCK field is null or empty.
    """
    requirements = STEP_VALIDATORS.get(step_num, [])
    if not requirements:
        return True

    all_clear = True
    blocks_failed = []
    warns_failed  = []

    for path, desc, severity in requirements:
        val = _get_nested(deal, path)
        is_empty = (val is None or val == "" or val == [] or val == {})
        if is_empty:
            if severity == "BLOCK":
                blocks_failed.append((path, desc))
                all_clear = False
            else:
                warns_failed.append((path, desc))

    if warns_failed:
        print(f"\n  ⚠  Warnings ({len(warns_failed)} fields null — proceed with caution):")
        for path, desc in warns_failed:
            print(f"     · {desc}  [{path}]")

    if blocks_failed:
        print(f"\n  ✗  VALIDATION FAILED — {len(blocks_failed)} required field(s) are null:")
        for path, desc in blocks_failed:
            print(f"     ✗ {desc}  [{path}]")
        print()
        print("  ─── RECOVERY INSTRUCTIONS ───────────────────────────────")
        if step_num == 2:
            print("  GLA and year_built MUST come from the county assessor.")
            print("  Do not use SiftMap estimates. Re-run Step 2 and search")
            print("  the assessor site for the exact address before continuing.")
        elif step_num == 3:
            print("  The comps list and ARV are required for all downstream math.")
            print("  Re-run the real-estate-comping skill. If fewer than 3 comps")
            print("  exist in the primary search radius, widen to 1 mile and")
            print("  extend the date range to 180 days before giving up.")
        elif step_num == 4:
            print("  The Wholesale Anchor source must be set even if it is the")
            print("  55pct_formula fallback. Update deal.json manually if SiftMap")
            print("  returned no flip comps, and set source to '55pct_formula'.")
        print("  ─────────────────────────────────────────────────────────")
        print(f"\n  Re-run this step: python pipeline.py \"<address>\" --steps {step_num}")

    return all_clear


def print_preflight(step_num: int):
    """Print the pre-flight checklist for a browser step."""
    checklist = STEP_PREFLIGHT.get(step_num)
    if not checklist:
        return
    print(f"\n  ┌─ PRE-FLIGHT CHECKLIST — verify before touching browser ───")
    for i, item in enumerate(checklist, 1):
        print(f"  │  {i}. {item}")
    print(f"  └────────────────────────────────────────────────────────\n")


STEP_REGISTRY = {
    1: ("CRM Lookup (DataSift)",            step1_datasift_lookup),
    2: ("Assessor Cross-Check",             step2_assessor_lookup),
    25:("Structural Anomaly Guard (halt if tripped)", step2_5_structural_guard),
    3: ("Open-Source Comps (As-Is / ARV / Wholesale)", step3_comps_open_source),
    35:("Comp-Set Sanity Check",            step3_5_comp_set_sanity),
    4: ("SiftMap Buyer & Flip Sweep",       step4_siftmap_buyer_sweep),
    5: ("Rehab Scenarios + Estimate",       step5_rehab_and_scenarios),
    6: ("Offer Math",                       step6_offer_math),
    7: ("Auto-Generate Caveats",            step7_generate_caveats),
    8: ("Deal Snapshot & Offer Ladder",     step8_deal_snapshot),
    9: ("Render HTML Report",               None),  # handled separately
}


def run_pipeline(address: str, deal_dir: Path,
                 steps_to_run: list = None, output_html: str = None,
                 *, update_mode: bool = False,
                 comps_stale_days: int = COMPS_STALE_DAYS_THRESHOLD) -> dict:
    """
    Main orchestrator. Runs steps in sequence, saves state after each one.
    Steps 1–4: API-first (DataSift dossier, assessor scrape, comping, buyer sweep)
    Steps 5–7: pure Python math
    Step 8:    HTML renderer

    Modes:
      full (default):   run every step in `steps_to_run` (or all)
      update_mode=True: start from the saved deal, re-pull DataSift always, re-run
                        comps only if older than `comps_stale_days`, always
                        re-render the report. Overrides `steps_to_run`.
    """
    deal_dir.mkdir(parents=True, exist_ok=True)
    deal = load_or_init_deal(deal_dir, address)

    # ── Update-mode resolution ────────────────────────────────────────────────
    if update_mode:
        steps_to_run = resolve_update_steps(deal, comps_stale_days=comps_stale_days)
        deal.setdefault("meta", {})["run_mode"] = "update"
    else:
        steps_to_run = steps_to_run or list(STEP_REGISTRY.keys())
        mode = "partial" if len(steps_to_run) < len(STEP_REGISTRY) else "full"
        deal.setdefault("meta", {})["run_mode"] = mode

    bar = "═" * 60
    print(f"\n{bar}")
    print(f"  FLORIDA CASH REAL ESTATE — UNDERWRITING PIPELINE")
    print(f"  {address}")
    print(f"  {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    print(f"  Mode: {deal['meta']['run_mode']}   Steps: {steps_to_run}")
    if update_mode:
        age_c = _age_days((deal.get("meta") or {}).get("comps_pulled_at"))
        age_a = _age_days((deal.get("meta") or {}).get("assessor_pulled_at"))
        print(f"  Staleness — comps: {age_c:.1f}d ago" if age_c else f"  Staleness — comps: never pulled")
        print(f"              assessor: {age_a:.1f}d ago" if age_a else f"              assessor: never pulled")
    print(f"{bar}\n")

    for step_num in sorted(steps_to_run):
        step_name, step_fn = STEP_REGISTRY.get(step_num, (None, None))
        if not step_name:
            print(f"  ✗ Unknown step: {step_num}")
            continue

        print(f"Step {step_num}: {step_name}")
        print(f"{'─' * 50}")

        try:
            # ── Pre-flight: print browser checklist for Steps 1–4 ─────────────
            if step_num in STEP_PREFLIGHT:
                print_preflight(step_num)

            # Start-of-step timestamp
            step_started_at = datetime.now()
            step_timings = deal["meta"].setdefault("step_timings", {})
            step_timings[str(step_num)] = {
                "started_at": step_started_at.isoformat(),
                "completed_at": "",
                "duration_s": None,
            }

            if step_num == 9:
                step9_render_report(deal, deal_dir, output_html)
            else:
                deal = step_fn(deal)

                # ── Step-specific convenience timestamps + soft timeouts ───────
                now_iso = datetime.now().isoformat()
                if step_num == 1:
                    deal["meta"]["datasift_pulled_at"] = now_iso
                    deal.setdefault("seller_intel", {})["datasift_last_pulled_at"] = now_iso
                elif step_num == 2:
                    deal["meta"]["assessor_pulled_at"] = now_iso
                    elapsed = (datetime.now() - step_started_at).total_seconds()
                    if elapsed > ASSESSOR_TIMEOUT_SECONDS:
                        msg = (
                            f"Assessor lookup took {elapsed:.0f}s "
                            f"(soft limit {ASSESSOR_TIMEOUT_SECONDS}s) — "
                            f"flagging for pipeline calibration."
                        )
                        print(f"  ⚠ {msg}")
                        deal.setdefault("caveats", [])
                        if msg not in deal["caveats"]:
                            deal["caveats"].append(msg)
                        deal["meta"].setdefault("warnings", []).append({
                            "step": 2,
                            "kind": "assessor_timeout_soft",
                            "elapsed_s": round(elapsed, 1),
                            "limit_s": ASSESSOR_TIMEOUT_SECONDS,
                            "at": now_iso,
                        })
                elif step_num == 3:
                    deal["meta"]["comps_pulled_at"] = now_iso

                # ── Zero-comp fallback: Step 3 returning no comps is NOT a hard
                #     error. It means the neighborhood → zip → county waterfall
                #     couldn't find anything, which is a data-availability
                #     problem, not a pipeline bug. Kick to Manual Review so
                #     the acquisitions team gets a usable handoff instead of
                #     a stack trace.
                if step_num == 3 and not (deal.get("comps") or []):
                    rungs = (deal.get("meta", {})
                                  .get("comp_waterfall_rungs")) or []
                    raise ManualReviewRequired(
                        trigger="zero_comps",
                        reasons=[
                            "The comp waterfall (neighborhood 90d → 6mo → 9mo "
                            "→ zip 90d → 6mo → 9mo → county 6mo) returned zero "
                            "comparable sales. Auto-valuation is not possible."
                        ],
                        waterfall_rungs=rungs,
                    )

                # ── Post-step validation: enforce required fields ──────────────
                if step_num in STEP_VALIDATORS:
                    is_valid = validate_step_output(deal, step_num)
                    if not is_valid:
                        save_deal(deal, deal_dir)   # persist partial state for debugging
                        raise ValueError(
                            f"Step {step_num} output validation failed — required fields are null. "
                            f"See RECOVERY INSTRUCTIONS above, then re-run: --steps {step_num}"
                        )

                completed = deal["meta"].setdefault("pipeline_steps_completed", [])
                if step_num not in completed:
                    completed.append(step_num)

                # Close out the step timing record
                step_completed_at = datetime.now()
                duration = (step_completed_at - step_started_at).total_seconds()
                step_timings[str(step_num)].update({
                    "completed_at": step_completed_at.isoformat(),
                    "duration_s":   round(duration, 2),
                })

                save_deal(deal, deal_dir)
            print()
        except ManualReviewRequired as mr:
            # Clean exit: write the Manual Review doc, mark deal state, bail.
            print(f"\n  ✦ MANUAL REVIEW REQUIRED — {mr.trigger}")
            for r in mr.reasons:
                print(f"     · {r}")

            deal.setdefault("meta", {})["manual_review_status"] = {
                "triggered_at_step": step_num,
                "trigger": mr.trigger,
                "reasons": mr.reasons,
                "timestamp": datetime.now().isoformat(),
            }
            save_deal(deal, deal_dir)

            try:
                from generate_manual_review_doc import write_manual_review
                out = write_manual_review(
                    deal,
                    deal_dir,
                    trigger=mr.trigger,
                    reasons=mr.reasons,
                    waterfall_rungs=mr.waterfall_rungs,
                )
                print(f"  → Manual Review doc: {out['html']}")
                if out.get("pdf"):
                    print(f"  → Manual Review PDF: {out['pdf']}")
            except Exception as ge:
                print(f"  ⚠ Manual Review doc generation failed: {ge}")

            print(f"\n{bar}")
            print(f"  Pipeline halted — manual underwriting required")
            print(f"  Deal folder: {deal_dir}")
            print(f"{bar}\n")
            return deal
        except Exception as e:
            print(f"\n  ✗ Step {step_num} FAILED: {e}")
            save_deal(deal, deal_dir)
            print(f"  deal.json saved — fix the issue and re-run with --steps {step_num}")
            raise

    print(f"{bar}")
    print(f"  Pipeline complete")
    print(f"  Deal folder: {deal_dir}")
    if output_html:
        print(f"  Report:      {output_html}")
    print(f"{bar}\n")
    return deal


# ─── CLI Entry Point ───────────────────────────────────────────────────────────

if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Florida Cash Real Estate Underwriting Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python pipeline.py "9289 92nd Way N, Pinellas Park, FL 33782"
  python pipeline.py "123 Main St, Tampa, FL" --steps 5,6,7,8,9
  python pipeline.py "123 Main St, Tampa, FL" --deal-dir ./Reports/123-main --steps 9
  python pipeline.py "123 Main St, Tampa, FL" --update
        """
    )
    parser.add_argument("address", help="Full property address including city, state, zip")
    parser.add_argument("--deal-dir", default=None,
                        help="Deal folder path (default: Reports/<Street Address - City>/)")
    parser.add_argument("--steps", default=None,
                        help="Comma-separated step numbers to run (default: all steps 1–9)")
    parser.add_argument("--output", default=None,
                        help="Output HTML file path (default: <deal-dir>/report.html)")
    parser.add_argument("--update", action="store_true",
                        help="Underwriting-update mode: refresh an existing deal — "
                             "always re-pull DataSift, re-run comps only if stale "
                             f"(>{COMPS_STALE_DAYS_THRESHOLD} days old), always re-render report.")
    parser.add_argument("--comps-stale-days", type=int, default=COMPS_STALE_DAYS_THRESHOLD,
                        help=f"Override the comps staleness threshold "
                             f"(default: {COMPS_STALE_DAYS_THRESHOLD} days)")
    args = parser.parse_args()

    # Resolve deal directory — named after the street address + city
    if args.deal_dir:
        deal_dir = Path(args.deal_dir)
    else:
        reports_dir = Path(__file__).parent.parent / "Reports"
        deal_dir    = reports_dir / address_to_folder_name(args.address)

    steps = [int(s.strip()) for s in args.steps.split(",")] if args.steps else None

    run_pipeline(
        args.address, deal_dir, steps, args.output,
        update_mode=args.update,
        comps_stale_days=args.comps_stale_days,
    )
