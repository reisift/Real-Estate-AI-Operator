#!/usr/bin/env python3
"""
gla_anomaly_check.py — Anomaly guards for Florida Cash Real Estate underwriting.

TWO CHECKS, TWO DIFFERENT POINTS IN THE PIPELINE:

1. structural_anomaly_check(buildings_count)
   Runs BEFORE comps (Step 2.5). Only trips on a structural signal that makes
   single-family PPSF comping invalid at the source — e.g. duplex/ADU combined
   into one GLA figure. This is NOT a statistical check and does not need comps.

2. comp_set_sanity_check(subject_gla, subject_lot_sqft, comps)
   Runs AFTER the comp waterfall (Step 3.5). Uses the COMP-SET median (the 9-comp
   sweet-spot pool, not a zip-wide median) because neighborhoods inside a zip
   vary too much for zip median to mean anything. Since the comp waterfall
   already filters by sqft ±, this check should normally pass — it is a sanity
   net that flags drift in the Caveats section but does not halt the pipeline.

3. Zero-comp fallback (handled in pipeline.py at Step 3)
   If the comp waterfall returns zero comps at its final rung, we do NOT
   continue to auto-valuation. The deal is kicked to a Manual Review document
   (see generate_manual_review_doc.py) with the available subject dossier,
   a list of what was tried, and why auto-valuation failed.

Rationale for the relocation (2026-04 update):
- Previous version checked zip-wide median GLA BEFORE comping. A zip can span
  multiple distinct neighborhoods with very different product sizes, so the zip
  median was a noisy denominator that caused false halts.
- The comp waterfall (neighborhood → zip → county) already filters by sqft ±,
  so by the time comps come back, the cohort IS the right denominator.
"""

from __future__ import annotations
from typing import Optional, Iterable


# ─── Thresholds ───────────────────────────────────────────────────────────────
GLA_LARGE_MULTIPLIER = 1.5   # subject > 1.5× comp-set median GLA → flag
GLA_SMALL_MULTIPLIER = 0.5   # subject < 0.5× comp-set median GLA → flag
LOT_MULTIPLIER       = 2.0   # subject lot > 2× comp-set median lot → flag
MIN_COMP_SAMPLE      = 3     # need at least this many comps to compute a median


# ─── Helpers ──────────────────────────────────────────────────────────────────
def _median(xs: Iterable[Optional[float]]) -> Optional[float]:
    xs = sorted([x for x in xs if x is not None and x > 0])
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 == 1 else (xs[n // 2 - 1] + xs[n // 2]) / 2


def _extract_number(comp: dict, *keys: str) -> Optional[float]:
    """Grab the first numeric value matching any of the candidate keys."""
    for k in keys:
        v = comp.get(k)
        if isinstance(v, (int, float)) and v > 0:
            return float(v)
    return None


# ─── 1. Structural Anomaly Guard (pre-comp) ──────────────────────────────────
def structural_anomaly_check(subject_buildings_count: Optional[int]) -> dict:
    """
    Pre-comp structural check. Only trips on buildings_count >= 2.

    A multi-building config (duplex, SFH + ADU, house + garage apartment)
    reports a combined GLA that breaks single-family PPSF comping at the
    source — no amount of comp filtering fixes it. These deals need eyes-on
    review: split the GLA, find true duplex comps, or use cost/income approach.

    Returns:
      {
        "anomaly": bool,
        "reasons": [str, ...],
        "recommendation": str,
      }
    """
    reasons: list[str] = []

    if subject_buildings_count and subject_buildings_count >= 2:
        reasons.append(
            f"buildings_count = {subject_buildings_count} (multi-building config — "
            "GLA likely combines SFH + secondary structure; single-family PPSF "
            "comps will not apply cleanly)"
        )

    anomaly = len(reasons) > 0
    rec = (
        "HALT AUTO-VALUATION. Generate Manual Review document. This deal needs "
        "eyes-on review: split GLA between main + ADU, find true duplex comps, "
        "or use cost/income approach."
        if anomaly
        else "PROCEED to comp waterfall."
    )

    return {
        "anomaly": anomaly,
        "reasons": reasons,
        "recommendation": rec,
    }


# ─── 2. Comp-Set Sanity Check (post-comp) ────────────────────────────────────
def comp_set_sanity_check(
    *,
    subject_gla: float,
    subject_lot_sqft: Optional[float],
    comps: list[dict],
) -> dict:
    """
    Post-comp sanity net. Computes the median GLA and lot size of the actual
    comp set returned by the waterfall, then compares the subject against
    those medians.

    Because the comp waterfall already filters by sqft ±, this check should
    normally pass. If it trips, it usually means the waterfall had to widen
    into county (Rung 7) and pulled comps from a different product class —
    flag it in the Caveats section of the report but do NOT halt.

    Expected comp dict keys (checks all variants):
      GLA:       "gla" | "squareFeet" | "square_feet" | "sqft"
      Lot size:  "lot_sqft" | "lotSquareFeet" | "lot_size_sqft"

    Returns:
      {
        "sanity_ok": bool,                  # True if subject sits in the cohort
        "flags": [str, ...],                # plain-English reasons if tripped
        "comp_median_gla": float | None,
        "comp_median_lot": float | None,
        "sample_size": int,
        "subject_gla_ratio": float | None,  # subject_gla / comp_median_gla
        "subject_lot_ratio": float | None,
        "recommendation": str,
      }
    """
    flags: list[str] = []

    glas = [_extract_number(c, "gla", "squareFeet", "square_feet", "sqft") for c in comps]
    lots = [_extract_number(c, "lot_sqft", "lotSquareFeet", "lot_size_sqft") for c in comps]

    med_gla = _median(glas)
    med_lot = _median(lots)
    sample  = sum(1 for x in glas if x)

    subject_gla_ratio = (subject_gla / med_gla) if (subject_gla and med_gla) else None
    subject_lot_ratio = (subject_lot_sqft / med_lot) if (subject_lot_sqft and med_lot) else None

    if sample < MIN_COMP_SAMPLE or not med_gla:
        return {
            "sanity_ok": True,  # no sample to compare against — don't block
            "flags": [f"comp sample too small ({sample}) — sanity check skipped"],
            "comp_median_gla": med_gla,
            "comp_median_lot": med_lot,
            "sample_size": sample,
            "subject_gla_ratio": subject_gla_ratio,
            "subject_lot_ratio": subject_lot_ratio,
            "recommendation": "PROCEED (comp-set sanity check skipped — small sample).",
        }

    if subject_gla > med_gla * GLA_LARGE_MULTIPLIER:
        flags.append(
            f"subject GLA {subject_gla:,.0f} sf is {subject_gla_ratio:.1f}× the "
            f"comp-set median ({med_gla:,.0f} sf, n={sample}). The waterfall "
            "likely widened into a different product class — weight comps "
            "conservatively."
        )
    elif subject_gla < med_gla * GLA_SMALL_MULTIPLIER:
        flags.append(
            f"subject GLA {subject_gla:,.0f} sf is {subject_gla_ratio:.1%} of the "
            f"comp-set median ({med_gla:,.0f} sf, n={sample}). Possible assessor "
            "error or undersized structure — verify GLA before trusting PPSF."
        )

    if subject_lot_sqft and med_lot and subject_lot_ratio and subject_lot_ratio > LOT_MULTIPLIER:
        flags.append(
            f"subject lot {subject_lot_sqft:,.0f} sf is {subject_lot_ratio:.1f}× "
            f"the comp-set median ({med_lot:,.0f} sf). Possible double/split lot — "
            "flag for Best-Use analysis; improved value and land value may diverge."
        )

    sanity_ok = len(flags) == 0
    rec = (
        "PROCEED to valuation. Comp set is aligned with subject."
        if sanity_ok
        else "PROCEED with caution. Flag the listed items in the Caveats section "
             "of the report and discount-weight the confidence on ARV."
    )

    return {
        "sanity_ok": sanity_ok,
        "flags": flags,
        "comp_median_gla": med_gla,
        "comp_median_lot": med_lot,
        "sample_size": sample,
        "subject_gla_ratio": subject_gla_ratio,
        "subject_lot_ratio": subject_lot_ratio,
        "recommendation": rec,
    }


# ─── Backwards-compat shim ────────────────────────────────────────────────────
# Older callers imported `check_anomaly` directly. Route them to the structural
# guard so nothing breaks in flight — the old zip-median behaviour is retired.
def check_anomaly(*args, **kwargs) -> dict:
    """
    Deprecated. The pre-comp portion is now `structural_anomaly_check`; the
    post-comp portion is `comp_set_sanity_check`. This shim keeps old imports
    working but only returns the structural result.
    """
    buildings = kwargs.get("subject_buildings_count")
    result = structural_anomaly_check(buildings)
    # Normalize field names to the pre-refactor shape
    return {
        "anomaly": result["anomaly"],
        "reasons": result["reasons"],
        "recommendation": result["recommendation"],
        "median_zip_gla": None,
        "median_zip_lot": None,
        "sample_size": 0,
    }


# ─── CLI ──────────────────────────────────────────────────────────────────────
def main():
    import argparse, json
    p = argparse.ArgumentParser(
        description="Run the structural (pre-comp) or comp-set (post-comp) "
                    "anomaly guard."
    )
    sub = p.add_subparsers(dest="mode", required=True)

    s1 = sub.add_parser("structural", help="Pre-comp structural guard")
    s1.add_argument("--buildings", type=int, required=True)

    s2 = sub.add_parser("sanity", help="Post-comp comp-set sanity check")
    s2.add_argument("--gla", type=float, required=True)
    s2.add_argument("--lot", type=float, default=None)
    s2.add_argument("--comps-json", required=True,
                    help="Path to JSON file with a list of comp dicts")

    args = p.parse_args()

    if args.mode == "structural":
        result = structural_anomaly_check(args.buildings)
    else:
        with open(args.comps_json) as f:
            comps = json.load(f)
        result = comp_set_sanity_check(
            subject_gla=args.gla,
            subject_lot_sqft=args.lot,
            comps=comps,
        )

    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
