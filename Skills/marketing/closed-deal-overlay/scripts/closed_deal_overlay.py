"""Closed-deal overlay: their closings against the farm.

    python Skills/marketing/closed-deal-overlay/scripts/closed_deal_overlay.py --county Wake --state NC --property-type sfr --addresses addresses.txt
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
from market_packet import closed_deal_overlay, fail, need_type  # noqa: E402


def digest(result: dict) -> str:
    county = result["county"]
    lines = [
        f"# {county['name']}, {county['state']} closed-deal overlay",
        f"{result.get('matched')} of {result.get('closings')} closings matched. Farm share {result.get('farm_share')}.",
        f"Keep closing: {', '.join(result.get('keep_closing') or []) or 'none'}.",
        f"Farm ZIPs with no closings: {', '.join(result.get('farm_zips_with_no_closings') or []) or 'none'}.",
    ]
    if result.get("sample_thin"):
        lines.append("Fewer than 4 closings. Too thin to rewrite the market value band.")
    if result.get("unmatched"):
        lines.append("Unmatched: " + "; ".join(result["unmatched"][:8]))
    for note in result.get("notes") or []:
        lines.append(note)
    return "\n".join(lines)


def run_safely(county: str = "", state: str = "", property_type: str = "", addresses: str = "",
               spend_usage: bool = False) -> dict:
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    try:
        result = closed_deal_overlay(Account(), county, state, types, addresses, spend_usage=spend_usage)
        if result.get("ok") is False:
            return result
        out = {"ok": True, "exit_code": 0, **result}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Closed-deal overlay")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--addresses", default="")
    parser.add_argument("--spend-usage", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    text = Path(args.addresses).read_text(encoding="utf-8") if args.addresses and Path(args.addresses).is_file() else args.addresses
    result = run_safely(args.county, args.state, args.property_type, text, spend_usage=args.spend_usage)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
