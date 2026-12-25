"""Full market analysis for one county: every playbook piece in order, one unique-buyers pull.

    python Skills/marketing/market-analysis/scripts/market_analysis.py --county Wake --state NC --property-type sfr
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
for _parent in SKILL.parents:
    if (_parent / "clients" / "datasift_account.py").is_file():
        sys.path.insert(0, str(_parent / "clients"))
        break

_ENV = Path(sys.path[0]).resolve().parent / ".env"
for _parent in SKILL.parents:
    if (_parent / ".env").is_file():
        _ENV = _parent / ".env"
        break
if _ENV.is_file():
    try:
        from dotenv import load_dotenv
        load_dotenv(_ENV, override=False)
    except ImportError:
        pass

import skill_gate  # noqa: E402
from market_packet import DETAIL_CAP, need_type  # noqa: E402

# Every step is a separately assigned skill. market_weather is required; the rest add coverage.
REQUIRED = ("market_weather",)
PIECES = {
    "market_weather": ("market-weather", "market_weather.py"),
    "property_counts": ("property-counts", "property_counts.py"),
    "value_band": ("value-band", "value_band.py"),
    "unique_buyers": ("unique-buyers", "unique_buyers.py"),
    "demand_score": ("demand-score", "demand_score.py"),
    "farm_rank": ("farm-rank", "farm_rank.py"),
    "buy_box": ("buy-box", "buy_box.py"),
    "closed_deal_overlay": ("closed-deal-overlay", "closed_deal_overlay.py"),
    "leads_overlay": ("leads-overlay", "leads_overlay.py"),
}
DIGEST_ORDER = ("market_weather", "farm_rank", "value_band", "demand_score", "unique_buyers",
                "property_counts", "buy_box", "closed_deal_overlay", "leads_overlay")


def _piece(name: str):
    folder, script = PIECES[name]
    path = SKILL.parent / folder / "scripts" / script
    spec = importlib.util.spec_from_file_location(f"ma_{script[:-3]}", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _run(name: str, **kwargs) -> dict:
    # Checked before the child is even imported: a disabled step never runs.
    reason = skill_gate.blocked(PIECES[name][0], SKILL.parent)
    if reason:
        return {"ok": False, "blocked": True, "required": name in REQUIRED,
                "error": f"Not run: {reason}."}
    try:
        return _piece(name).run_safely(**kwargs)
    except Exception as exc:  # noqa: BLE001 — one broken piece must not sink the rest of the analysis
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}


def run_safely(county: str = "", state: str = "", property_type: str = "", *, spend_usage: bool = True,
               detail_cap: int = DETAIL_CAP, closed_deals: str = "", leads: bool = False,
               lead_addresses: str = "") -> dict:
    county, state = (county or "").strip(), (state or "").strip()
    if not county or not state:
        return {"ok": False, "exit_code": 1, "error": "Give both a county and a two-letter state."}
    types = need_type(property_type)
    if isinstance(types, dict):
        return types
    kind = ",".join(types)
    base = {"county": county, "state": state, "property_type": kind}
    results: dict[str, dict] = {}

    results["market_weather"] = _run("market_weather", **base)
    if results["market_weather"].get("ok") is False:
        return {"ok": False, "exit_code": results["market_weather"].get("exit_code") or 1, "step": "market_weather",
                "blocked": bool(results["market_weather"].get("blocked")),
                "error": results["market_weather"].get("error") or "Market weather did not run."}
    results["property_counts"] = _run("property_counts", **base)
    results["value_band"] = _run("value_band", **base)
    results["unique_buyers"] = _run("unique_buyers", **base, spend_usage=spend_usage, detail_cap=detail_cap)
    # A failed or stopped unique-buyers pull must not be retried, and paid for, inside demand or farm.
    paid = spend_usage and results["unique_buyers"].get("ok") is not False
    results["demand_score"] = _run("demand_score", **base, spend_usage=paid, detail_cap=detail_cap)
    results["farm_rank"] = _run("farm_rank", **base, spend_usage=paid, detail_cap=detail_cap)
    results["buy_box"] = _run("buy_box", **base)
    if closed_deals.strip():
        results["closed_deal_overlay"] = _run("closed_deal_overlay", **base, addresses=closed_deals, spend_usage=False)
    if leads or lead_addresses.strip():
        source = "addresses" if lead_addresses.strip() else "account"
        results["leads_overlay"] = _run("leads_overlay", **base, addresses=lead_addresses, source=source)
    return _combine(results, types, closed_deals=bool(closed_deals.strip()))


def _combine(results: dict[str, dict], types: list[str], *, closed_deals: bool) -> dict:
    weather = results["market_weather"]
    farm = results.get("farm_rank") or {}
    demand = results.get("demand_score") or {}
    band = results.get("value_band") or {}
    counts = results.get("property_counts") or {}
    box = results.get("buy_box") or {}
    steps = [{"step": name, "ok": r.get("ok") is not False, **({"error": r.get("error")} if r.get("ok") is False else {}),
              **({"blocked": True} if r.get("blocked") else {})}
             for name, r in results.items()]
    coverage = {
        "ran": [s["step"] for s in steps if s["ok"]],
        "blocked": [s["step"] for s in steps if s.get("blocked")],
        "failed": [s["step"] for s in steps if not s["ok"] and not s.get("blocked")],
    }
    missing = [f"{s['step'].replace('_', ' ')}: {s['error']}" for s in steps if not s["ok"]]
    if demand.get("unique_buyers_missing") or farm.get("unique_buyers_missing"):
        missing.append("Unique-buyer demand was not pulled, so Demand Score and the farm lean on raw investor counts.")
    if not closed_deals:
        missing.append("Closed-deal overlay: no closed-deal addresses shared.")
    out = {
        "ok": True,
        "exit_code": 0,
        "county": weather.get("county"),
        "property_types": types,
        "window": weather.get("window"),
        "county_card": weather.get("county_card"),
        "farm": farm.get("farm") or [],
        "refused": farm.get("refused") or [],
        "value_band": band.get("value_band") or farm.get("value_band"),
        "county_demand_score": demand.get("county_demand_score"),
        "county_unique_buyers": demand.get("county_unique_buyers"),
        "county_inventory": counts.get("county_inventory") or demand.get("county_inventory"),
        "usage_opens": (results.get("unique_buyers") or {}).get("usage_opens"),
        "buy_box": {k: box.get(k) for k in ("window", "investor_sales", "unique_buyers", "avatar", "base", "buckets",
                                            "ai_score_breakdown", "combinations", "stack", "siftmap_search")
                    if box.get(k) is not None},
        "steps": steps,
        "coverage": {**coverage, "partial": bool(coverage["blocked"] or coverage["failed"])},
        "missing": missing,
    }
    for name in ("closed_deal_overlay", "leads_overlay"):
        if results.get(name, {}).get("ok"):
            out[name] = {k: v for k, v in results[name].items() if k not in ("digest", "ok", "exit_code")}
    out["_attach_text"] = digest(results, missing)
    out["note"] = (
        "The full analysis posts under your reply. Reply in exactly three sentences. First: the farm ZIPs in rank "
        "order, in one sentence. Second: the value band. Third: the biggest missing or failed piece from missing, "
        "or that nothing is missing. Refused ZIPs, demand detail and the buy box are in the block; leave them out "
        "unless asked. Copy numbers exactly."
    )
    return out


def digest(results: dict[str, dict], missing: list[str]) -> str:
    weather = results["market_weather"]
    county = weather.get("county") or {}
    parts = [f"# Market analysis: {county.get('name')}, {county.get('state')}"]
    for name in DIGEST_ORDER:
        r = results.get(name)
        if r and r.get("ok") is not False and r.get("digest"):
            parts.append(r["digest"])
    if missing:
        parts.append("## Missing\n" + "\n".join(f"- {line}" for line in missing))
    return "\n\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description="Full market analysis")
    parser.add_argument("--county", default="")
    parser.add_argument("--state", default="")
    parser.add_argument("--property-type", default="")
    parser.add_argument("--no-usage", action="store_true")
    parser.add_argument("--closed-deals", default="", help="One closed-deal address per line")
    parser.add_argument("--leads", action="store_true", help="Rank the account's leads against the farm")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    result = run_safely(args.county, args.state, args.property_type, spend_usage=not args.no_usage,
                        closed_deals=args.closed_deals, leads=args.leads)
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False, default=str))
    else:
        print(result.get("_attach_text") or result.get("question") or result.get("error"))
    return result.get("exit_code") or 0


if __name__ == "__main__":
    sys.exit(main())
