"""SiftMap property counts, plus Off-Market Investor Score when the county has it.

    python Skills/marketing/property-counts/scripts/property_counts.py --county Wake --state NC --property-type sfr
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
from market_packet import fail, need_type, property_counts  # noqa: E402


def digest(result: dict) -> str:
    county = result["county"]
    lines = [
        f"# {county['name']}, {county['state']} property counts",
        f"Type: {', '.join(result['property_types'])}. {result.get('window')}.",
        f"County inventory: {result.get('county_inventory')}.",
        f"ZIP rows: {result.get('zip_count')}. Neighborhood rows: {result.get('neighborhood_count')}.",
    ]
    if result.get("ai_licensed"):
        acc = result.get("sold_accuracy") or {}
        lines.append(
            f"Off-Market Investor Score is on. 40-100 inventory: {result.get('score_40_100')}. "
            f"Sold Properties 40-100: {acc.get('score_40_100')} of {acc.get('investor_sales')} "
            f"investor sales, prediction rate {acc.get('prediction_rate')}."
        )
    else:
        lines.append("Off-Market Investor Score is not on for this county.")
    asked = result.get("asked")
    if asked:
        lines.append(json.dumps(asked, ensure_ascii=False))
    for note in result.get("notes") or []:
        lines.append(note)
    return "\n".join(lines)


def run_safely(county: str = "", state: str = "", property_type: str = "", zip_code: str = "",
               neighborhood: str = "") -> dict:
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    try:
        result = property_counts(
            Account(), county, state, types, zip_code=zip_code.strip(), neighborhood=neighborhood.strip(),
        )
        out = {"ok": True, "exit_code": 0, **result}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Property counts")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--zip", default="")
    parser.add_argument("--neighborhood", default="")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.county, args.state, args.property_type, args.zip, args.neighborhood)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
