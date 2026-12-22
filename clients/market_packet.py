"""Shared county packet for Atlas market skills.

One packet per county, state, property type, and window. Later skills reuse
pulls already in the packet. Open API only, through datasift_account.
Buyer names never leave this module.
"""
from __future__ import annotations

import json
import math
import re
import time
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path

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
            return {**buyer_stats(legs), "opened": opened, "matched": len(rows),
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
    if not zip_code:
        packet = load_packet(name, state_code, types)
        packet["buyers"] = result
        save_packet(name, state_code, types, packet)
    return result


def demand_score(account: Account, county: str, state: str, types: list[str], *, spend_usage: bool = True,
                 detail_cap: int = DETAIL_CAP) -> dict:
    packet = load_packet(county, state, types)
    if packet.get("demand") and packet["demand"].get("zips"):
        return packet["demand"]
    counts = packet.get("counts") or property_counts(account, county, state, types)
    buyers = packet.get("buyers") or unique_buyers(
        account, county, state, types, spend_usage=spend_usage, detail_cap=detail_cap,
    )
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
    county_score = round(county_unique / float(county_inventory), 6) if county_inventory else None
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
        "unique_buyers_missing": buyers.get("unique_buyers_missing", True),
        "zips": rows,
        "neighborhoods": hoods[:20],
        "notes": [
            "Demand Score is unique investor buyers divided by property count. County-relative vs_county is that ZIP over the county score.",
            "High Demand Score is not the farm. Farm rank also needs opportunity and the value band.",
        ],
    }
    packet = load_packet(county, state, types)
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
    if packet.get("farm") and packet["farm"].get("farm"):
        return packet["farm"]
    band_data = packet.get("band") or compute_value_band(account, county, state, types)
    demand = packet.get("demand") or demand_score(
        account, county, state, types, spend_usage=spend_usage, detail_cap=detail_cap,
    )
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


def _sale_fields(row: dict) -> dict:
    year = _num(row.get("year_built") or row.get("year"))
    sqft = _num(row.get("sqft") or row.get("living_area") or row.get("living_area_sqft") or row.get("square_feet"))
    owned = _num(row.get("years_owned") or row.get("ownership_years") or row.get("yearsOwned"))
    score = _num(row.get("investor_score") or row.get("off_market_investor_score"))
    sale_amount = _num(row.get("sale_amount"))
    return {"year_built": year, "sqft": sqft, "years_owned": owned, "investor_score": score, "sale_amount": sale_amount}


def _bucket_year(year) -> str | None:
    if year is None:
        return None
    year = int(year)
    start = (year // 10) * 10
    return f"{start}-{start + 9}"


def _bucket_sqft(sqft) -> str | None:
    if sqft is None:
        return None
    sqft = int(sqft)
    start = (sqft // 250) * 250
    return f"{start}-{start + 249}"


def _bucket_owned(years) -> str | None:
    if years is None:
        return None
    years = float(years)
    if years < 2:
        return "0-1"
    if years < 7:
        return "2-6"
    if years < 15:
        return "7-14"
    return "15+"


def _avg(values: list[float]) -> float | None:
    nums = [float(v) for v in values if v is not None]
    if not nums:
        return None
    mean = sum(nums) / len(nums)
    return int(mean) if mean.is_integer() else round(mean, 1)


def buy_box(account: Account, county: str, state: str, types: list[str], *, zip_code: str = "") -> dict:
    packet = load_packet(county, state, types)
    if packet.get("buy_box") and not zip_code:
        return packet["buy_box"]
    name, state_code, _fips = resolve(account, county, state)
    filters = _sold_filters(types, zip_code=zip_code)
    table = account.sold_table(name, state_code, filters=filters)
    notes = [
        "Buy box is Sold Properties combinations, then the SiftMap remainder. Beds and baths stay out unless asked.",
        "Sold Properties is the available months, typically a month behind.",
    ]
    combos: dict[tuple, list[dict]] = defaultdict(list)
    missing_owned = 0
    investor_rows = []
    for raw in table.get("rows") or []:
        fields = _sale_fields(raw)
        investor_rows.append({**fields, "zip": str(raw.get("property_zip") or "")[:5]})
        if fields["years_owned"] is None:
            missing_owned += 1
        key = (_bucket_year(fields["year_built"]), _bucket_sqft(fields["sqft"]), _bucket_owned(fields["years_owned"]))
        if None in key:
            continue
        combos[key].append(fields)
    ranked = []
    for key, items in combos.items():
        ranked.append({
            "year_built": key[0],
            "sqft": key[1],
            "years_owned": key[2],
            "investor_sales": len(items),
            "avg_year_built": _avg([i["year_built"] for i in items]),
            "avg_sqft": _avg([i["sqft"] for i in items]),
            "avg_years_owned": _avg([i["years_owned"] for i in items]),
        })
    ranked.sort(key=lambda r: (-r["investor_sales"], str(r["year_built"]), str(r["sqft"])))
    if missing_owned:
        notes.append(f"{missing_owned} sale rows had no years owned. Those rows were left out of the combination rank.")
    top = ranked[:8]
    band = (load_packet(name, state_code, types).get("band") or {}).get("value_band") or {}
    remainder = None
    filters_used = {}
    if top:
        years = [c["avg_year_built"] for c in top if c.get("avg_year_built") is not None]
        sqfts = [c["avg_sqft"] for c in top if c.get("avg_sqft") is not None]
        owned = [c["avg_years_owned"] for c in top if c.get("avg_years_owned") is not None]
        extra = {}
        if years:
            extra["extra_year_built_min"] = int(min(years) - 5)
            extra["extra_year_built_max"] = int(max(years) + 5)
        if sqfts:
            extra["extra_sqft_min"] = int(min(sqfts) * 0.9)
            extra["extra_sqft_max"] = int(max(sqfts) * 1.1)
        if owned:
            extra["extra_years_owned_min"] = max(0, int(min(owned) - 1))
        if band.get("low") is not None:
            extra["value_type"] = "est_value"
            extra["value_min"] = band["low"]
            extra["value_max"] = band["high"]
        filters_used = extra
        try:
            remainder = _map_count(account, name, state_code, types, zip_code=zip_code, extra=extra)
        except CRMError as exc:
            notes.append(f"SiftMap remainder did not load: {exc}")
    averages = {
        "year_built": _avg([r["year_built"] for r in investor_rows]),
        "sqft": _avg([r["sqft"] for r in investor_rows]),
        "years_owned": _avg([r["years_owned"] for r in investor_rows]),
        "sale_amount": _avg([r["sale_amount"] for r in investor_rows]),
    }
    result = {
        "county": {"name": name, "state": state_code},
        "property_types": types,
        "window": table.get("scope"),
        "investor_sales": len(table.get("rows") or []),
        "averages": averages,
        "combinations": top,
        "siftmap_filters": filters_used,
        "remainder": remainder,
        "value_band": band or None,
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
