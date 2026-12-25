"""Ranked cash-buyer list around a subject property or ZIP.

Dispositions intelligence: who is buying, how, how often, and at what $/sqft.
Unlike the market packet, buyer names are the point here. Open API only.
"""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import median

import skill_gate
from datasift_account import Account, CRMError
from market_packet import MAP_TYPE, _normalized, _slug, thread_buyers
from tag_classifier import classify_sale_history, is_corporation, is_institutional

REPO = Path(__file__).resolve().parents[1]
CACHE = REPO / ".cache" / "buyer-lists"
TTL_SEC = 6 * 60 * 60
PAID_CAP = 250
TOTAL_CAP = 400
SEARCH_ROWS = 500
SEARCH_PAGE = 100
WINDOW_MONTHS = 6
PORTFOLIO_MIN = 3
PORTFOLIO_RECENT_DAYS = 183
TIER1_DEALS, TIER1_PORTFOLIO = 3, 10
TIER2_DEALS, TIER2_PORTFOLIO = 2, 5
SHOW = 30
IBUYERS = ("OPENDOOR", "OFFERPAD", "ZILLOW", "REDFINNOW", "SUNDAE", "HOMEVESTORS",
           "WE BUY UGLY HOUSES", "KNOCK", "ORCHARD", "FLYHOMES", "RIBBON", "HOMEWARD", "EXPRESS HOMEBUYERS")
STRATEGY = {"FLIP": "Flipper", "WHOLESALE": "Wholesaler", "WHOLETAIL": "Wholetailer", "RENTAL": "Buy-and-Hold"}
INVESTOR_TYPES = ["flip", "pending", "wholesale", "wholetail", "rental"]
SUNBIZ = "https://search.sunbiz.org/Inquiry/CorporationSearch/SearchResults?inquiryType=EntityName&searchNameOrder="


def _date(value) -> datetime | None:
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except (TypeError, ValueError):
        return None


def _money(value) -> float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None


def is_ibuyer(name: str) -> bool:
    upper = (name or "").upper()
    return any(token in upper for token in IBUYERS)


def portfolio_tag(total, last_buy: datetime | None, now: datetime) -> str | None:
    try:
        count = int(total or 0)
    except (TypeError, ValueError):
        count = 0
    if count <= PORTFOLIO_MIN:
        return None
    if last_buy and (now - last_buy).days <= PORTFOLIO_RECENT_DAYS:
        return "ACTIVE_PORTFOLIO"
    return "PORTFOLIO_DORMANT"


def legs_from_detail(detail: dict, cutoff: datetime, now: datetime, address: str | None = None) -> tuple[list[dict], list[dict]]:
    """Investor purchases on one property inside the window, plus iBuyer purchases kept apart.

    A flip acquisition counts when the buy or its resale lands in the window. The current owner
    (newest leg) carries the property's owner_info portfolio size; earlier buyers do not.
    """
    history = detail.get("sale_history") if isinstance(detail.get("sale_history"), list) else detail.get("sales")
    tagged = classify_sale_history([leg for leg in history or [] if isinstance(leg, dict)], detail.get("mls_history"))
    gla = _money(detail.get("living_square_feet") or detail.get("size") or detail.get("squareFeet"))
    owner = detail.get("owner_info") if isinstance(detail.get("owner_info"), dict) else {}
    if not address and isinstance(detail.get("address"), str):
        address = detail["address"]
    buys, ibuys = [], []
    for index, leg in enumerate(tagged):
        buyer = (leg.get("buyer_name") or "").strip()
        sold = _date(leg.get("sale_date"))
        if not buyer or not sold:
            continue
        nxt = tagged[index + 1] if index + 1 < len(tagged) else None
        resold = _date(nxt.get("sale_date")) if nxt and leg.get("hold_days_to_next") is not None else None
        if sold < cutoff and not (resold and resold >= cutoff):
            continue
        tags = set(leg.get("tags") or [])
        price = _money(leg.get("sale_price"))
        row = {
            "entity": buyer,
            "address": address,
            "price": price,
            "date": str(leg.get("sale_date"))[:10],
            "ppsf": round(price / gla, 2) if price and gla else None,
            "cash": leg.get("is_cash_sale") is True,
            "financing_known": leg.get("is_cash_sale") in (True, False),
            "tags": sorted(tags),
        }
        if is_ibuyer(buyer):
            ibuys.append(row)
            continue
        if "INSTITUTIONAL_BUYER" in tags or "INTERFAMILY" in tags:
            continue
        strategy = next((STRATEGY[t] for t in ("FLIP", "WHOLESALE", "WHOLETAIL", "RENTAL") if t in tags), None)
        prev = tagged[index - 1] if index else None
        if not strategy and prev and "WHOLESALE" in (prev.get("tags") or []):
            strategy = "Wholesale Buyer"
        if not strategy and "CORPORATION_BUYER" in tags:
            strategy = "Investor (holding)"
        if not strategy:
            continue
        if index == len(tagged) - 1:
            row["portfolio_size"] = owner.get("total_properties") or owner.get("portfolio_size")
            row["absentee"] = detail.get("absenteeOwner")
        row["strategy"] = strategy
        buys.append(row)
    return buys, ibuys


TIERS = ("Tier 1 hot", "Tier 2 warm", "Tier 3 cold")


def tier(deals: int, portfolio: int, tag: str | None) -> str:
    if deals >= TIER1_DEALS or portfolio >= TIER1_PORTFOLIO:
        return TIERS[0]
    if deals >= TIER2_DEALS or portfolio >= TIER2_PORTFOLIO or tag == "ACTIVE_PORTFOLIO":
        return TIERS[1]
    return TIERS[2]


def rank(raw: list[dict], *, now: datetime, state: str = "") -> list[dict]:
    """Group LLC-threaded names into one buyer, then rank: deals, portfolio, cash share, recency."""
    if not raw:
        return []
    groups = thread_buyers([row["entity"] for row in raw])
    by_group: dict[int, list[dict]] = {}
    for row, group in zip(raw, groups, strict=True):
        by_group.setdefault(group, []).append(row)
    ranked = []
    for rows in by_group.values():
        names = Counter(r["entity"].upper() for r in rows)
        entity = max(names, key=lambda n: (names[n], is_corporation(n), len(n)))
        prices = [r["price"] for r in rows if r.get("price")]
        ppsfs = [r["ppsf"] for r in rows if r.get("ppsf")]
        sizes = []
        for r in rows:
            try:
                sizes.append(int(r.get("portfolio_size") or 0))
            except (TypeError, ValueError):
                pass
        portfolio = max(sizes) if sizes else 0
        last = max((d for d in (_date(r["date"]) for r in rows) if d), default=None)
        strategies = Counter(r["strategy"] for r in rows)
        known = [r for r in rows if r.get("financing_known")]
        tag = portfolio_tag(portfolio, last, now)
        out = {
            "entity": entity,
            "deal_count": len(rows),
            "primary_strategy": strategies.most_common(1)[0][0],
            "strategies": sorted(strategies),
            "portfolio_size": portfolio or None,
            "portfolio_tag": tag,
            "cash_ratio": round(sum(1 for r in known if r["cash"]) / len(known), 2) if known else None,
            "price_low": min(prices) if prices else None,
            "price_high": max(prices) if prices else None,
            "median_ppsf": round(median(ppsfs), 2) if ppsfs else None,
            "most_recent": last.date().isoformat() if last else None,
            "addresses": sorted({r["address"] for r in rows if r.get("address")})[:5],
            "tier": tier(len(rows), portfolio, tag),
        }
        if state.upper() == "FL" and is_corporation(entity) and not is_institutional(entity):
            out["sunbiz"] = SUNBIZ + re.sub(r"\s+", "%20", entity)
        ranked.append(out)
    ranked.sort(key=lambda e: (
        e["deal_count"], e.get("portfolio_size") or 0, e.get("cash_ratio") or 0, e.get("most_recent") or "",
    ), reverse=True)
    return ranked


COMP_STRATEGY = {
    "Flip Acquisition": "Flipper",
    "Wholesale Original Buy": "Wholesaler",
    "Wholetail Acquisition": "Wholetailer",
    "Rental Cash": "Buy-and-Hold",
    "Rental Financed": "Buy-and-Hold",
    "Investor Buy": "Investor (holding)",
    "Investor (personal name / portfolio)": "Investor (holding)",
}


def comp_buyers(comps: dict) -> list[dict]:
    """Investors who bought the comps: wholesale-bucket buys and as-is investor buys.

    A formula-fallback wholesale bucket is ARV rows priced down, so its buyers are retail and skipped.
    """
    wholesale = comps.get("wholesale") or {}
    buckets = [comps.get("as_is") or {}]
    if wholesale.get("source", "real_comps") == "real_comps":
        buckets.append(wholesale)
    rows, seen = [], set()
    for bucket in buckets:
        for c in bucket.get("candidates") or []:
            name = (c.get("buyer_name") or "").strip()
            strategy = COMP_STRATEGY.get(c.get("sub_type"))
            if not name or not strategy or is_ibuyer(name) or is_institutional(name):
                continue
            sold = str(c.get("sale_date") or "")[:10]
            key = (name.upper(), c.get("address"), sold)
            if key in seen:
                continue
            seen.add(key)
            rows.append({
                "entity": name,
                "address": c.get("address"),
                "price": _money(c.get("sale_price")),
                "date": sold,
                "ppsf": c.get("ppsf"),
                "cash": c.get("sub_type") == "Rental Cash",
                "financing_known": c.get("sub_type") in ("Rental Cash", "Rental Financed"),
                "strategy": strategy,
            })
    return rows


def merge_comp_buyers(ranked: list[dict], comp_raw: list[dict], *, now: datetime, state: str = "") -> list[dict]:
    """Flag area buyers who also bought a comp, add comp buyers the area list missed, and put them first."""
    merged = [dict(b) for b in ranked]
    if not comp_raw:
        return merged
    extra = rank(comp_raw, now=now, state=state)
    groups = thread_buyers([b["entity"] for b in merged] + [c["entity"] for c in extra])
    by_group: dict[int, dict] = {}
    for buyer, group in zip(merged, groups[:len(merged)], strict=True):
        by_group.setdefault(group, buyer)
    for buyer, group in zip(extra, groups[len(merged):], strict=True):
        hit = by_group.get(group)
        if hit is None:
            buyer["bought_comp"] = buyer["addresses"]
            merged.append(buyer)
            by_group[group] = buyer
        else:
            hit["bought_comp"] = sorted(set(hit.get("bought_comp") or []) | set(buyer["addresses"]))[:5]
    merged.sort(key=lambda b: not b.get("bought_comp"))
    return merged


def summarize(raw: list[dict], ranked: list[dict], ibuys: list[dict]) -> dict:
    ppsfs = [r["ppsf"] for r in raw if r.get("ppsf")]
    holds = [r for r in raw if r["strategy"] == "Flipper"]
    return {
        "unique_buyers": len(ranked),
        "purchases": len(raw),
        "tiers": {name: sum(1 for b in ranked if b["tier"] == name) for name in TIERS},
        "strategies": dict(Counter(b["primary_strategy"] for b in ranked)),
        "active_portfolios": sum(1 for b in ranked if b.get("portfolio_tag") == "ACTIVE_PORTFOLIO"),
        "median_purchase_ppsf": round(median(ppsfs), 2) if ppsfs else None,
        "flip_purchases": len(holds),
        "ibuyer_purchases": len(ibuys),
        "ibuyers": sorted({r["entity"].upper() for r in ibuys})[:5],
        "most_active": ranked[0]["entity"] if ranked else None,
    }


def resolve_subject(account: Account, address: str) -> dict:
    """ZIP, county and state for the subject, from SiftMap autocomplete."""
    found = account.map_find(address)
    row = (found.get("properties") or [None])[0] if isinstance(found, dict) else None
    if not isinstance(row, dict):
        raise CRMError(f"SiftMap found no property for {address}. Give the ZIP, county and state instead.")
    text = str(row.get("address") or address)
    zips = re.findall(r"\b(\d{5})(?:-\d{4})?\b", text)
    states = re.findall(r"\b([A-Z]{2})\s+\d{5}\b", text)
    county = str(row.get("county") or "").replace(" County", "").strip()
    if not zips or not states or not county:
        raise CRMError(f"Could not read the ZIP, county and state from {text}. Give them directly.")
    return {"address": text, "zip": zips[-1], "state": states[-1], "county": county, "property_id": row.get("id")}


def search(account: Account, county: str, state: str, zip_code: str, types: list[str], cutoff: str) -> tuple[int | None, list[dict]]:
    query = _normalized(account, {
        "county": county, "state": state, "zip": zip_code,
        "property_types": [MAP_TYPE[t] for t in types],
        "filters": {
            "extra_last_sale_date_min": cutoff,
            "extra_last_sale_value_min": 1000,
            "extra_last_sale_investor_transaction_type": INVESTOR_TYPES,
            "extra_is_last_sale_interfamily": False,
        },
    })
    rows: list[dict] = []
    total = None
    while len(rows) < SEARCH_ROWS:
        page = account.map_page(query, SEARCH_PAGE, len(rows))
        total = page.get("total") if total is None else total
        batch = [r for r in page.get("rows") or [] if isinstance(r, dict)]
        rows.extend(batch)
        if len(batch) < SEARCH_PAGE or (isinstance(total, int) and len(rows) >= total):
            break
    account.mark_fetched(rows)
    rows.sort(key=lambda r: r.get("fetched_this_period") is not True)
    return total, rows


def _cache_path(zip_code: str, types: list[str], months: int) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE / f"{_slug(zip_code)}_{'-'.join(types)}_{months}m.json"


def cached(zip_code: str, types: list[str], months: int) -> dict | None:
    path = _cache_path(zip_code, types, months)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if time.time() - float(data.get("saved_at") or 0) > TTL_SEC:
        return None
    return data


def build(account: Account, *, zip_code: str, county: str, state: str, types: list[str],
          months: int = WINDOW_MONTHS, paid_cap: int = PAID_CAP, refresh: bool = False) -> dict:
    """Sweep recent investor sales in one ZIP and rank the buyers. Free opens first, then paid up to paid_cap.

    Underwrite uses this too, so the buyer finder's own limit holds in both."""
    with skill_gate.step("siftmap-buyer-finder"):
        return _sweep(account, zip_code=zip_code, county=county, state=state, types=types, months=months,
                      paid_cap=skill_gate.paid_room(paid_cap), refresh=refresh)


def _sweep(account: Account, *, zip_code: str, county: str, state: str, types: list[str],
           months: int, paid_cap: int, refresh: bool) -> dict:
    months = max(1, min(int(months or WINDOW_MONTHS), 12))
    if not refresh and (hit := cached(zip_code, types, months)) and hit.get("paid_cap", 0) >= paid_cap:
        return {**hit, "from_cache": True}
    now = datetime.now(timezone.utc)
    cutoff = now - timedelta(days=round(months * 30.5))
    total, rows = search(account, county, state, zip_code, types, cutoff.date().isoformat())
    notes: list[str] = []
    paid = free = 0
    raw: list[dict] = []
    ibuys: list[dict] = []
    stopped = None
    for row in rows:
        if paid + free >= TOTAL_CAP:
            notes.append(f"Stopped at {TOTAL_CAP} records opened.")
            break
        pid = row.get("id") or row.get("dataflik_id")
        if not pid:
            continue
        is_free = row.get("fetched_this_period") is True
        if not is_free and paid >= paid_cap:
            if paid_cap == 0:
                notes.append("Only records already opened this month were read. Paid opens were not approved.")
            else:
                notes.append(f"Hit the {paid_cap} paid-open cap.")
            break
        try:
            got = account.map_detail(pid, commit=True)
        except CRMError as exc:
            stopped = str(exc)
            break
        if is_free:
            free += 1
        else:
            paid += 1
        detail = got.get("detail") if isinstance(got, dict) else None
        if isinstance(detail, dict):
            buys, ib = legs_from_detail(detail, cutoff, now, row.get("address"))
            raw.extend(buys)
            ibuys.extend(ib)
    ranked = rank(raw, now=now, state=state)
    result = {
        "zip": zip_code, "county": county, "state": state, "property_types": types,
        "window": f"last {months} months of SiftMap sale history",
        "investor_sales_found": total if isinstance(total, int) else len(rows),
        "records_opened": paid + free, "paid_opens": paid, "free_opens": free, "paid_cap": paid_cap,
        "summary": summarize(raw, ranked, ibuys),
        "buyers": ranked[:SHOW],
        "notes": notes,
    }
    if stopped:
        result["stopped"] = stopped
    if paid + free < len(rows) and not stopped:
        result["coverage"] = f"opened {paid + free} of {len(rows)} recent investor sales"
    if not stopped:
        CACHE.mkdir(parents=True, exist_ok=True)
        _cache_path(zip_code, types, months).write_text(
            json.dumps({**result, "saved_at": time.time()}, ensure_ascii=False, default=str), encoding="utf-8",
        )
    return result
