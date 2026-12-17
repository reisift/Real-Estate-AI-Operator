"""
buyer_finder.py — Step 4 of the FCRE underwriting pipeline.

API-first SiftMap buyer sweep. Replaces the prior browser-automation hook.

What this module does:
  1. Resolves the subject's zip + state + county FIPS/name from an address
  2. Runs ONE investor-transaction sweep (flip + wholesale + wholetail)
  3. Classifies every buyer with tag_classifier():
       - acquisition side: Flipper | Wholesaler | Wholetailer
       - sell side:        Investor End-Buyer | Wholesale Buyer (kept only
                           if the buyer-name passes _looks_like_entity())
  4. Applies Tyler's portfolio filter on top:
       - total_properties > 3 AND last_sale_date within 6 months
           → ACTIVE_PORTFOLIO   (they're buying right now)
       - total_properties > 3 AND last_sale_date older than 6 months
           → PORTFOLIO_DORMANT  (own a stack but not currently acquiring)
       - otherwise             → no portfolio tag (regular classification wins)
  5. Aggregates by entity, ranks, and tiers for dispositions outreach

Tyler's rule (verbatim from the April 2026 pipeline-refactor conversation):
  "owner owns more than three or five properties, last sale date was
   within the last six months. That would mean that they bought a
   property recently and they own other properties, which signifies
   that there is a portfolio buyer."

We use `> 3` (strictly more than 3) as the portfolio floor and 6 months
(≈183 days) as the recency window.
"""
from __future__ import annotations

import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Any, Optional


# ---------- path bootstrap so Shared/clients/siftmap_api.py imports cleanly ----
_SHARED_CLIENTS = (
    Path(__file__).resolve().parents[3] / "Shared" / "clients"
)
if str(_SHARED_CLIENTS) not in sys.path:
    sys.path.insert(0, str(_SHARED_CLIENTS))


# ==============================================================================
# Tunables — all knobs live here so they're easy to find when calibrating.
# ==============================================================================

PORTFOLIO_MIN_PROPERTIES = 3           # Tyler's rule: strictly more than 3
PORTFOLIO_RECENT_DAYS    = 183         # "within the last 6 months"
SWEEP_WINDOW_MONTHS      = 6           # how far back the txn sweep reaches

# Ranking tiers (Tier 1 = hottest buyers, first to call)
TIER1_DEAL_COUNT         = 3
TIER1_PORTFOLIO_SIZE     = 10
TIER2_DEAL_COUNT         = 2
TIER2_PORTFOLIO_SIZE     = 5

# Entity-name tokens we treat as "this buyer is a business, not a retail owner"
_ENTITY_TOKENS = (
    " LLC", " L.L.C", " INC", " CORP", " CO ",
    " TRUST", " LP ", " LLP", " LTD",
    " HOLDINGS", " CAPITAL", " PROPERTIES", " REALTY",
    " PARTNERS", " GROUP", " INVESTMENTS", " VENTURES",
)


# ==============================================================================
# Pure helpers — classified & tested without the API.
# ==============================================================================

def _looks_like_entity(name: Optional[str]) -> bool:
    """Return True if the buyer name looks like a business entity (LLC/INC/etc)."""
    if not name:
        return False
    upper = f" {name.upper().strip()} "
    return any(tok in upper for tok in _ENTITY_TOKENS)


def _parse_date(s: Optional[str]) -> Optional[datetime]:
    """Tolerant date parser — accepts ISO, 'YYYY-MM-DD', or 'YYYY-MM-DDTHH:MM:SS'."""
    if not s:
        return None
    try:
        # Strip timezone / time if present
        return datetime.fromisoformat(s[:19].replace("T", " "))
    except ValueError:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d")
        except ValueError:
            return None


def classify_strategy(txn_type: str, role: str) -> str:
    """
    Primary strategy tag for a buyer transaction.

    Args:
        txn_type: "flip" | "wholesale" | "wholetail" | "rental" | ""
        role:     "acquirer"  — this buyer acquired the property
                  "end_buyer" — this buyer bought it from the acquirer (retail/next)

    Returns a single string tag — what kind of buyer this transaction makes them.
    """
    t = (txn_type or "").lower()
    r = (role or "").lower()

    if r == "acquirer":
        return {
            "flip":      "Flipper",
            "wholesale": "Wholesaler",
            "wholetail": "Wholetailer",
            "rental":    "Buy-and-Hold",
        }.get(t, "Investor")

    # end_buyer side
    if t == "wholesale":
        return "Wholesale Buyer"
    return "Investor End-Buyer"


def classify_portfolio(
    owner_info: Optional[dict],
    last_sale_date: Optional[str],
    *,
    now: Optional[datetime] = None,
) -> Optional[str]:
    """
    Tyler's portfolio-buyer filter.

    Returns:
        "ACTIVE_PORTFOLIO"   — owns >3 properties AND bought in last 6 months
        "PORTFOLIO_DORMANT"  — owns >3 properties but latest buy is >6 months old
        None                 — not a portfolio buyer by this rule
    """
    if not owner_info:
        return None

    total = (
        owner_info.get("total_properties")
        or owner_info.get("portfolio_size")
        or owner_info.get("properties_owned")
    )
    try:
        total = int(total) if total is not None else 0
    except (TypeError, ValueError):
        total = 0

    if total <= PORTFOLIO_MIN_PROPERTIES:
        return None

    sale_dt = _parse_date(last_sale_date)
    if sale_dt is None:
        # Own a stack, but we can't prove recency → conservative: dormant.
        return "PORTFOLIO_DORMANT"

    reference = now or datetime.utcnow()
    age_days = (reference - sale_dt).days

    if age_days <= PORTFOLIO_RECENT_DAYS:
        return "ACTIVE_PORTFOLIO"
    return "PORTFOLIO_DORMANT"


def tag_classifier(
    detail: dict,
    txn_type: str,
    role: str,
    *,
    now: Optional[datetime] = None,
) -> dict:
    """
    Apply BOTH classifiers to a single buyer record and return a tag bundle.

    This is the function you want to call from the sweep loop — it hands you
    every tag you need to write into the buyers list in one shot.
    """
    owner_info = detail.get("owner_info") or {}
    history    = detail.get("sale_history") or []
    last_date  = history[0].get("sale_date") if history else None

    total_props = (
        owner_info.get("total_properties")
        or owner_info.get("portfolio_size")
        or owner_info.get("properties_owned")
    )

    return {
        "strategy":       classify_strategy(txn_type, role),
        "portfolio_tag":  classify_portfolio(owner_info, last_date, now=now),
        "portfolio_size": total_props,
        "absentee":       detail.get("absenteeOwner") or owner_info.get("absentee_owner"),
    }


# ==============================================================================
# Sweep orchestrator — wraps the SiftMap client.
# ==============================================================================

def _resolve_geo(smc, address: str) -> dict:
    """Resolve zip/state/county_fips/county_name from a free-text address.

    Robust to two SiftMap autocomplete quirks:
      1. Nested `counties` list — the address-typed result returns
         `counties: [{fips, county_name}]`, not flat `county_fips`/`county_name`.
      2. City/postal mismatches — e.g. CRM stores "Tierra Verde" but SiftMap
         indexes by "Saint Petersburg". When the full address misses, retry
         with street-only (everything before the first comma).
    """
    import re

    def _shape(top: dict) -> dict:
        counties = top.get("counties") or []
        county = counties[0] if counties else {}
        zip_code = top.get("zip")
        if not zip_code:
            m = re.search(r"\b(\d{5})\b", top.get("address", ""))
            zip_code = m.group(1) if m else None
        return {
            "dataflik_id": top.get("id") or top.get("dataflik_id"),
            "zip":         zip_code,
            "state":       top.get("state"),
            "county_fips": top.get("county_fips") or county.get("fips"),
            "county_name": top.get("county_name") or county.get("county_name"),
            "address":     top.get("address"),
        }

    suggestions = smc.autocomplete(address)
    if not suggestions and "," in address:
        # Retry with street-only — SiftMap city indexing can disagree with CRM city
        street_only = address.split(",", 1)[0].strip()
        suggestions = smc.autocomplete(street_only)

    if not suggestions:
        raise RuntimeError(f"SiftMap autocomplete returned no results for {address!r}")

    return _shape(suggestions[0])


def _price_to_ppsf(price, gla) -> Optional[float]:
    try:
        p = float(price)
        g = float(gla)
        if g <= 0:
            return None
        return round(p / g, 2)
    except (TypeError, ValueError):
        return None


def run_buyer_sweep(
    subject_address: str,
    *,
    property_types: Optional[list[str]] = None,
    smc=None,
    now: Optional[datetime] = None,
    limit: Optional[int] = None,
) -> dict:
    """
    Run the single-sweep buyer pipeline for the subject's zip.

    Returns:
        {
            "geo":      {zip, state, county_fips, county_name, address},
            "buyers":   [aggregated_entity_rows],   # ranked, tiered
            "raw_txns": [per-transaction buyer rows],
            "summary":  {counts, strategy_breakdown, market_signals},
        }
    """
    from siftmap_api import SiftMapClient
    smc = smc or SiftMapClient()

    geo = _resolve_geo(smc, subject_address)
    now = now or datetime.utcnow()

    # ---- Single sweep: flip + wholesale + wholetail ---------------------------
    filters = {
        "extra_property_use": property_types or ["SFR"],
        "extra_investor_transaction_type": ["flip", "wholesale", "wholetail"],
    }
    details = smc.comp_sweep_zip(
        zip_code=geo["zip"],
        state=geo["state"],
        county_fips=geo["county_fips"],
        county_name=geo["county_name"],
        filters=filters,
        limit=limit,
    )

    # ---- Per-transaction classification ---------------------------------------
    raw: list[dict] = []
    for detail in details:
        if not detail or detail.get("_error"):
            continue
        history = detail.get("sale_history") or []
        if len(history) < 2:
            continue

        gla      = detail.get("living_square_feet") or detail.get("size") or detail.get("squareFeet")
        txn_type = (detail.get("investor_transaction_type") or "").lower()
        address  = detail.get("address")

        sell_row = history[0]    # flip exit (investor sold)
        buy_row  = history[1]    # investor acquisition (the pre-flip buy)

        # --- acquirer side (always an investor buyer) -------------------------
        acquirer_tags = tag_classifier(detail, txn_type, "acquirer", now=now)
        raw.append({
            "entity":        buy_row.get("buyer_name"),
            "strategy":      acquirer_tags["strategy"],
            "portfolio_tag": acquirer_tags["portfolio_tag"],
            "portfolio_size": acquirer_tags["portfolio_size"],
            "absentee":      acquirer_tags["absentee"],
            "address":       address,
            "price":         buy_row.get("sale_price"),
            "date":          buy_row.get("sale_date"),
            "ppsf":          _price_to_ppsf(buy_row.get("sale_price"), gla),
            "financing":     "Cash" if buy_row.get("is_cash_sale") else "Financed",
            "role":          "acquirer",
            "txn_type":      txn_type,
        })

        # --- sell side (end-buyer) — keep only if it looks like an investor ---
        sell_buyer = sell_row.get("buyer_name") or ""
        is_investor_end = (txn_type == "wholesale") or _looks_like_entity(sell_buyer)
        if is_investor_end:
            end_tags = tag_classifier(detail, txn_type, "end_buyer", now=now)
            raw.append({
                "entity":         sell_buyer,
                "strategy":       end_tags["strategy"],
                "portfolio_tag":  end_tags["portfolio_tag"],
                # end-buyer's portfolio size isn't on this detail — leave blank;
                # it'll be filled in if they also show up in another sweep row
                "portfolio_size": None,
                "absentee":       None,
                "address":        address,
                "price":          sell_row.get("sale_price"),
                "date":           sell_row.get("sale_date"),
                "ppsf":           _price_to_ppsf(sell_row.get("sale_price"), gla),
                "financing":      "Cash" if sell_row.get("is_cash_sale") else "Financed",
                "role":           "end_buyer",
                "txn_type":       txn_type,
            })

    buyers = _aggregate_and_rank(raw, now=now)
    summary = _summarize(raw, buyers)

    return {
        "geo":      geo,
        "buyers":   buyers,
        "raw_txns": raw,
        "summary":  summary,
    }


# ==============================================================================
# Aggregation + ranking
# ==============================================================================

def _aggregate_and_rank(raw: list[dict], *, now: datetime) -> list[dict]:
    by_entity: dict[str, list[dict]] = defaultdict(list)
    for b in raw:
        key = (b.get("entity") or "").strip().upper()
        if not key:
            continue
        by_entity[key].append(b)

    ranked: list[dict] = []
    for entity, txns in by_entity.items():
        prices  = [t["price"] for t in txns if t.get("price") is not None]
        ppsfs   = [t["ppsf"]  for t in txns if t.get("ppsf")  is not None]
        strats  = [t["strategy"] for t in txns]
        port_tags = [t.get("portfolio_tag") for t in txns if t.get("portfolio_tag")]
        port_sizes = [t.get("portfolio_size") for t in txns if t.get("portfolio_size")]

        portfolio_size = max(port_sizes) if port_sizes else None
        # Aggregated portfolio tag: if ANY txn flagged them ACTIVE, they're active.
        if "ACTIVE_PORTFOLIO" in port_tags:
            portfolio_tag = "ACTIVE_PORTFOLIO"
        elif "PORTFOLIO_DORMANT" in port_tags:
            portfolio_tag = "PORTFOLIO_DORMANT"
        else:
            portfolio_tag = None

        cash_ratio = round(
            sum(1 for t in txns if t.get("financing") == "Cash") / len(txns), 2
        ) if txns else 0.0

        primary = max(set(strats), key=strats.count)
        most_recent = max((t["date"] for t in txns if t.get("date")), default="") or ""

        row = {
            "entity":          entity,
            "deal_count":      len(txns),
            "strategies":      sorted(set(strats)),
            "primary_strategy": primary,
            "portfolio_tag":   portfolio_tag,
            "portfolio_size":  portfolio_size,
            "cash_ratio":      cash_ratio,
            "price_range":     (min(prices), max(prices)) if prices else None,
            "median_ppsf":     round(median(ppsfs), 2) if ppsfs else None,
            "most_recent_date": most_recent,
            "addresses":       [t["address"] for t in txns if t.get("address")],
            "tier":            None,
        }
        row["tier"] = _assign_tier(row)
        ranked.append(row)

    # Rank: deals desc → portfolio size desc → cash ratio desc → recency desc
    ranked.sort(
        key=lambda e: (
            e["deal_count"],
            e.get("portfolio_size") or 0,
            e["cash_ratio"],
            e["most_recent_date"] or "",
        ),
        reverse=True,
    )
    return ranked


def _assign_tier(row: dict) -> str:
    deals   = row["deal_count"]
    port    = row.get("portfolio_size") or 0
    cash    = row.get("cash_ratio") or 0.0
    tag     = row.get("portfolio_tag")

    # Active portfolio buyers always promote to at least Tier 2, even on 1 deal
    if tag == "ACTIVE_PORTFOLIO" and (deals >= TIER1_DEAL_COUNT or port >= TIER1_PORTFOLIO_SIZE):
        return "TIER_1_HOT"
    if deals >= TIER1_DEAL_COUNT or port >= TIER1_PORTFOLIO_SIZE:
        return "TIER_1_HOT"
    if deals >= TIER2_DEAL_COUNT or port >= TIER2_PORTFOLIO_SIZE or tag == "ACTIVE_PORTFOLIO":
        return "TIER_2_WARM"
    return "TIER_3_COLD"


# ==============================================================================
# Summary
# ==============================================================================

def _summarize(raw: list[dict], ranked: list[dict]) -> dict:
    strategies = defaultdict(int)
    for b in ranked:
        strategies[b["primary_strategy"]] += 1

    tier_counts = defaultdict(int)
    for b in ranked:
        tier_counts[b["tier"]] += 1

    active_portfolio_count = sum(1 for b in ranked if b.get("portfolio_tag") == "ACTIVE_PORTFOLIO")
    dormant_portfolio_count = sum(1 for b in ranked if b.get("portfolio_tag") == "PORTFOLIO_DORMANT")

    cash_txns = sum(1 for t in raw if t.get("financing") == "Cash")
    all_ppsfs = [t["ppsf"] for t in raw if t.get("ppsf") is not None]
    avg_ppsf  = round(sum(all_ppsfs) / len(all_ppsfs), 2) if all_ppsfs else None

    return {
        "unique_entities":         len(ranked),
        "total_transactions":      len(raw),
        "cash_transactions":       cash_txns,
        "strategy_breakdown":      dict(strategies),
        "tier_counts":             dict(tier_counts),
        "active_portfolio_count":  active_portfolio_count,
        "dormant_portfolio_count": dormant_portfolio_count,
        "avg_acquisition_ppsf":    avg_ppsf,
    }


# ==============================================================================


# CLI smoke test
# ==============================================================================

if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python buyer_finder.py <subject address>")
        sys.exit(1)
    out = run_buyer_sweep(sys.argv[1], limit=20)
    import json
    print(json.dumps(out["summary"], indent=2))
    print("\nTop 5 buyers:")
    for b in out["buyers"][:5]:
        msg = "  [{tier}] {entity} - {strat} ({n} deals, port={p}, tag={t})".format(
            tier=b["tier"], entity=b["entity"], strat=b["primary_strategy"],
            n=b["deal_count"], p=b.get("portfolio_size"), t=b.get("portfolio_tag"))
        print(msg)
