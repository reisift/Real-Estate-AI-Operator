"""Leads overlay: account records or pasted addresses against the farm.

    python Skills/marketing/leads-overlay/scripts/leads_overlay.py --county Wake --state NC --property-type sfr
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
from market_packet import fail, leads_overlay, need_type  # noqa: E402


def digest(result: dict) -> str:
    county = result["county"]
    lines = [
        f"# {county['name']}, {county['state']} leads overlay",
        f"{result.get('lead_count')} leads. {result.get('sold_or_lost')} already sold.",
    ]
    for row in result.get("by_zip") or []:
        farm = "in farm" if row.get("in_farm") else "not in farm" if row.get("in_farm") is False else "farm unknown"
        lines.append(f"{row['zip']}: {row['leads']} leads, {farm}.")
    for note in result.get("notes") or []:
        lines.append(note)
    return "\n".join(lines)


def run_safely(county: str = "", state: str = "", property_type: str = "", addresses: str = "",
               source: str = "account") -> dict:
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    try:
        result = leads_overlay(Account(), county, state, types, addresses=addresses, source=source)
        out = {"ok": True, "exit_code": 0, **result}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Leads overlay")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--addresses", default="")
    parser.add_argument("--source", default="account")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    text = Path(args.addresses).read_text(encoding="utf-8") if args.addresses and Path(args.addresses).is_file() else args.addresses
    result = run_safely(args.county, args.state, args.property_type, text, args.source)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
