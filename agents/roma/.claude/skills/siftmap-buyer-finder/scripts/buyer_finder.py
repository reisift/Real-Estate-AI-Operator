"""Ranked cash-buyer list around one property or ZIP, from SiftMap sale history.

    python Skills/sales/siftmap-buyer-finder/scripts/buyer_finder.py --address "606 W Yukon St, Tampa, FL 33604"
    python Skills/sales/siftmap-buyer-finder/scripts/buyer_finder.py --zip 33604 --county Hillsborough --state FL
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

from buyer_list import PAID_CAP, TIERS, WINDOW_MONTHS, build, resolve_subject  # noqa: E402
from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402
from market_packet import fail, parse_types  # noqa: E402

def _money(value) -> str:
    return f"${value:,.0f}" if isinstance(value, (int, float)) else "n/a"


def buyer_line(b: dict) -> str:
    parts = [f"{b['entity']}: {b['primary_strategy']}, {b['deal_count']} buy{'s' if b['deal_count'] != 1 else ''}"]
    if b.get("portfolio_size"):
        tag = " active" if b.get("portfolio_tag") == "ACTIVE_PORTFOLIO" else ""
        parts.append(f"owns {b['portfolio_size']}{tag}")
    if b.get("cash_ratio") is not None:
        parts.append(f"{round(b['cash_ratio'] * 100)}% cash")
    if b.get("median_ppsf"):
        parts.append(f"${b['median_ppsf']:,.0f}/sqft")
    if b.get("price_low"):
        low, high = b["price_low"], b.get("price_high") or b["price_low"]
        parts.append(_money(low) if low == high else f"{_money(low)}-{_money(high)}")
    if b.get("most_recent"):
        parts.append(f"last {b['most_recent']}")
    return ", ".join(parts)


def digest(result: dict) -> str:
    s = result["summary"]
    lines = [
        f"# Buyers in {result['zip']}, {result['county']} {result['state']}",
        f"Type: {', '.join(result['property_types'])}. Window: {result['window']}.",
    ]
    if result.get("subject"):
        lines.append(f"Subject: {result['subject']}")
    lines.append(
        f"{s['unique_buyers']} buyers across {s['purchases']} investor purchases. "
        f"Opened {result['records_opened']} records ({result['paid_opens']} paid, {result['free_opens']} already opened)."
    )
    if s.get("median_purchase_ppsf"):
        lines.append(f"Median investor purchase: ${s['median_purchase_ppsf']:,.0f}/sqft.")
    for key in TIERS[:2]:
        group = [b for b in result["buyers"] if b["tier"] == key][:8]
        if group:
            lines.append(f"\n{key}")
            lines.extend(f"- {buyer_line(b)}" for b in group)
    cold = s["tiers"].get(TIERS[2])
    if cold:
        lines.append(f"\n{cold} single-buy buyers in Tier 3 (in the JSON).")
    if s.get("ibuyer_purchases"):
        lines.append(f"iBuyers, not wholesale buyers: {', '.join(s['ibuyers'])} ({s['ibuyer_purchases']} buys).")
    if any(b.get("sunbiz") for b in result["buyers"]):
        lines.append("Florida LLCs carry a Sunbiz search link in the JSON for the people behind them.")
    for note in (result.get("notes") or []) + ([result["coverage"]] if result.get("coverage") else []):
        lines.append(note)
    if result.get("stopped"):
        lines.append(f"Stopped early: {result['stopped']}")
    return "\n".join(lines)


def run_safely(address: str = "", zip_code: str = "", county: str = "", state: str = "",
               property_type: str = "", months: int = WINDOW_MONTHS, paid_cap: int = PAID_CAP,
               refresh: bool = False) -> dict:
    address, zip_code = address.strip(), zip_code.strip()
    if not address and not (zip_code and county and state):
        return {"ok": False, "exit_code": 1, "error": "Give the subject address, or a ZIP with its county and state."}
    try:
        types = parse_types(property_type or "sfr")
        account = Account()
        subject = None
        if address:
            found = resolve_subject(account, address)
            subject = found["address"]
            zip_code = zip_code or found["zip"]
            county = county or found["county"]
            state = state or found["state"]
        result = build(account, zip_code=zip_code, county=county.strip(), state=state.strip().upper(),
                       types=types, months=months, paid_cap=max(0, int(paid_cap)), refresh=refresh)
        out = {"ok": True, "exit_code": 0, **result}
        if subject:
            out["subject"] = subject
        out["digest"] = digest(out)
        return out
    except (CRMError, DataSiftAuthError, KeyError, TypeError, ValueError) as exc:
        return fail(exc)


def main() -> int:
    parser = argparse.ArgumentParser(description="SiftMap buyer finder")
    parser.add_argument("--address", default="")
    parser.add_argument("--zip", default="")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="sfr")
    parser.add_argument("--months", type=int, default=WINDOW_MONTHS)
    parser.add_argument("--paid-cap", type=int, default=PAID_CAP)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.address, args.zip, args.county, args.state, args.property_type,
                        args.months, args.paid_cap)
    print(json.dumps(result, indent=2, ensure_ascii=False, default=str) if args.json
          else result.get("digest") or result.get("error"))
    return result["exit_code"]


if __name__ == "__main__":
    sys.exit(main())
