"""Farm rank: high demand, high opportunity, inside the value band.

    python Skills/marketing/farm-rank/scripts/farm_rank.py --county Wake --state NC --property-type sfr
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
from market_packet import DETAIL_CAP, as_percent, fail, farm_rank, need_type  # noqa: E402


def digest(result: dict) -> str:
    county = result["county"]
    band = result.get("value_band") or {}
    lines = [
        f"# {county['name']}, {county['state']} farm rank",
        f"Type: {', '.join(result['property_types'])}. Value band {band.get('low')} to {band.get('high')}.",
    ]
    if result.get("unique_buyers_missing"):
        lines.append("Unique-buyer demand was not pulled. Do not crown a ZIP on raw investor count.")
    for row in result.get("farm") or []:
        lines.append(
            f"{row.get('rank')}. {row['zip']}: Demand Score {row.get('demand_score')}, "
            f"{row.get('unique_buyers')} unique buyers, {row.get('investor_transactions')} investor transactions, "
            f"DOM {row.get('median_days_on_market')}."
        )
    for row in result.get("refused") or []:
        lines.append(f"Not farmed: {row['zip']} ({', '.join(row.get('reasons') or [])}).")
    for note in result.get("notes") or []:
        lines.append(note)
    return "\n".join(lines)


def run_safely(county: str = "", state: str = "", property_type: str = "", spend_usage: bool = True,
               detail_cap: int = DETAIL_CAP) -> dict:
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    try:
        result = farm_rank(Account(), county, state, types, spend_usage=spend_usage, detail_cap=detail_cap)
        out = {"ok": True, "exit_code": 0, **as_percent(result)}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Farm rank")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--no-usage", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.county, args.state, args.property_type, spend_usage=not args.no_usage)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
