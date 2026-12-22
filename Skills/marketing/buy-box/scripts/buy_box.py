"""Buy box: the property avatar investors bought, the situations that sold, and what marketing to it reaches.

    python Skills/marketing/buy-box/scripts/buy_box.py --county Wake --state NC --property-type sfr
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
for _parent in SKILL.parents:
    if (_parent / "clients" / "datasift_account.py").is_file():
        sys.path.insert(0, str(_parent / "clients"))
        break

from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402
from market_packet import buy_box, fail, need_type  # noqa: E402


def _reach(rung: dict) -> str:
    doors = rung.get("doors_per_sale")
    rec_share = f" ({rung['records_share']} of avatar)" if rung.get("records_share") else ""
    sales_share = f" ({rung['sales_share']} captured)" if rung.get("sales_share") else ""
    tail = f", {doors} doors per sale" if doors is not None else ""
    return (f"{rung.get('records')} records{rec_share}, {rung.get('investor_sales')} investor sales{sales_share}, "
            f"{rung.get('unique_buyers')} unique buyers{tail}")


def digest(result: dict) -> str:
    county = result["county"]
    avatar = result.get("avatar") or {}
    years = avatar.get("year_built") or {}
    band = avatar.get("value_band") or {}
    sqft = avatar.get("sqft") or {}
    tenure = avatar.get("seller_years_owned") or {}
    lines = [
        f"# {county['name']}, {county['state']} buy box",
        f"Type: {', '.join(result['property_types'])}. {result.get('window')}: "
        f"{result.get('investor_sales')} investor sales, {result.get('unique_buyers')} unique buyers.",
    ]
    parts = []
    if years:
        parts.append(f"built {years.get('low')}-{years.get('high')} ({years.get('covers')} of investor sales)")
    if band:
        parts.append(f"value {band.get('low')} to {band.get('high')}")
    parts.append(f"ZIPs {', '.join(avatar.get('zips') or [])} ({avatar.get('zip_source')})")
    lines.append("Avatar: " + ", ".join(parts) + ".")
    if sqft:
        lines.append(f"Sqft {sqft.get('low')}-{sqft.get('high')} ({sqft.get('covers')} of sales). Shown, not filtered.")
    if tenure:
        low, high = tenure.get("middle_half") or [None, None]
        lines.append(
            f"Sellers had owned it a median {tenure.get('median')} years (middle half {low}-{high}), "
            f"on {tenure.get('rows')} of {tenure.get('of')} sales. Shown, not filtered."
        )
    base = result.get("base") or {}
    lines.append(f"Avatar alone: {_reach(base)}.")
    buckets = result.get("buckets") or []
    if buckets:
        lines.append("Buckets (mutually exclusive — prioritize top to bottom):")
        for row in buckets:
            extra = ""
            if "sold_ai_score_40_plus" in row:
                extra = f" ({row['sold_ai_score_40_plus']} of those sales had AI Score 40+)"
            lines.append(f"- {row['layers'][0]}: {_reach(row)}{extra}.")
    score_bands = result.get("ai_score_breakdown") or []
    if score_bands:
        tail = "" if result.get("score_unlocked") else " (Sold Properties only; SiftMap counts need score add-on)"
        lines.append(f"AI Score breakdown{tail}:")
        for row in score_bands:
            if not row.get("investor_sales") and not row.get("records"):
                continue
            if row.get("records") is not None:
                lines.append(f"- {row['layers'][0]}: {_reach(row)}.")
            else:
                lines.append(
                    f"- {row['layers'][0]}: {row.get('investor_sales')} investor sales "
                    f"({row.get('sales_share')} of avatar), {row.get('unique_buyers')} unique buyers."
                )
    combos = result.get("combinations") or []
    if combos:
        lines.append("Combo niches (AND, fewest doors/sale):")
        for row in combos:
            lines.append(f"- {' AND '.join(row['layers'])}: {_reach(row)}.")
    situations = result.get("situations") or []
    if situations:
        lines.append("Single distressors and equity, fewest doors per investor sale to widest (overlap included):")
        for row in situations:
            doors = f"{row.get('doors_per_sale')} doors/sale" if row.get("doors_per_sale") is not None else "no count"
            turns = ", turns over" if row.get("turns_over") else ""
            lines.append(
                f"- {row['layers'][0]}: {doors}, {row.get('records')} records, "
                f"{row.get('investor_sales')} sales ({row.get('share')}){turns}."
            )
    stack = result.get("stack") or []
    if stack:
        lines.append("Data priority pyramid (tightest to widest, cumulative OR):")
        for i, rung in enumerate(stack, 1):
            label = rung["layers"][0] if i == 1 else f"+ {rung['layers'][-1]}"
            lines.append(f"{i}. {label}: {_reach(rung)}.")
    for note in result.get("notes") or []:
        lines.append(note)
    return "\n".join(lines)


def run_safely(county: str = "", state: str = "", property_type: str = "", zip_code: str = "") -> dict:
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    try:
        result = buy_box(Account(), county, state, types, zip_code=zip_code.strip())
        out = {"ok": True, "exit_code": 0, **result}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Buy box")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--zip", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.county, args.state, args.property_type, args.zip)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
