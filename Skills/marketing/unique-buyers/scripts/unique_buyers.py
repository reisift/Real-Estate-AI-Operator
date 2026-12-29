"""Unique investor-buyer counts from SiftMap History. Names never leave this script.

    python Skills/marketing/unique-buyers/scripts/unique_buyers.py --county Wake --state NC --property-type sfr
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
from market_packet import DETAIL_CAP, fail, need_type, unique_buyers  # noqa: E402


def digest(result: dict) -> str:
    county = result["county"]
    lines = [
        f"# {county['name']}, {county['state']} unique buyers",
        f"Type: {', '.join(result['property_types'])}. {result.get('window')}.",
        f"Usage opens: {result.get('usage_opens')}.",
    ]
    if result.get("unique_buyers_missing"):
        lines.append("Unique-buyer demand was not pulled. Do not treat raw investor transactions as unique demand.")
    asked = result.get("asked_zip")
    if asked:
        lines.append(f"{asked.get('zip')}: {asked.get('unique_buyers')} unique buyers, {asked.get('inv_trans_12mo')} investor sales.")
    else:
        for row in (result.get("zips") or [])[:8]:
            lines.append(f"{row.get('zip')}: {row.get('unique_buyers')} unique buyers.")
    for note in result.get("notes") or []:
        lines.append(note)
    return "\n".join(lines)


def run_safely(county: str = "", state: str = "", property_type: str = "", zip_code: str = "",
               spend_usage: bool = True, detail_cap: int = DETAIL_CAP) -> dict:
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    try:
        result = unique_buyers(
            Account(), county, state, types, zip_code=zip_code.strip(),
            spend_usage=spend_usage, detail_cap=detail_cap,
        )
        out = {"ok": True, "exit_code": 0, **result}
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="Unique buyers")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--zip", default="")
    parser.add_argument("--no-usage", action="store_true")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.county, args.state, args.property_type, args.zip, spend_usage=not args.no_usage)
    print(json.dumps(result, indent=2, ensure_ascii=False) if args.json else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
