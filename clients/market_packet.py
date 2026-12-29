"""Shared county packet for Atlas market skills.

One packet per county, state, property type, and window. Later skills reuse
pulls already in the packet. Open API only, through datasift_account.
Buyer names never leave this module.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

import skill_gate
from datasift_account import Account, CRMError, DataSiftAuthError
from tag_classifier import classify_sale_history, same_entity

REPO = Path(__file__).resolve().parents[1]
CACHE = REPO / ".cache" / "market-packets"
TTL_SEC = 6 * 60 * 60
LOOKBACK_DAYS = 365
INVESTOR_TYPES = ["flip", "pending", "wholesale", "wholetail", "rental"]
NEIGHBORHOOD_MIN = 6
DETAIL_CAP = 400
PER_ZIP_CAP = 50
TOP_SWEEP_ZIPS = 12
SEARCH_PAGE = 100
FARM = 5
ZIP_COUNT_CAP = 200
HOOD_COUNT_CAP = 400
SCORE_MIN = 40
SCORE_MAX = 100
TYPE_ALIASES = {
    "sfr": "sfr", "single family": "sfr", "single-family": "sfr", "single_family": "sfr",
    "house": "sfr", "houses": "sfr",
    "mobile": "mobile", "mobile home": "mobile", "manufactured": "mobile",
    "townhouse": "townhouse", "townhome": "townhouse",
    "condo": "condo", "condos": "condo", "condominium": "condo",
    "land": "land", "vacant land": "land",
    "multi": "multi", "multi family": "multi", "multifamily": "multi",
}
MAP_TYPE = {
    "sfr": "single family", "mobile": "mobile", "townhouse": "townhouse",
    "condo": "condo", "land": "land", "multi": "multi family",
}
SOLD_TYPE = {
    "sfr": "sfr", "mobile": "mobile", "townhouse": "townhouse",
    "condo": "condo", "land": "land", "multi": "multi family",
}


def parse_types(raw: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"[,+/]| and ", raw or "", flags=re.I) if p.strip()]
    out: list[str] = []
    for part in parts:
        key = TYPE_ALIASES.get(part.casefold())
        if not key:
            raise CRMError(f"Unknown property type {part}. Use sfr, mobile, townhouse, condo, land, or multi.")
        if key not in out:
            out.append(key)
    return out


def need_type(property_type: str) -> list[str] | dict:
    if not str(property_type or "").strip():
        return {
            "ok": False, "exit_code": 1, "needs_type": True,
            "error": "Ask once: single family only? Land and condos stay out unless they name them.",
        }
    return parse_types(property_type)


def _num(value):
    if value in (None, ""):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number):
        return None
    return int(number) if number.is_integer() else number


def _round_out(low: float, high: float) -> tuple[int, int]:
    return int(math.floor(low / 1000.0) * 1000), int(math.ceil(high / 1000.0) * 1000)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", (text or "").casefold()).strip("-") or "x"


def packet_key(county: str, state: str, types: list[str]) -> str:
    return f"{_slug(county)}_{state.strip().upper()}_{'-'.join(types)}"


def _cache_path(key: str) -> Path:
    CACHE.mkdir(parents=True, exist_ok=True)
    return CACHE / f"{key}.json"


def load_packet(county: str, state: str, types: list[str]) -> dict:
    path = _cache_path(packet_key(county, state, types))
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    if time.time() - float(data.get("saved_at") or 0) > TTL_SEC:
        return {}
    return data if isinstance(data, dict) else {}


def save_packet(county: str, state: str, types: list[str], packet: dict) -> dict:
    packet = dict(packet)
    packet["saved_at"] = time.time()
    packet["county"] = packet.get("county") or county
    packet["state"] = packet.get("state") or state.strip().upper()
    packet["property_types"] = types
    path = _cache_path(packet_key(county, state, types))
    path.write_text(json.dumps(packet, ensure_ascii=False, indent=2), encoding="utf-8")
    return packet


def fail(exc: Exception) -> dict:
    if isinstance(exc, DataSiftAuthError):
        return {"ok": False, "exit_code": 2, "error": str(exc)}
    return {"ok": False, "exit_code": 1, "error": f"{type(exc).__name__}: {exc}"}


def resolve(account: Account, county: str, state: str) -> tuple[str, str, str]:
    found = account._finder_county(county, state)
    return found["name"], state.strip().upper(), str(found["code"])


def _zip_row(place: dict) -> dict:
    zip_code = str(place.get("zip") or place.get("name") or "").strip()
    return {
        "zip": zip_code,
        "investor_transactions": _num(place.get("investor_transactions")),
        "transactions": _num(place.get("transactions")),
        "homes_on_market": _num(place.get("homes_on_market")),
        "homes_sold_last_month": _num(place.get("homes_sold_last_month")),
        "median_days_on_market": _num(place.get("median_days_on_market")),
        "median_value": _num(place.get("median_value")),
        "median_sale_price": _num(place.get("median_sale_price")),
        "market_finder_properties": _num(place.get("total_properties")),
    }


def weather(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "",
            neighborhood: str = "") -> dict:
    packet = load_packet(county, state, types)
    cached = packet.get("weather") or {}
    if cached.get("market_finder_type_filter"):
        result = dict(cached)
        if zip_code:
            hit = next((row for row in result.get("zips") or [] if row["zip"] == zip_code), None)
            result["asked_zip"] = hit or {"zip": zip_code, "missing": True}
        if neighborhood:
            want = neighborhood.casefold()
            hit = next((row for row in result.get("neighborhoods") or [] if str(row.get("name") or "").casefold() == want), None)
            if hit is None:
                matches = [row for row in result.get("neighborhoods") or [] if want in str(row.get("name") or "").casefold()]
                hit = matches[0] if len(matches) == 1 else {
                    "name": neighborhood, "matches": [m["name"] for m in matches[:8]], "missing": True,
                }
            result["asked_neighborhood"] = hit
        if zip_code or neighborhood:
            return result
        return packet["weather"]
    name, state_code, fips = resolve(account, county, state)
    type_arg = ",".join(types)
    card = account.market_finder(name, state_code, top=8, property_types=type_arg)
    zip_table = account.zip_activity(name, state_code, sold=False, property_types=type_arg)
    zip_rows = [_zip_row(row) for row in zip_table["rows"]]
    hood_rows = []
    notes = [
        "Market Finder is the last six completed months, filtered to the named property type.",
    ]
    try:
        hoods = account.neighborhood_activity(name, state_code, property_types=type_arg)
        for row in hoods["rows"]:
            inv = _num(row.get("investor_transactions")) or 0
            hood_rows.append({
                "name": row.get("neighborhood") or row.get("name"),
                "investor_transactions": inv,
                "homes_on_market": _num(row.get("homes_on_market")),
                "homes_sold_last_month": _num(row.get("homes_sold_last_month")),
                "median_days_on_market": _num(row.get("median_days_on_market")),
                "median_value": _num(row.get("median_value")),
                "transactions": _num(row.get("transactions")),
            })
        hood_rows.sort(key=lambda r: -(r.get("investor_transactions") or 0))
    except CRMError as exc:
        notes.append(f"Neighborhood list did not load: {exc}")
    result = {
        "county": {"name": name, "state": state_code, "fips": fips},
        "property_types": types,
        "window": "Market Finder: last six completed months",
        "county_card": card.get("summary") or {},
        "zip_count": len(zip_rows),
        "zips": zip_rows,
        "neighborhood_count": len(hood_rows),
        "neighborhoods": hood_rows,
        "notes": notes,
        "market_finder_type_filter": True,
    }
    if zip_code:
        hit = next((row for row in zip_rows if row["zip"] == zip_code), None)
        result["asked_zip"] = hit or {"zip": zip_code, "missing": True}
    if neighborhood:
        want = neighborhood.casefold()
        hit = next((row for row in hood_rows if str(row.get("name") or "").casefold() == want), None)
        if hit is None:
            matches = [row for row in hood_rows if want in str(row.get("name") or "").casefold()]
            hit = matches[0] if len(matches) == 1 else {"name": neighborhood, "matches": [m["name"] for m in matches[:8]], "missing": True}
        result["asked_neighborhood"] = hit
    packet.update(weather=result, county=name, state=state_code, fips=fips)
    save_packet(name, state_code, types, packet)
    return result


def _map_count(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "",
               neighborhood: str = "", extra: dict | None = None) -> int | None:
    query: dict = {
        "county": county, "state": state,
        "property_types": [MAP_TYPE[t] for t in types],
    }
    if zip_code:
        query["zip"] = zip_code
    if neighborhood:
        query["neighborhood"] = neighborhood
    if extra:
        query["filters"] = extra
    found = account.map_search(query, limit=1)
    if found.get("neighborhoods") and found.get("total") is None:
        return None
    total = found.get("total")
    return int(total) if isinstance(total, int) else None


_NO_SCORE_ADDON = re.compile(r"neither a standard DataFlik subscription|Off[ -]?Market Investor (?:AI )?Score", re.I)


def sees_off_market_score(account: Account, county: str, state: str, types: list[str]) -> bool:
    """True when this county has the Off-Market Investor Score add-on.

    Without the add-on the score filter is refused, and that is just "not unlocked": plain counts,
    value band and the farm still run. Any other error is real and raises.
    """
    plain = _map_count(account, county, state, types) or 0
    try:
        any_score = _map_count(account, county, state, types, extra={"investor_off_market_score_min": 1}) or 0
        perfect = _map_count(account, county, state, types, extra={"investor_off_market_score_min": 100}) or 0
    except CRMError as exc:
        if _NO_SCORE_ADDON.search(str(exc)):
            return False
        raise
    if plain <= 0:
        return False
    if any_score <= 0:
        return False
    return not (any_score == plain and perfect == any_score)


def _sold_filters(types: list[str], zip_code: str = "", neighborhood: str = "") -> dict:
    filters: dict = {"property_types": ",".join(SOLD_TYPE[t] for t in types)}
    if zip_code:
        filters["zips"] = zip_code
    if neighborhood:
        filters["neighborhoods"] = neighborhood
    return filters


def sold_accuracy(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "",
                  neighborhood: str = "") -> dict:
    sold = account.sold_properties(
        state, county=county, zips=zip_code, neighborhoods=neighborhood,
        property_types=",".join(SOLD_TYPE[t] for t in types), top=1,
    )
    bands = sold.get("investor_score") or []
    scored = 0
    hit = 0
    labels = []
    for band in bands:
        label = str(band.get("label") or "")
        count = int(_num(band.get("count")) or 0)
        labels.append({"label": label, "count": count, "percentage": band.get("percentage")})
        nums = [int(n) for n in re.findall(r"\d+", label)]
        if not nums:
            continue
        low, high = (nums[0], nums[-1]) if len(nums) > 1 else (nums[0], nums[0])
        scored += count
        if low >= SCORE_MIN and high <= SCORE_MAX:
            hit += count
        elif low >= SCORE_MIN:
            hit += count
    investor_sales = _num((sold.get("totals") or {}).get("investor_sales")) or 0
    rate = round(100.0 * hit / investor_sales, 1) if investor_sales else None
    return {
        "months": sold.get("months"),
        "investor_sales": investor_sales,
        "score_bands": labels,
        "score_40_100": hit,
        "prediction_rate": None if rate is None else f"{rate}%",
        "half_bar": "Predictive AI should cover at least 50% of investor transactions.",
        "meets_half": None if rate is None else rate >= 50,
    }


def property_counts(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "",
                    neighborhood: str = "") -> dict:
    packet = load_packet(county, state, types)
    cached = packet.get("counts")
    if cached and not zip_code and not neighborhood and cached.get("zips") and "neighborhoods" in cached:
        return cached
    weather_data = packet.get("weather") or weather(account, county, state, types)
    name = weather_data["county"]["name"]
    state_code = weather_data["county"]["state"]
    notes = ["SiftMap inventory is today's snapshot, filtered to the named property type."]
    licensed = sees_off_market_score(account, name, state_code, types)
    county_count = _map_count(account, name, state_code, types)
    score_count = None
    accuracy = None
    if licensed:
        score_count = _map_count(
            account, name, state_code, types,
            extra={"investor_off_market_score_min": SCORE_MIN, "investor_off_market_score_max": SCORE_MAX},
        )
        try:
            accuracy = sold_accuracy(account, name, state_code, types, zip_code=zip_code, neighborhood=neighborhood)
        except CRMError as exc:
            notes.append(f"Sold Properties score accuracy did not load: {exc}")
    zip_rows = []
    asked = None
    parent_zip = None
    if neighborhood:
        asked = {
            "neighborhood": neighborhood,
            "inventory": _map_count(account, name, state_code, types, neighborhood=neighborhood),
        }
        if licensed:
            asked["score_40_100"] = _map_count(
                account, name, state_code, types, neighborhood=neighborhood,
                extra={"investor_off_market_score_min": SCORE_MIN, "investor_off_market_score_max": SCORE_MAX},
            )
        parent_zip = _parent_zip(account, name, state_code, types, neighborhood)
        if parent_zip:
            asked["parent_zip"] = parent_zip
            asked["parent_zip_inventory"] = _map_count(account, name, state_code, types, zip_code=parent_zip)
    elif zip_code:
        asked = {"zip": zip_code, "inventory": _map_count(account, name, state_code, types, zip_code=zip_code)}
        if licensed:
            asked["score_40_100"] = _map_count(
                account, name, state_code, types, zip_code=zip_code,
                extra={"investor_off_market_score_min": SCORE_MIN, "investor_off_market_score_max": SCORE_MAX},
            )
    else:
        zips = [row["zip"] for row in weather_data.get("zips") or []]
        if len(zips) > ZIP_COUNT_CAP:
            notes.append(f"{len(zips)} ZIPs is over the {ZIP_COUNT_CAP} ZIP count cap. County total only.")
        else:
            weather_by_zip = {row["zip"]: dict(row) for row in weather_data.get("zips") or []}
            for code in zips:
                row = weather_by_zip.get(code) or {"zip": code}
                try:
                    row["inventory"] = _map_count(account, name, state_code, types, zip_code=code)
                except CRMError:
                    row["inventory"] = None
                if licensed:
                    try:
                        row["score_40_100"] = _map_count(
                            account, name, state_code, types, zip_code=code,
                            extra={"investor_off_market_score_min": SCORE_MIN, "investor_off_market_score_max": SCORE_MAX},
                        )
                    except CRMError:
                        row["score_40_100"] = None
                zip_rows.append(row)
    hood_rows = []
    if not zip_code and not neighborhood:
        hoods = [dict(row) for row in weather_data.get("neighborhoods") or [] if row.get("name")]
        if len(hoods) > HOOD_COUNT_CAP:
            notes.append(
                f"{len(hoods)} neighborhoods is over the {HOOD_COUNT_CAP} neighborhood count cap. "
                f"Counted the {HOOD_COUNT_CAP} with the most Market Finder investor transactions."
            )
            hoods = hoods[:HOOD_COUNT_CAP]
        for hood in hoods:
            row = dict(hood)
            try:
                row["inventory"] = _map_count(account, name, state_code, types, neighborhood=str(hood["name"]))
            except CRMError:
                row["inventory"] = None
            if licensed:
                try:
                    row["score_40_100"] = _map_count(
                        account, name, state_code, types, neighborhood=str(hood["name"]),
                        extra={"investor_off_market_score_min": SCORE_MIN, "investor_off_market_score_max": SCORE_MAX},
                    )
                except CRMError:
                    row["score_40_100"] = None
            hood_rows.append(row)
    result = {
        "county": weather_data["county"],
        "property_types": types,
        "window": "SiftMap snapshot",
        "county_inventory": county_count,
        "ai_licensed": licensed,
        "score_40_100": score_count,
        "sold_accuracy": accuracy,
        "zip_count": len(zip_rows) or weather_data.get("zip_count"),
        "zips": zip_rows,
        "neighborhood_count": len(hood_rows) or weather_data.get("neighborhood_count"),
        "neighborhoods": hood_rows,
        "asked": asked,
        "notes": notes,
    }
    if not zip_code and not neighborhood:
        packet = load_packet(name, state_code, types)
        packet["counts"] = result
        if packet.get("weather"):
            by_zip = {row["zip"]: row for row in zip_rows}
            for row in packet["weather"].get("zips") or []:
                extra = by_zip.get(row["zip"])
                if extra:
                    row["inventory"] = extra.get("inventory")
                    if licensed:
                        row["score_40_100"] = extra.get("score_40_100")
            by_hood = {row["name"]: row for row in hood_rows}
            for row in packet["weather"].get("neighborhoods") or []:
                extra = by_hood.get(row.get("name"))
                if extra:
                    row["inventory"] = extra.get("inventory")
                    if licensed:
                        row["score_40_100"] = extra.get("score_40_100")
        save_packet(name, state_code, types, packet)
    return result


def _parent_zip(account: Account, county: str, state: str, types: list[str], neighborhood: str) -> str | None:
    try:
        table = account.sold_table(county, state, filters=_sold_filters(types, neighborhood=neighborhood), cap=500)
    except CRMError:
        table = {"rows": []}
    votes: Counter[str] = Counter()
    for row in table.get("rows") or []:
        code = str(row.get("property_zip") or "")[:5]
        if re.fullmatch(r"\d{5}", code):
            votes[code] += 1
    if votes:
        return votes.most_common(1)[0][0]
    query = {
        "county": county, "state": state, "neighborhood": neighborhood,
        "property_types": [MAP_TYPE[t] for t in types],
    }
    page = account.map_page(account.map_query(query).get("query") or query, 10, 0)
    for row in page.get("rows") or []:
        address = str(row.get("address") or "")
        match = re.search(r"\b(\d{5})(?:-\d{4})?\s*$", address)
        if match:
            return match.group(1)
    return None


def value_band(rows: list[dict]) -> dict:
    points = []
    for row in rows:
        median = _num(row.get("median_value"))
        if median is None or median <= 0:
            continue
        weight = _num(row.get("inventory")) or 1
        points.append((float(median), float(weight)))
    if not points:
        return {"low": None, "high": None, "share": "80%", "weighted": False}
    points.sort()
    total = sum(w for _, w in points)
    weighted = any((row.get("inventory") or 0) > 0 for row in rows)
    lo_cut, hi_cut = total * 0.10, total * 0.90
    seen = 0.0
    low = high = points[0][0]
    for median, weight in points:
        seen += weight
        if seen >= lo_cut and low == points[0][0]:
            low = median
        if seen >= hi_cut:
            high = median
            break
    low_r, high_r = _round_out(low, high)
    return {"low": low_r, "high": high_r, "share": "80%", "weighted": weighted}


def in_band(median, band: dict) -> bool | None:
    if median is None or band.get("low") is None or band.get("high") is None:
        return None
    return band["low"] <= float(median) <= band["high"]


def compute_value_band(account: Account, county: str, state: str, types: list[str]) -> dict:
    packet = load_packet(county, state, types)
    if packet.get("band") and packet.get("counts"):
        return packet["band"]
    counts = packet.get("counts") or property_counts(account, county, state, types)
    weather_data = packet.get("weather") or load_packet(county, state, types).get("weather") or weather(account, county, state, types)
    rows = counts.get("zips") or weather_data.get("zips") or []
    if not counts.get("zips"):
        weather_by = {row["zip"]: row for row in weather_data.get("zips") or []}
        rows = [{**weather_by.get(z, {}), "zip": z} for z in weather_by]
    band = value_band(rows)
    result = {
        "county": counts.get("county") or weather_data["county"],
        "property_types": types,
        "value_band": band,
        "zip_count": len(rows),
        "weighted_by": "SiftMap inventory" if band.get("weighted") else "unweighted ZIP medians",
        "notes": [
            "Middle 80% is the 10th to 90th percentile of ZIP median values, weighted by property count when inventory was pulled.",
        ],
    }
    packet = load_packet(county, state, types)
    packet["band"] = result
    save_packet(result["county"]["name"], result["county"]["state"], types, packet)
    return result


def _sale_history(detail: dict) -> list[dict]:
    hist = detail.get("sale_history")
    if isinstance(hist, list) and hist:
        return [leg for leg in hist if isinstance(leg, dict)]
    sales = detail.get("sales")
    return [leg for leg in sales if isinstance(leg, dict)] if isinstance(sales, list) else []


def _parse_date(value):
    if not value:
        return None
    text = str(value)[:10]
    try:
        return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def investor_legs(detail: dict, cutoff: datetime) -> list[dict]:
    tagged = classify_sale_history(_sale_history(detail), detail.get("mls_history"))
    out = []
    for leg in tagged:
        sold = _parse_date(leg.get("sale_date"))
        if not sold or sold < cutoff:
            continue
        tags = set(leg.get("tags") or [])
        if tags & {"INSTITUTIONAL_BUYER", "INTERFAMILY"}:
            continue
        strategy = next((name for name in ("FLIP", "WHOLETAIL", "WHOLESALE", "RENTAL") if name in tags), None)
        if not strategy and "CORPORATION_BUYER" not in tags:
            continue
        if not strategy:
            strategy = "PENDING"
        buyer = (leg.get("buyer_name") or "").strip()
        if not buyer:
            continue
        out.append({"buyer": buyer, "strategy": strategy, "sale_date": leg.get("sale_date")})
    return out


def thread_buyers(names: list[str]) -> list[int]:
    parent = list(range(len(names)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, left in enumerate(names):
        for j in range(i):
            if same_entity(left, names[j]):
                a, b = find(i), find(j)
                if a != b:
                    parent[b] = a
    return [find(i) for i in range(len(names))]


def buyer_stats(legs: list[dict]) -> dict:
    if not legs:
        return {"unique_buyers": 0, "inv_trans_12mo": 0, "top_buyer_share": None, "strategy_mix": {}}
    names = [leg["buyer"] for leg in legs]
    groups = thread_buyers(names)
    counts = Counter(groups)
    top = counts.most_common(1)[0][1]
    mix = Counter(leg["strategy"] for leg in legs)
    share = round(100.0 * top / len(legs), 1)
    return {
        "unique_buyers": len(counts),
        "inv_trans_12mo": len(legs),
        "top_buyer_share": f"{share}%",
        "strategy_mix": dict(mix),
    }


def _normalized(account: Account, query: dict) -> dict:
    prepared = account.map_query(query)
    if "pending" in prepared:
        raise CRMError("SiftMap needs a clearer place before this search can run.")
    return prepared["query"]


def search_investor_sales(account: Account, county: str, state: str, zip_code: str, types: list[str], cutoff: str) -> list[dict]:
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
    page = account.map_page(query, SEARCH_PAGE, 0)
    rows = [r for r in page.get("rows") or [] if isinstance(r, dict)]
    rows.sort(key=lambda r: (r.get("fetched_this_period") is not True, r.get("saved") is not True))
    return rows


def open_detail(account: Account, property_id) -> dict | None:
    got = account.map_detail(property_id, commit=True)
    detail = got.get("detail") if isinstance(got, dict) else None
    return detail if isinstance(detail, dict) else None


def sweep_zip(account: Account, county: str, state: str, zip_code: str, types: list[str],
              cutoff: datetime, budget: list[int]) -> dict:
    rows = search_investor_sales(account, county, state, zip_code, types, cutoff.date().isoformat())
    opened = 0
    legs: list[dict] = []
    hoods: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        if opened >= PER_ZIP_CAP or budget[0] <= 0:
            break
        pid = row.get("id") or row.get("dataflik_id")
        if not pid:
            continue
        try:
            detail = open_detail(account, pid)
        except CRMError as exc:
            # Nothing opened is an unknown count, not zero buyers.
            return {**(buyer_stats(legs) if opened else {}), "opened": opened, "matched": len(rows),
                    "stopped": str(exc), "neighborhoods": {}}
        budget[0] -= 1
        opened += 1
        if not detail:
            continue
        found = investor_legs(detail, cutoff)
        legs.extend(found)
        hood = detail.get("neighborhood")
        name = hood.get("name") if isinstance(hood, dict) else hood
        if name:
            hoods[str(name)].extend(found)
    stats = buyer_stats(legs)
    stats.update(opened=opened, matched=len(rows), neighborhoods={
        name: buyer_stats(items) for name, items in hoods.items()
    })
    if opened < len(rows):
        stats["coverage"] = f"opened {opened} of {len(rows)} recent investor sales"
    return stats


def unique_buyers(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "",
                  spend_usage: bool = True, detail_cap: int = DETAIL_CAP) -> dict:
    """The one paid buyer pull. Demand and farm rank use it too, so the unique-buyers limit holds in all three."""
    with skill_gate.step("unique-buyers"):
        room = skill_gate.paid_room(detail_cap)
        return _pull_unique_buyers(account, county, state, types, zip_code=zip_code,
                                   spend_usage=spend_usage and room > 0, detail_cap=room)


def _pull_unique_buyers(account: Account, county: str, state: str, types: list[str], *, zip_code: str,
                        spend_usage: bool, detail_cap: int) -> dict:
    packet = load_packet(county, state, types)
    cached = packet.get("buyers")
    if cached and not zip_code and cached.get("zips"):
        return cached
    weather_data = packet.get("weather") or weather(account, county, state, types)
    name, state_code = weather_data["county"]["name"], weather_data["county"]["state"]
    notes = ["Unique buyers are SiftMap last-sale History over 12 months. Names never leave this pull."]
    if not spend_usage:
        result = {
            "county": weather_data["county"], "property_types": types,
            "window": "SiftMap last sale, 12 months",
            "unique_buyers_missing": True, "usage_opens": 0, "zips": [],
            "notes": notes + ["Unique-buyer demand was not pulled. Detail opens spend property usage."],
        }
        return result
    cutoff = datetime.now(timezone.utc) - timedelta(days=LOOKBACK_DAYS)
    budget = [max(0, int(detail_cap))]
    try:
        usage = account.usage_left()
        left = usage.get("allowance_left")
        if isinstance(left, int):
            budget[0] = max(0, min(budget[0], left))
            if budget[0] == 0:
                notes.append("No property usage left, so unique buyers were not counted.")
    except (CRMError, DataSiftAuthError):
        notes.append("Usage balance was unavailable. Unique-buyer opens still stop if DataSift refuses them.")
    zip_rows = [dict(row) for row in weather_data.get("zips") or []]
    if zip_code:
        sweep_order = [row for row in zip_rows if row["zip"] == zip_code] or [{"zip": zip_code}]
    else:
        sweep_order = sorted(zip_rows, key=lambda r: -(r.get("investor_transactions") or 0))[:TOP_SWEEP_ZIPS]
    by_zip = {row["zip"]: row for row in zip_rows}
    usage_spent = 0
    hood_buyers: dict[str, dict] = {}
    for row in sweep_order:
        if budget[0] <= 0:
            break
        stats = sweep_zip(account, name, state_code, row["zip"], types, cutoff, budget)
        target = by_zip.setdefault(row["zip"], {"zip": row["zip"]})
        target["unique_buyers"] = stats.get("unique_buyers")
        target["inv_trans_12mo"] = stats.get("inv_trans_12mo")
        target["top_buyer_share"] = stats.get("top_buyer_share")
        target["strategy_mix"] = stats.get("strategy_mix")
        if stats.get("coverage"):
            target["buyer_coverage"] = stats["coverage"]
        if stats.get("stopped"):
            notes.append(stats["stopped"])
            break
        usage_spent += stats.get("opened") or 0
        for hood, extra in (stats.get("neighborhoods") or {}).items():
            hood_buyers[hood] = extra
    counted = [row for row in by_zip.values() if row.get("unique_buyers") is not None]
    if not zip_code and counted:
        notes.append(
            f"Unique buyers counted on the {len(counted)} ZIPs with the most Market Finder investor transactions, "
            f"up to {detail_cap} SiftMap detail opens. Other ZIPs have no unique-buyer count."
        )
    result = {
        "county": weather_data["county"],
        "property_types": types,
        "window": "SiftMap last sale, 12 months",
        "unique_buyers_missing": not counted,
        "usage_opens": usage_spent,
        "detail_cap": detail_cap,
        "zips": counted if zip_code else counted,
        "neighborhoods": [{"name": n, **stats} for n, stats in hood_buyers.items()],
        "notes": notes,
    }
    if zip_code and counted:
        result["asked_zip"] = counted[0]
    if not zip_code and counted:
        packet = load_packet(name, state_code, types)
        if revision(packet.get("buyers")) != revision(result):
            # New buyer counts invalidate everything computed from the old ones.
            packet.pop("demand", None)
            packet.pop("farm", None)
        packet["buyers"] = result
        save_packet(name, state_code, types, packet)
    return result


def revision(part: dict | None) -> str:
    """Content revision of one packet part, so a dependent result knows when its input changed."""
    if not part:
        return ""
    body = {k: v for k, v in part.items() if k not in ("saved_at", "revision")}
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()[:16]


def demand_score(account: Account, county: str, state: str, types: list[str], *, spend_usage: bool = True,
                 detail_cap: int = DETAIL_CAP) -> dict:
    packet = load_packet(county, state, types)
    if not skill_gate.usable("unique-buyers"):
        packet = {k: v for k, v in packet.items() if k not in ("buyers", "demand")}
    cached = packet.get("demand")
    # A cached score is reused only while the buyers it was computed from are unchanged and complete.
    if (cached and cached.get("zips") and not cached.get("unique_buyers_missing")
            and cached.get("buyers_revision") == revision(packet.get("buyers"))):
        return cached
    counts = packet.get("counts") or property_counts(account, county, state, types)
    try:
        buyers = packet.get("buyers") or unique_buyers(
            account, county, state, types, spend_usage=spend_usage, detail_cap=detail_cap,
        )
    except skill_gate.StepOff:
        buyers = {"unique_buyers_missing": True, "zips": [], "neighborhoods": []}
    weather_data = packet.get("weather") or weather(account, county, state, types)
    count_by = {row["zip"]: row for row in counts.get("zips") or []}
    buyer_by = {row["zip"]: row for row in buyers.get("zips") or []}
    weather_by = {row["zip"]: row for row in weather_data.get("zips") or []}
    rows = []
    for zip_code, weather_row in weather_by.items():
        inventory = (count_by.get(zip_code) or {}).get("inventory")
        unique = (buyer_by.get(zip_code) or {}).get("unique_buyers")
        score = None
        if unique is not None and inventory:
            score = round(unique / float(inventory), 6)
        rows.append({
            "zip": zip_code,
            "unique_buyers": unique,
            "inventory": inventory,
            "demand_score": score,
            "investor_transactions": weather_row.get("investor_transactions"),
            "homes_sold_last_month": weather_row.get("homes_sold_last_month"),
            "median_days_on_market": weather_row.get("median_days_on_market"),
            "median_value": weather_row.get("median_value"),
        })
    known = [row for row in rows if row.get("demand_score") is not None]
    county_unique = sum(row["unique_buyers"] or 0 for row in known)
    county_inventory = counts.get("county_inventory") or sum((row.get("inventory") or 0) for row in count_by.values())
    # Unknown buyers are unknown demand, never zero. The county score covers only ZIPs with a
    # measured buyer count, over those same ZIPs' inventory; a measured zero stays zero.
    known_inventory = sum(row["inventory"] for row in known)
    county_score = round(county_unique / float(known_inventory), 6) if known and known_inventory else None
    for row in rows:
        if row.get("demand_score") is None or not county_score:
            row["vs_county"] = None
        else:
            row["vs_county"] = round(row["demand_score"] / county_score, 3)
    rows.sort(key=lambda r: (-(r.get("demand_score") or -1), str(r.get("zip") or "")))
    hoods = []
    buyer_hoods = {row["name"]: row for row in buyers.get("neighborhoods") or []}
    count_hoods = {row["name"]: row for row in counts.get("neighborhoods") or []}
    for hood in weather_data.get("neighborhoods") or []:
        extra = buyer_hoods.get(hood["name"]) or {}
        inventory = (count_hoods.get(hood["name"]) or {}).get("inventory")
        if inventory is None:
            inventory = hood.get("inventory")
        unique = extra.get("unique_buyers")
        score = None
        if unique is not None and inventory:
            score = round(unique / float(inventory), 6)
        hoods.append({
            "name": hood["name"],
            "unique_buyers": unique,
            "inventory": inventory,
            "demand_score": score,
            "investor_transactions": hood.get("investor_transactions"),
            "median_value": hood.get("median_value"),
        })
    result = {
        "county": weather_data["county"],
        "property_types": types,
        "county_unique_buyers": county_unique if known else None,
        "county_inventory": county_inventory,
        "county_demand_score": county_score,
        "demand_coverage": {"zips_measured": len(known), "zips": len(rows), "inventory_measured": known_inventory},
        "unique_buyers_missing": buyers.get("unique_buyers_missing", True) or not known,
        "buyers_revision": revision(buyers),
        "zips": rows,
        "neighborhoods": hoods[:20],
        "notes": [
            "Demand Score is unique investor buyers divided by property count. County-relative vs_county is that ZIP over the county score.",
            "High Demand Score is not the farm. Farm rank also needs opportunity and the value band.",
        ],
    }
    packet = load_packet(county, state, types)
    if (packet.get("farm") or {}).get("demand_revision") != revision(result):
        packet.pop("farm", None)
    packet["demand"] = result
    save_packet(county, state, types, packet)
    return result


def percent(ratio: float | None) -> str | None:
    """Demand Score ratio as the percent shown to people: 0.00298 -> '0.30%'. The math stays on the ratio."""
    return None if ratio is None else f"{ratio * 100:.2f}%"


def as_percent(result: dict) -> dict:
    """Copy of a Demand Score result with every score as a percent string. The cached packet keeps ratios."""
    out = dict(result)
    if "county_demand_score" in out:
        out["county_demand_score"] = percent(out["county_demand_score"])
    for key in ("zips", "neighborhoods", "farm", "refused"):
        if isinstance(out.get(key), list):
            out[key] = [{**row, "demand_score": percent(row.get("demand_score"))} if "demand_score" in row else row
                        for row in out[key]]
    return out


def farm_rank(account: Account, county: str, state: str, types: list[str], *, spend_usage: bool = True,
              detail_cap: int = DETAIL_CAP) -> dict:
    packet = load_packet(county, state, types)
    band_data = packet.get("band") or compute_value_band(account, county, state, types)
    # demand_score reuses its cache only while its buyers are unchanged, so new buyers flow through.
    demand = demand_score(account, county, state, types, spend_usage=spend_usage, detail_cap=detail_cap)
    cached = load_packet(county, state, types).get("farm")
    if (cached and cached.get("farm") and not cached.get("unique_buyers_missing")
            and cached.get("demand_revision") == revision(demand)):
        return cached
    weather_data = load_packet(county, state, types).get("weather") or weather(account, county, state, types)
    band = band_data["value_band"]
    weather_by = {row["zip"]: row for row in weather_data.get("zips") or []}
    ranked = []
    refused = []
    for row in demand.get("zips") or []:
        item = dict(row)
        weather_row = weather_by.get(row["zip"]) or {}
        item["in_band"] = in_band(item.get("median_value") or weather_row.get("median_value"), band)
        item["homes_on_market"] = weather_row.get("homes_on_market")
        opportunity = (item.get("investor_transactions") or 0) > 0 and (
            (item.get("homes_sold_last_month") or 0) > 0 or (item.get("inventory") or 0) > 0
        )
        item["opportunity"] = opportunity
        reasons = []
        if item.get("unique_buyers") is None:
            reasons.append("unique buyers missing")
        if item.get("in_band") is False:
            reasons.append("outside the value band")
        if not opportunity:
            reasons.append("no opportunity to close more deals")
        if (item.get("demand_score") or 0) > 0 and reasons:
            refused.append({"zip": item["zip"], "demand_score": item.get("demand_score"), "reasons": reasons})
        item["farmable"] = not reasons and item.get("in_band") is True
        ranked.append(item)
    farmable = [row for row in ranked if row.get("farmable")]
    farmable.sort(key=lambda r: (
        -(r.get("demand_score") or 0),
        -(r.get("investor_transactions") or 0),
        -(r.get("homes_sold_last_month") or 0),
        r.get("median_days_on_market") if isinstance(r.get("median_days_on_market"), (int, float)) else 9999,
        str(r.get("zip") or ""),
    ))
    for i, row in enumerate(farmable, 1):
        row["rank"] = i
    farm = farmable[:FARM]
    hoods = []
    for hood in weather_data.get("neighborhoods") or []:
        if (hood.get("investor_transactions") or 0) < NEIGHBORHOOD_MIN:
            continue
        hoods.append({**hood, "in_band": in_band(hood.get("median_value"), band)})
    hoods.sort(key=lambda r: (r.get("in_band") is not True, -(r.get("investor_transactions") or 0)))
    result = {
        "county": weather_data["county"],
        "property_types": types,
        "value_band": band,
        "unique_buyers_missing": demand.get("unique_buyers_missing"),
        "demand_revision": revision(demand),
        "farm": farm,
        "refused": refused[:12],
        "neighborhoods": hoods[:12],
        "notes": [
            "The farm is high demand, high opportunity, and inside the value band. High Demand Score alone is not the farm.",
            "Neighborhoods with fewer than 6 investor transactions in the Market Finder window are too thin to farm.",
        ],
    }
    packet = load_packet(county, state, types)
    packet["farm"] = result
    save_packet(county, state, types, packet)
    return result


BOX_VERSION = 9
BOX_YEAR_SPREAD = 25
BOX_NEWEST_AGE = 10
BOX_SQFT_STEP = 250
BOX_MIN_SHARE = 0.03
BOX_MAX_SITUATIONS = 12
BOX_MIN_SALES = 10
SCORE_LAYER = "off_market_score_40"
EQUITY_CODES = frozenset({"is_high_equity", "is_free_and_clear"})
EQUITY_MIN = 30  # percent; SiftMap extra_equity_percent_min
# Event flags drop off once the house sells, so today's SiftMap count undercounts six months of them.
BOX_EVENTS = frozenset({
    "is_final_judgment", "is_lis_pendens", "is_notice_of_default", "is_notice_of_foreclosure", "is_court_order",
    "is_probate_properties", "is_pre_probate", "is_obituary_property", "is_estate_sales", "is_inheritance_property",
    "is_vacant_property", "is_divorce_property", "is_bankruptcy_property", "is_eviction", "is_zombie_property",
})
# Sale-row distressor codes that SiftMap also filters on (reference/siftmap-filters.md), in plain words.
BOX_LABELS = {
    "is_absentee_owners": "Absentee", "is_free_and_clear": "Free and clear", "is_high_equity": "High equity",
    "is_senior_homeowners": "Senior owner", "is_oos_owners": "Out-of-state owner", "is_tired_landlord": "Tired landlord",
    "is_vacant_property": "Vacant", "is_final_judgment": "Foreclosure final judgment", "is_lis_pendens": "Lis pendens",
    "is_notice_of_default": "Notice of default", "is_notice_of_foreclosure": "Notice of foreclosure",
    "is_heirs_property": "Heirs", "is_probate_properties": "Probate", "is_pre_probate": "Pre-probate",
    "is_inheritance_property": "Inheritance", "is_estate_sales": "Estate sale", "is_obituary_property": "Obituary",
    "is_recent_deliquent": "Tax delinquent", "is_state_tax": "Tax lien", "is_federal_lien": "Federal lien",
    "is_hoa_lien": "HOA lien", "is_other_lien": "Other lien", "is_judgment_liens": "Judgment lien",
    "is_court_order": "Court order", "is_bankruptcy_property": "Bankruptcy", "is_divorce_property": "Divorce",
    "is_eviction": "Eviction", "is_bad_credit": "Bad credit", "is_low_income": "Low income",
    "is_zombie_property": "Zombie", "is_short_term_loan": "Short-term loan", "is_criminal_felony": "Criminal felony",
    SCORE_LAYER: f"Off-Market Investor Score {SCORE_MIN}+",
}


def _sale_flags(row: dict, score_unlocked: bool = False) -> set[str]:
    data = row.get("distressor_data") if isinstance(row.get("distressor_data"), dict) else {}
    flags = {code for code, on in data.items()
             if code in BOX_LABELS and (on is True or (isinstance(on, dict) and on.get("is_active") is True))}
    if score_unlocked and (_num(row.get("investor_off_market_score")) or 0) >= SCORE_MIN:
        flags.add(SCORE_LAYER)
    return flags


def _percentile(values, share: float) -> float | None:
    nums = sorted(float(v) for v in values if v is not None)
    if not nums:
        return None
    pos = (len(nums) - 1) * share
    low = int(pos)
    high = min(low + 1, len(nums) - 1)
    return nums[low] + (nums[high] - nums[low]) * (pos - low)


def _share(part: int, whole: int) -> str | None:
    return None if not whole else f"{round(100.0 * part / whole, 1)}%"


def year_range(years, this_year: int) -> dict | None:
    """Average year built plus or minus 25 years, and nothing built in the last 10 years."""
    nums = [int(y) for y in years if _num(y)]
    if not nums:
        return None
    mean = sum(nums) / len(nums)
    low = round(mean) - BOX_YEAR_SPREAD
    high = min(round(mean) + BOX_YEAR_SPREAD, this_year - BOX_NEWEST_AGE)
    inside = sum(1 for y in nums if low <= y <= high)
    return {"low": low, "high": high, "mean": round(mean), "median": round(_percentile(nums, 0.5)),
            "covers": _share(inside, len(nums)), "rows": len(nums)}


def sqft_range(sqfts) -> dict | None:
    """10th to 90th percentile living area, each end rounded down to 250 sqft. Shown, not filtered."""
    nums = [float(s) for s in sqfts if _num(s)]
    if not nums:
        return None
    low = int(_percentile(nums, 0.1) // BOX_SQFT_STEP * BOX_SQFT_STEP)
    high = int(_percentile(nums, 0.9) // BOX_SQFT_STEP * BOX_SQFT_STEP)
    if high <= low:
        high = low + BOX_SQFT_STEP
    inside = sum(1 for s in nums if low <= s <= high)
    return {"low": low, "high": high, "median": round(_percentile(nums, 0.5)), "covers": _share(inside, len(nums)),
            "rows": len(nums), "in_filter": False}


def seller_tenure(rows: list[dict]) -> dict | None:
    """How long the seller owned the house before this sale (prev_ownership_months). Shown, not filtered."""
    years = [m / 12.0 for m in (_num(r.get("prev_ownership_months")) for r in rows) if m is not None]
    if not years:
        return None
    return {"median": round(_percentile(years, 0.5), 1),
            "middle_half": [round(_percentile(years, 0.25), 1), round(_percentile(years, 0.75), 1)],
            "rows": len(years), "of": len(rows), "in_filter": False}


def _layer_filters(layers, *, match: str = "all", min_match: int | None = None) -> dict:
    """SiftMap filter for situations: 'all' (AND), 'any' (OR), or explicit min_match."""
    codes = [code for code in layers if code != SCORE_LAYER]
    out: dict = {}
    if codes:
        need = min_match if min_match is not None else (1 if match == "any" else len(codes))
        out.update(distressors_method="custom", distressors_include=",".join(codes),
                   distressors_include_min_match=need)
    if SCORE_LAYER in layers:
        out["investor_off_market_score_min"] = SCORE_MIN
    return out


def _unique_buyers(rows: list[dict]) -> int:
    return len({r.get("buyer_id") for r in rows if r.get("buyer_id")})


def _rung(layers: list[str], rows: list[dict], records: int | None, base_rate: float | None,
          base_filters: dict, *, total_sales: int = 0, base_records: int | None = None,
          match: str = "all", min_match: int | None = None, extra: dict | None = None,
          label: str | None = None) -> dict:
    sales = len(rows)
    rate = round(1000.0 * sales / records, 1) if records else None
    doors = round(records / sales, 1) if records and sales else None
    return {
        "layers": [label] if label else [BOX_LABELS.get(code, code) for code in layers],
        "codes": list(layers),
        "records": records,
        "records_share": _share(records, base_records) if records is not None and base_records else None,
        "investor_sales": sales,
        "sales_share": _share(sales, total_sales) if total_sales else None,
        "unique_buyers": _unique_buyers(rows),
        "doors_per_sale": doors,
        "sales_per_1000_records": rate,
        "lift": f"{round(rate / base_rate, 1)}x" if rate is not None and base_rate else None,
        "siftmap_filters": {**base_filters, **_layer_filters(layers, match=match, min_match=min_match),
                            **(extra or {})},
    }


def stack_situations(rows: list[dict], count, base_filters: dict, *, score_unlocked: bool) -> dict:
    """Rank situations by doors per investor sale (tightest first), then build a data priority pyramid.

    `rows` are the investor sales inside the avatar. `count(filters)` is the SiftMap record count for the
    avatar plus those filters. Situations sort from fewest doors per deal to widest. The pyramid expands
    outward (OR / union) across evergreen situations in that priority order, skipping any layer that adds
    fewer than 5% new avatar sales, so every tier shows cumulative records (% of avatar) and cumulative
    investor sales (% captured). Event situations (BOX_EVENTS) sit at the top of the ranked list as their
    own hot list and stay out of the evergreen pyramid because their flags turn over after sale.
    """
    flags = [_sale_flags(r, score_unlocked) for r in rows]
    total_sales = len(rows)
    base_records = count({})
    base_rate = round(1000.0 * total_sales / base_records, 1) if base_records else None
    base = _rung([], rows, base_records, base_rate, base_filters,
                 total_sales=total_sales, base_records=base_records)
    tally = Counter(code for f in flags for code in f)
    floor = max(1, math.ceil(BOX_MIN_SHARE * total_sales))
    candidates = [code for code, n in tally.most_common() if n >= floor][:BOX_MAX_SITUATIONS]

    def matching_any(layers) -> list[dict]:
        want = set(layers)
        return [r for r, f in zip(rows, flags, strict=True) if want & f]

    situations = []
    for code in candidates:
        hit = matching_any([code])
        rung = _rung([code], hit, count(_layer_filters([code])), base_rate, base_filters,
                     total_sales=total_sales, base_records=base_records)
        rung["share"] = rung["sales_share"]
        rung["turns_over"] = code in BOX_EVENTS
        rung.pop("siftmap_filters")
        situations.append(rung)
    situations.sort(key=lambda r: (
        r["doors_per_sale"] is None,
        r["doors_per_sale"] if r["doors_per_sale"] is not None else float("inf"),
        -r["investor_sales"],
    ))

    # Evergreen priority pyramid: expand outward from fewest doors/sale to widest capture.
    # SCORE_LAYER cannot be OR'd with distressors_include in SiftMap, so keep it out of the OR union.
    evergreen = [s["codes"][0] for s in situations
                 if not s["turns_over"] and s["codes"][0] != SCORE_LAYER]
    min_gain = max(5, math.ceil(0.05 * total_sales))
    stack: list[dict] = []
    chosen: list[str] = []
    prev_sales = 0
    for code in evergreen:
        trial = [*chosen, code]
        hit = matching_any(trial)
        if chosen and len(hit) - prev_sales < min_gain:
            continue
        chosen = trial
        prev_sales = len(hit)
        rung = _rung(chosen, hit, count(_layer_filters(chosen, match="any")), base_rate, base_filters,
                     total_sales=total_sales, base_records=base_records, match="any")
        stack.append(rung)
    # Combo niches: AND pairs of evergreen situations with at least BOX_MIN_SALES investor sales.
    def matching_all(layers) -> list[dict]:
        need = set(layers)
        return [r for r, f in zip(rows, flags, strict=True) if need <= f]

    combinations: list[dict] = []
    for i, first in enumerate(evergreen):
        for second in evergreen[i + 1:]:
            hit = matching_all([first, second])
            if len(hit) < BOX_MIN_SALES:
                continue
            rung = _rung([first, second], hit, count(_layer_filters([first, second], match="all")),
                         base_rate, base_filters, total_sales=total_sales, base_records=base_records, match="all")
            combinations.append(rung)
    combinations.sort(key=lambda r: (
        r["doors_per_sale"] is None,
        r["doors_per_sale"] if r["doors_per_sale"] is not None else float("inf"),
        -r["investor_sales"],
    ))
    combinations = combinations[:8]
    # Four mutually exclusive REISift Buckets: Vacant, Stacked (2+ niches w/ equity, not vacant),
    # Ouchies (1 niche, not vacant), Equity (0 niches, equity only, not vacant).
    niches = [code for code in candidates
              if code not in EQUITY_CODES and code not in {"is_vacant_property", SCORE_LAYER}]
    niche_set = set(niches)
    vacant_rows = [r for r, f in zip(rows, flags, strict=True) if "is_vacant_property" in f]
    non_vacant = [(r, f) for r, f in zip(rows, flags, strict=True) if "is_vacant_property" not in f]
    stacked_rows = [r for r, f in non_vacant if (f & EQUITY_CODES) and len(f & niche_set) >= 2]
    ouchies_rows = [r for r, f in non_vacant if len(f & niche_set) == 1]
    equity_rows = [r for r, f in non_vacant if not (f & niche_set) and (f & EQUITY_CODES)]
    eq_score_40 = sum(1 for r in equity_rows if (_num(r.get("investor_off_market_score")) or 0) >= SCORE_MIN)

    buckets: list[dict] = []
    if vacant_rows:
        vac_f = {"distressors_method": "custom", "distressors_include": "is_vacant_property",
                 "distressors_include_min_match": 1}
        buckets.append(_rung(["is_vacant_property"], vacant_rows, count(vac_f), base_rate, base_filters,
                             total_sales=total_sales, base_records=base_records, extra=vac_f,
                             label="Vacant"))
    if niches:
        niche_csv = ",".join(niches)
        st_f = {"distressors_method": "custom", "distressors_include": niche_csv,
                "distressors_include_min_match": 2, "distressors_exclude": "is_vacant_property",
                "extra_equity_percent_min": EQUITY_MIN}
        if stacked_rows:
            buckets.append(_rung(niches, stacked_rows, count(st_f), base_rate, base_filters,
                                 total_sales=total_sales, base_records=base_records, min_match=2,
                                 extra={"distressors_exclude": "is_vacant_property",
                                        "extra_equity_percent_min": EQUITY_MIN},
                                 label="Stacked (2+ niches w/ 30%+ equity, not vacant)"))
        one_plus = count({"distressors_method": "custom", "distressors_include": niche_csv,
                          "distressors_include_min_match": 1, "distressors_exclude": "is_vacant_property"})
        two_plus = count({"distressors_method": "custom", "distressors_include": niche_csv,
                          "distressors_include_min_match": 2, "distressors_exclude": "is_vacant_property"})
        ouch_rec = (one_plus - two_plus) if one_plus is not None and two_plus is not None else None
        if ouchies_rows:
            buckets.append(_rung(niches, ouchies_rows, ouch_rec, base_rate, base_filters,
                                 total_sales=total_sales, base_records=base_records, match="any",
                                 extra={"distressors_exclude": "is_vacant_property"},
                                 label="Ouchies (single distressor, not vacant)"))
        eq_f = {"distressors_method": "custom",
                "distressors_exclude": ",".join(["is_vacant_property", *niches]),
                "extra_equity_percent_min": EQUITY_MIN}
        if equity_rows:
            eq_rung = _rung([], equity_rows, count(eq_f), base_rate, base_filters,
                            total_sales=total_sales, base_records=base_records, extra=eq_f,
                            label="Equity only (30%+ equity, no other distressors, not vacant)")
            eq_rung["sold_ai_score_40_plus"] = eq_score_40
            buckets.append(eq_rung)
    # 5th category: AI Score Breakdown from Sold Properties (adds SiftMap record counts if unlocked).
    score_bands: list[dict] = []
    for label, lo, hi in (("80-100", 80, 100), ("60-79", 60, 79), ("40-59", 40, 59),
                          ("20-39", 20, 39), ("0-19", 0, 19)):
        band_rows = [r for r in rows
                     if (s := _num(r.get("investor_off_market_score"))) is not None and lo <= s <= hi]
        band_f = {"investor_off_market_score_min": lo, "investor_off_market_score_max": hi}
        rec = count(band_f) if score_unlocked else None
        score_bands.append(_rung([], band_rows, rec, base_rate, base_filters,
                                 total_sales=total_sales, base_records=base_records,
                                 extra=band_f if score_unlocked else None, label=f"AI Score {label}"))
    scored_40 = [r for r in rows if (_num(r.get("investor_off_market_score")) or -1) >= SCORE_MIN]
    if scored_40:
        band_f = {"investor_off_market_score_min": SCORE_MIN, "investor_off_market_score_max": SCORE_MAX}
        rec = count(band_f) if score_unlocked else None
        score_bands.append(_rung([], scored_40, rec, base_rate, base_filters,
                                 total_sales=total_sales, base_records=base_records,
                                 extra=band_f if score_unlocked else None, label="AI Score 40+ (total)"))
    return {"base": base, "buckets": buckets, "ai_score_breakdown": score_bands,
            "situations": situations, "combinations": combinations, "stack": stack}


def buy_box(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "") -> dict:
    """The property avatar investors bought, the situations that made them sell, and what marketing to it reaches.

    Avatar: year built range, value band, and the farm ZIPs. Situations: Sold Properties distressor flags at the
    sale, ranked by investor sales covered, then stacked. Every rung reports SiftMap records today, investor sales
    in the Sold Properties window, and the unique buyers on those sales.
    """
    packet = load_packet(county, state, types)
    cached = packet.get("buy_box")
    if cached and cached.get("version") == BOX_VERSION and not zip_code:
        return cached
    name, state_code, _fips = resolve(account, county, state)
    table = account.sold_table(name, state_code, filters=_sold_filters(types, zip_code=zip_code))
    rows = table.get("rows") or []
    scope = table.get("scope") or {}
    months = sorted(str(m)[:7] for m in scope.get("months") or [])
    window = f"Sold Properties {months[0]} to {months[-1]}" if months else "Sold Properties available months"
    packet = load_packet(name, state_code, types)
    band = (packet.get("band") or {}).get("value_band") or {}
    farm = [str(r["zip"]) for r in (packet.get("farm") or {}).get("farm") or [] if r.get("zip")]
    zip_of = {id(r): str(r.get("property_zip") or "")[:5] for r in rows}
    if zip_code:
        zips, zip_source = [zip_code], "asked"
    elif farm:
        zips, zip_source = farm, "farm"
    else:
        zips = [z for z, _ in Counter(z for z in zip_of.values() if z).most_common(FARM)]
        zip_source = "most investor sales"
    notes = [
        "Buy box is the property avatar from Sold Properties investor sales, then a data priority pyramid of the "
        "situations those houses had when they sold. Records are today's SiftMap count with the same filters.",
        "Fewer doors per sale is not automatically better: you still need list volume to produce deals, and at a "
        "35-50% contact rate you only reach roughly a third to half of the sales in a tier. Work the tightest tiers "
        "first with your highest-contact channels, then expand down the pyramid until the list has enough volume.",
        "Investor sales and unique buyers are Sold Properties, same window. Unique buyers here are distinct buyers "
        "on those sales, not the 12-month SiftMap sweep.",
        "Sqft and seller tenure are shown, not filtered. Beds and baths stay out unless asked.",
    ]
    if zip_source == "most investor sales":
        notes.append("No farm in the packet, so the ZIPs are the five with the most investor sales.")
    years = year_range([r.get("year_built") for r in rows], datetime.now(timezone.utc).year)
    base_filters: dict = {}
    if years:
        base_filters.update(extra_year_built_min=years["low"], extra_year_built_max=years["high"])
    if band.get("low") is not None and band.get("high") is not None:
        base_filters.update(value_type="est_value", value_min=band["low"], value_max=band["high"])
    else:
        notes.append("No value band in the packet, so the avatar has no value range.")

    def inside(row: dict) -> bool:
        if zip_of[id(row)] not in zips:
            return False
        if years:
            built = _num(row.get("year_built"))
            if built is None or not years["low"] <= built <= years["high"]:
                return False
        if "value_min" in base_filters:
            value = _num(row.get("property_value"))
            if value is None or not base_filters["value_min"] <= value <= base_filters["value_max"]:
                return False
        return True

    avatar_rows = [r for r in rows if inside(r)]
    unlocked = (packet.get("counts") or {}).get("ai_licensed")
    if unlocked is None:
        try:
            unlocked = sees_off_market_score(account, name, state_code, types)
        except CRMError:
            unlocked = False
    if not unlocked:
        notes.append("Off-Market Investor Score is not on for this county.")
    counted: dict[str, int | None] = {}

    def count(extra: dict) -> int | None:
        key = json.dumps(extra, sort_keys=True)
        if key not in counted:
            found = account.map_search({
                "county": name, "state": state_code, "zips": zips,
                "property_types": [MAP_TYPE[t] for t in types], "filters": {**base_filters, **extra},
            }, limit=1)
            total = found.get("total")
            counted[key] = int(total) if isinstance(total, int) else None
        return counted[key]

    try:
        ladder = stack_situations(avatar_rows, count, base_filters, score_unlocked=bool(unlocked))
    except CRMError as exc:
        notes.append(f"SiftMap record counts did not load: {exc}")
        ladder = stack_situations(avatar_rows, lambda _extra: None, base_filters, score_unlocked=bool(unlocked))
    codes = {s["codes"][0] for s in ladder["situations"]}
    if codes & BOX_EVENTS:
        notes.append("Situations marked turns over drop off once the house sells. Today's records undercount six "
                     "months of them, so their doors per sale reads low. Work them as their own hot list at the "
                     "tip of the pyramid; they stay out of the evergreen union.")
    notes.append("AI Score 20-39 still produces sales, but typically holds roughly as many properties as 40-100 "
                 "with far fewer investor sales. Prioritize niche combinations and 40+ AI scores first; only scale "
                 "into 20-39 by combining with distressors and/or Visual Distress AI score.")
    notes.append("siftmap_search plus a rung's siftmap_filters is the exact SiftMap search for that buy box.")
    result = {
        "version": BOX_VERSION,
        "county": {"name": name, "state": state_code},
        "property_types": types,
        "window": window,
        "investor_sales": len(rows),
        "unique_buyers": _unique_buyers(rows),
        "avatar": {
            "year_built": years,
            "value_band": band or None,
            "zips": zips,
            "zip_source": zip_source,
            "sqft": sqft_range([r.get("living_area_sqft") for r in rows]),
            "seller_years_owned": seller_tenure(rows),
        },
        "avatar_sales_left_out": len(rows) - len(avatar_rows),
        "score_unlocked": bool(unlocked),
        "siftmap_search": {"county": name, "state": state_code, "zips": zips,
                           "property_types": [MAP_TYPE[t] for t in types]},
        **ladder,
        "notes": notes,
    }
    if not zip_code:
        packet = load_packet(name, state_code, types)
        packet["buy_box"] = result
        save_packet(name, state_code, types, packet)
    return result


def _addresses(raw: str) -> list[str]:
    parts = re.split(r"[\n;]+", raw or "")
    out = []
    for part in parts:
        text = part.strip().strip(",")
        if text:
            out.append(text)
    return out


def _zip_from_address(address: str) -> str:
    match = re.search(r"\b(\d{5})(?:-\d{4})?\b", address or "")
    return match.group(1) if match else ""


def closed_deal_overlay(account: Account, county: str, state: str, types: list[str], addresses: str, *,
                        spend_usage: bool = False, detail_cap: int = 50) -> dict:
    deals = _addresses(addresses)
    if not deals:
        return {"ok": False, "exit_code": 1, "error": "Need the closed-deal addresses. Do not invent closings."}
    farm = load_packet(county, state, types).get("farm")
    farm_zips = {row["zip"] for row in (farm or {}).get("farm") or []}
    placed = []
    missed = []
    budget = max(0, int(detail_cap)) if spend_usage else 0
    for address in deals:
        found = account.map_find(address)
        props = found.get("properties") or []
        if not props:
            missed.append(address)
            continue
        row = props[0]
        zip_code = _zip_from_address(str(row.get("address") or address))
        item = {
            "address": row.get("address") or address,
            "zip": zip_code,
            "estimated_value": _num(row.get("estimatedValue")),
            "in_farm": zip_code in farm_zips if farm_zips else None,
        }
        if budget > 0 and row.get("id"):
            try:
                detail = open_detail(account, row["id"])
                budget -= 1
                if detail:
                    item["year_built"] = _num(detail.get("year_built") or detail.get("yearBuilt"))
                    item["sqft"] = _num(detail.get("squareFeet") or detail.get("sqft"))
                    hood = detail.get("neighborhood")
                    item["neighborhood"] = hood.get("name") if isinstance(hood, dict) else hood
            except CRMError as exc:
                item["detail_note"] = str(exc)
        placed.append(item)
    by_zip: Counter[str] = Counter(item["zip"] for item in placed if item.get("zip"))
    keep = sorted({item["zip"] for item in placed if item.get("in_farm")})
    missing_farm = sorted(z for z in farm_zips if z not in by_zip)
    outside = sorted({item["zip"] for item in placed if item.get("zip") and farm_zips and item["zip"] not in farm_zips})
    values = [item["estimated_value"] for item in placed if item.get("estimated_value")]
    result = {
        "county": {"name": county, "state": state.strip().upper()},
        "property_types": types,
        "closings": len(deals),
        "matched": len(placed),
        "unmatched": missed,
        "by_zip": [{"zip": z, "closings": n} for z, n in by_zip.most_common()],
        "keep_closing": keep,
        "farm_zips_with_no_closings": missing_farm,
        "closings_outside_farm": outside,
        "farm_share": None if not placed or not farm_zips else f"{round(100.0 * sum(1 for i in placed if i.get('in_farm')) / len(placed), 1)}%",
        "sample_thin": len(placed) < 4,
        "estimated_values": values[:20],
        "rows": placed[:40],
        "notes": [
            "Closed-deal overlay needs their addresses. Farm comparison uses the county packet when farm rank already ran.",
            "Fewer than 4 closings is too thin to rewrite the market value band.",
        ],
    }
    if not farm:
        result["notes"].append("Farm rank is not in the packet yet. ZIP placement still ran.")
    return result


def _norm_addr(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").casefold()).strip()


def leads_overlay(account: Account, county: str, state: str, types: list[str], *, addresses: str = "",
                  source: str = "account") -> dict:
    farm = load_packet(county, state, types).get("farm")
    farm_zips = {row["zip"] for row in (farm or {}).get("farm") or []}
    leads: list[dict] = []
    notes = ["Leads overlay ranks their leads against the farm. A lead that already sold is not a live lead."]
    source = (source or "account").strip().casefold()
    if source == "account" and not addresses:
        offset = 0
        total = None
        while total is None or offset < total:
            page = account.records({"any_county": [county]}, limit=100, offset=offset)
            total = int(page.get("count") or 0)
            rows = page.get("records") or []
            if not rows:
                break
            for row in rows:
                leads.append({
                    "address": row.get("address"),
                    "zip": str(row.get("zip") or "")[:5] or _zip_from_address(str(row.get("address") or "")),
                    "status": row.get("status"),
                })
            offset += len(rows)
            if offset >= 2000:
                notes.append("Stopped at 2000 account records.")
                break
        notes.append("Leads came from the DataSift account Records board.")
    else:
        for address in _addresses(addresses):
            leads.append({"address": address, "zip": _zip_from_address(address), "status": None})
        notes.append("Leads came from the addresses they shared. File drop in chat is not wired yet; paste the addresses.")
    sold_index = set()
    try:
        sold = account.sold_table(county, state, filters=_sold_filters(types))
        for row in sold.get("rows") or []:
            street = str(row.get("property_address") or "")
            sold_index.add(_norm_addr(street))
    except CRMError as exc:
        notes.append(f"Sold Properties check did not load: {exc}")
    placed = []
    lost = []
    for lead in leads:
        street = str(lead.get("address") or "").split(",")[0]
        sold_flag = _norm_addr(street) in sold_index
        item = {**lead, "sold": sold_flag, "in_farm": (lead.get("zip") in farm_zips) if farm_zips and lead.get("zip") else None}
        placed.append(item)
        if sold_flag:
            lost.append(item)
    by_zip: Counter[str] = Counter(item["zip"] for item in placed if item.get("zip"))
    result = {
        "county": {"name": county, "state": state.strip().upper()},
        "property_types": types,
        "lead_count": len(placed),
        "sold_or_lost": len(lost),
        "by_zip": [{"zip": z, "leads": n, "in_farm": z in farm_zips if farm_zips else None} for z, n in by_zip.most_common(15)],
        "lost_deals": [{"address": row.get("address"), "zip": row.get("zip")} for row in lost[:20]],
        "notes": notes,
    }
    if not farm:
        result["notes"].append("Farm rank is not in the packet yet. ZIP placement still ran.")
    return result
