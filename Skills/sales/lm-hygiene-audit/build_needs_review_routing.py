#!/usr/bin/env python3
"""
build_needs_review_routing.py — apply Tyler's approved routing rule to the
156 Needs Review records and write a routing CSV that execute.py can consume.

Rule (Tyler-approved April 28, 2026):

  Hot bar (uniform): AI ≥ 90 AND has REAL distressor AND equity ≥ 50%
  Real distressors EXCLUDE: senior_homeowners, low_income.

  For records that don't pass the Hot bar:
    - prior temp Hot/Warm with AI ≥ 40 (or no AI) → Warm
    - AI ≥ 80 → Warm
    - AI ≥ 60 with any distressor → Warm
    - everything else → Cold

  Non-MAKE-OFFER records:
    - listed                   → Lost Deal
    - lost_deal                → Lost Deal
    - follow_up                → Lost Deal (Tyler's call)
    - Ghosting Lead            → Ghosting
    - not_interested           → Not Interested
    - Cold Lead / Warm Lead / Hot Lead → matching column (status correct)
    - new_lead (active in Needs Review) → apply same rule as MAKE OFFER

Output: a routing CSV with columns matching what execute.py expects, plus
the recommended target column. Then execute.py just reads target_column and
fires the move_card calls.
"""
from __future__ import annotations
import csv
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]

CACHE = Path("/tmp/needs_review_enrich.json")
INPUT_CSV = (FCRE_ROOT
             / "Administrative/QA/Resources/audits"
             / "lm-hygiene-2026-04-28-needs-review.csv")
OUT_CSV = (FCRE_ROOT
           / "Administrative/QA/Resources/audits"
           / "lm-hygiene-2026-04-28-needs-review-routing.csv")

# LM column UUIDs
COLS = {
    "new_lead":        "3e25a2cd-b5e9-49c6-b242-640ad29630b4",
    "no_contact_new":  "5e74b242-43b9-4d85-a7bf-bf37f7fea36d",
    "nurture_new":     "1f7a9f1e-d8bf-4863-badb-e8faf26f2457",
    "cold":            "00e807ec-348b-410c-923d-d1244a5c9cc2",
    "warm":            "8f3374d8-93c5-487d-8dfa-8acea7fb43c7",
    "hot":             "1a7d1fda-0fda-4fa0-aa4e-ecb17d1ba915",
    "needs_review":    "34656a91-190e-48cd-8ccf-368244000923",
    "ghosting":        "2d886e82-0ce8-4cc3-8abc-cffc04fc452a",
    "not_interested":  "5ec76739-4412-4963-be49-9ba92102848f",
    "dead_lead":       "aced3bdc-aeab-44e6-8701-c88b0e6a2690",
    "lost_deal":       "a87093ba-8a7a-4afa-9f90-0e281436789a",
}

REAL_DISTRESSORS = {
    "probate properties", "pre probate", "lpendens", "vacant property",
    "recent deliquent", "other lien", "bad credit", "divorce property",
    "court order", "final judgment",
}


def safe_int(s):
    try: return int(s)
    except: return None


def safe_float(s):
    try: return float(s)
    except: return None


def temperature_for(uuid: str, prior_temp: str, cache_entry: dict) -> str:
    pt = (prior_temp or "").lower()
    distressors = cache_entry.get("distressors") or []
    inv = safe_int(cache_entry.get("investor_score"))
    eq  = safe_float(cache_entry.get("equity_percent"))
    real_d = any(d in REAL_DISTRESSORS for d in distressors)
    any_d  = bool(distressors)

    # Hot bar
    if inv is not None and inv >= 90 and real_d and eq is not None and eq >= 50:
        return "Hot"

    # Prior-temp soft preserve (downgraded — never push back to Hot via prior alone)
    if pt == "hot lead" and (inv is None or inv >= 40):
        return "Warm"
    if pt == "warm lead" and (inv is None or inv >= 40):
        return "Warm"

    # AI matrix
    if inv is None:
        return "Cold"
    if inv >= 80:
        return "Warm"
    if inv >= 60 and any_d:
        return "Warm"
    return "Cold"


def main() -> int:
    cache = json.loads(CACHE.read_text())

    with open(INPUT_CSV) as f:
        rows = list(csv.DictReader(f))

    fields = [
        "record_uuid", "address", "city", "current_status", "current_phase",
        "prior_temperature", "investor_score", "equity_percent", "distressors",
        "target_column_name", "target_column_uuid", "card_uuid",
    ]

    counts: dict[str, int] = {}

    with open(OUT_CSV, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for r in rows:
            uuid = r["record_uuid"]
            e = cache.get(uuid, {})
            status = r["current_status"]
            target_name: str
            target_uuid: str

            if status == "MAKE OFFER":
                t = temperature_for(uuid, r.get("prior_temperature",""), e)
                target_name = f"{t} Leads"
                target_uuid = COLS[t.lower()]
            elif status == "listed" or status == "lost_deal" or status == "follow_up":
                target_name = "Lost Deal"
                target_uuid = COLS["lost_deal"]
            elif status == "Ghosting Lead":
                target_name = "Ghosting"
                target_uuid = COLS["ghosting"]
            elif status == "not_interested":
                target_name = "Not Interested"
                target_uuid = COLS["not_interested"]
            elif status == "Cold Lead":
                target_name = "Cold Leads"
                target_uuid = COLS["cold"]
            elif status == "Warm Lead":
                target_name = "Warm Leads"
                target_uuid = COLS["warm"]
            elif status == "Hot Lead":
                target_name = "Hot Leads"
                target_uuid = COLS["hot"]
            elif status == "new_lead":
                # Active new_lead in Needs Review — apply same MAKE OFFER rule
                t = temperature_for(uuid, r.get("prior_temperature",""), e)
                target_name = f"{t} Leads (from-new-lead)"
                target_uuid = COLS[t.lower()]
            else:
                target_name = "UNKNOWN"
                target_uuid = ""

            counts[target_name] = counts.get(target_name, 0) + 1

            w.writerow({
                "record_uuid":        uuid,
                "address":            r["address"],
                "city":               r["city"],
                "current_status":     status,
                "current_phase":      r["current_phase"],
                "prior_temperature":  r.get("prior_temperature",""),
                "investor_score":     e.get("investor_score"),
                "equity_percent":     e.get("equity_percent"),
                "distressors":        "; ".join(e.get("distressors", [])),
                "target_column_name": target_name,
                "target_column_uuid": target_uuid,
                "card_uuid":          r["card_uuid"],
            })

    print(f"Routing CSV: {OUT_CSV}\n")
    for name, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"  {n:4}  → {name}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
