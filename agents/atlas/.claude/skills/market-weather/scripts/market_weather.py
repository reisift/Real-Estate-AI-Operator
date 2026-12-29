"""Market Finder weather for a county, ZIP, or neighborhood.

    python Skills/marketing/market-weather/scripts/market_weather.py --county Wake --state NC --property-type sfr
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
from market_packet import fail, need_type, weather  # noqa: E402


def digest(result: dict) -> str:
    county = result["county"]
    card = result.get("county_card") or {}
    lines = [
        f"# {county['name']}, {county['state']} market weather",
        result.get("window") or "",
        f"County: {card.get('investor_transactions')} investor transactions, "
        f"median value {card.get('median_value')}, DOM {card.get('median_days_on_market')}, "
        f"homes on market {card.get('homes_on_market')}, homes sold last month {card.get('homes_sold_last_month')}.",
        f"{result.get('zip_count')} ZIPs, {result.get('neighborhood_count')} neighborhoods.",
    ]
    asked = result.get("asked_zip") or result.get("asked_neighborhood")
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
        result = weather(Account(), county, state, types, zip_code=zip_code.strip(), neighborhood=neighborhood.strip())
        out = {"ok": True, "exit_code": 0, **result}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Market Finder weather")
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
