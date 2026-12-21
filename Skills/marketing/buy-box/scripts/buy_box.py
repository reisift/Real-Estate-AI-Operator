"""Buy box from Sold Properties combinations, then the SiftMap remainder.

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


def digest(result: dict) -> str:
    county = result["county"]
    avg = result.get("averages") or {}
    lines = [
        f"# {county['name']}, {county['state']} buy box",
        f"Type: {', '.join(result['property_types'])}. {result.get('investor_sales')} Sold Properties rows.",
        f"Averages: year built {avg.get('year_built')}, sqft {avg.get('sqft')}, years owned {avg.get('years_owned')}.",
        f"SiftMap remainder: {result.get('remainder')}.",
    ]
    for row in result.get("combinations") or []:
        lines.append(
            f"{row.get('investor_sales')} sales: year {row.get('year_built')}, sqft {row.get('sqft')}, "
            f"owned {row.get('years_owned')}."
        )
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
