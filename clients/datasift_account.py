"""Everything the DataSift Open API lets an operator's account do, as Python functions.

This is the foundation other skills build on. API key only: no email, no password, no JWT.

    from datasift_account import Account
    account = Account()
    account.preset_count("01 Ready to Call")             # records in a saved filter preset
    account.lists(min_records=500)                       # lists with at least 500 records
    account.record_count({"any_lists": ["Probate"]})     # list and tag titles become ids
    account.create_list("Hot Lists")                     # a preview, nothing sent
    account.create_list("Hot Lists", commit=True)        # sent, then read back

Reads run. Every write takes `commit=` and returns a preview until it is True.
Anything without its own function: `account.request(path)` for a raw call, or `account.api_search` then `account.api_call` when it has to stay inside the published catalog.

To add a function: write a method on Account and put @action above it. Quinn's tool and the command
line pick it up by themselves. A write returns `self._write(...)`.

Command line:
    python clients/datasift_account.py help
    python clients/datasift_account.py preset-count preset="01 Ready to Call"
    python clients/datasift_account.py create-list title="Hot Lists" --commit

Routes: clients/datasift_catalog.json, from the published spec. The file in the repo is the copy students use.
Rules DataSift sets for a key: https://developers.datasift.ai/guides/acceptable-use
"""
from __future__ import annotations

import hashlib
import inspect
import json
import os
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from contextvars import ContextVar
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, time as clock, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Callable
from zoneinfo import ZoneInfo

if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from datasift_auth import BASE_URLS, DataSiftAuthError, get_headers
from throttle import DEFAULT_MAP_THROTTLE, DEFAULT_RATE_BUDGET, DEFAULT_THROTTLE, RateLimitError, Throttle

PORTAL_URL = "https://developers.datasift.ai/"
SIFTMAP_FILTERS = Path(__file__).resolve().parents[1] / "reference" / "siftmap-filters.md"
RECORDS_FILTERS = Path(__file__).resolve().parents[1] / "reference" / "records-filters.md"
CATALOG_FILE = Path(__file__).resolve().parent / "datasift_catalog.json"
API = "/api/internal"
FINDER = "/api/internal/market-finder"
UUID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
MAX_ROWS = 5000          # most rows one listing will page through
MAX_PER_RECORD = 20      # DataSift: more records than this belongs in a bulk job, not single calls
TITLE_FILTERS = {
    "any_tags": "tag", "all_tags": "tag", "any_lists": "list", "all_lists": "list",
    "any_phone_tags": "phone tag", "all_phone_tags": "phone tag",
    "any_property_status": "status", "any_boards": "board",
}
SYSTEM_LIST_FILTERS = {"any_system_lists", "all_system_lists"}
COLUMN_FILTERS = {"any_columns"}
# Spoken structure-type shorts → the title Records stores.
_STRUCTURE_ALIASES = {
    "sfr": "Single Family Residential",
    "single family": "Single Family Residential",
    "single-family": "Single Family Residential",
    "single_family": "Single Family Residential",
    "house": "Single Family Residential",
}

# POST routes that only read.
READ_POSTS = (
    f"{API}/filter-preset/compile/", f"{API}/property/exists/", f"{API}/upload/usage/",
    "/properties/search/", "/properties/grid/", "/properties/search-autocomplete/",
    "/properties/add-properties/quote/", "/properties/add-properties-by-query/quote/",
)
# Deletes always need a confirm code. So do these: they spend, cannot be undone, or reach people.
CONFIRM_ROUTES = re.compile(
    r"/skip-trace/$|/visual-distress/$|/owner/delete/$|/do-not-mail-ever/$|/properties/add-properties|"
    r"/property-usage/view/$|/remove-phones/$|/remove-emails/$|/bulk-complete/$|/pending-owner-update/|/global-status/"
)
# Bulk jobs: refused unless they say exactly how many records they expect to touch.
BULK_ROUTES = re.compile(r"/property/skip-trace/$|/property/visual-distress/$|/owner/delete/$")
# These cost property usage or credits. They run only through the action that checks usage first.
METERED_ROUTES = re.compile(r"^/properties/detail/|/property-usage/view/$|^/properties/add-properties(-by-query)?/$")
# One map-detail call may open this many properties with no confirm code.
# The next call starts over. Each agent.yaml can set its own number.
DEFAULT_DETAIL_OPENS_PER_PULL = 1000
# A comp run can open many neighbors by calling map_detail directly. Its allowance
# belongs to that one execution, never to another assignment on a worker thread.
class DetailAllowance:
    """Metered opens one execution may spend. Nested allowances are ceilings: a child step
    gets the smaller of its own limit and what every parent has left, and its spend counts
    against all of them, across worker threads."""

    def __init__(self, limit: int, parent: DetailAllowance | None = None, reason: str = "") -> None:
        self.limit, self.parent, self.reason = max(0, int(limit)), parent, reason
        self.used = 0
        self.estimated = 0
        self.step = ""  # the skill this allowance belongs to, when it's one step of a playbook
        self._lock = threading.Lock()

    def chain(self) -> list[DetailAllowance]:
        node, out = self, []
        while node is not None:
            out.append(node)
            node = node.parent
        return out

    def left(self) -> int:
        return min(node.limit - node.used for node in self.chain())

    def refusal(self) -> str:
        return next((node.reason for node in self.chain() if node.reason and node.limit - node.used <= 0), "")

    def take(self, n: int) -> bool:
        nodes = self.chain()
        for node in nodes:
            node._lock.acquire()
        try:
            for node in nodes:
                node.estimated += n
            if n > min(node.limit - node.used for node in nodes):
                return False
            for node in nodes:
                node.used += n
            return True
        finally:
            for node in reversed(nodes):
                node._lock.release()


_DETAIL_REMAINING: ContextVar[DetailAllowance | None] = ContextVar("detail_remaining", default=None)
# Set while work runs that nobody approved a change for (a schedule). Holds the reason.
_READ_ONLY: ContextVar[str] = ContextVar("read_only", default="")
# Counting an open is not an account change; the paid allowance above decides whether it may happen.
_USAGE_VIEW = re.compile(r"/property-usage/view/$")
OUT_OF_USAGE = (
    "This account is out of property usage for the month. It resets on the 1st. To keep going now, an account owner, super "
    "admin, or admin goes to Settings, then Credits, in DataSift and turns on Auto-use (pay with credits) and, if credits "
    "are low, Auto top-up (buy more by itself). Agents cannot turn these on."
)
# Never, from an agent. DataSift's acceptable-use page, and this project's rule that a person sends every text.
BLOCKED_ROUTES = (
    (re.compile(r"/property/(calltools|reirail|smarter_contact|smrtdialer|xencall)/$"),
     "DataSift does not allow an API key to use dialer and partner routes. Push records from the DataSift app."),
    (re.compile(r"/credits/settings/$"), "Billing settings are changed by a person in the DataSift app."),
    (re.compile(r"/sms/"), "Agents do not send texts. A person sends them from DataSift."),
)


# ── the registry ─────────────────────────────────────────────────────────────

ACTIONS: dict[str, dict] = {}


def action(name: str, area: str, help: str) -> Callable:
    """Publish an Account method as an action. Its arguments come from the method's signature."""

    def wrap(fn: Callable) -> Callable:
        params = {k: p for k, p in inspect.signature(fn).parameters.items() if k != "self"}
        ACTIONS[name] = {
            "name": name, "area": area, "help": help, "method": fn.__name__, "write": "commit" in params,
            "required": [k for k, p in params.items() if p.default is p.empty],
            "optional": [k for k, p in params.items() if p.default is not p.empty and k != "commit"],
        }
        return fn

    return wrap


def usage(name: str) -> str:
    a = ACTIONS[name]
    args = ", ".join(a["required"] + [f"{o}?" for o in a["optional"]])
    return f"{name}({args})" + (" [write]" if a["write"] else "")


def accepted(name: str, args: dict | None) -> dict:
    """Keep only the values this client action accepts. Skills pass these through."""
    spec = ACTIONS[name]
    allowed = set(spec["required"] + spec["optional"])
    return {k: v for k, v in (args or {}).items() if k in allowed and v not in (None, "")}


def menu() -> str:
    """Every action on one line per area. Used as the chat tool's description."""
    areas: dict[str, list[str]] = {}
    for name, a in ACTIONS.items():
        areas.setdefault(a["area"], []).append(usage(name))
    return "\n".join(f"{area}: " + "; ".join(items) for area, items in areas.items())


# ── small helpers ────────────────────────────────────────────────────────────

def _rows(payload: Any) -> list:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("results") or payload.get("data") or payload.get("items") or []
    return []


def _seg(value: Any) -> str:
    """One safe piece of a path."""
    text = str(value or "").strip()
    if not text or text in (".", ".."):
        raise CRMError("An id is missing.")
    return urllib.parse.quote(text, safe="")


def _obj(value: Any, name: str) -> dict:
    if isinstance(value, str):
        value = json.loads(value) if value.strip() else {}
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise CRMError(f"{name} must be a JSON object.")
    return value


def _detail_brief(detail: dict) -> dict:
    """Sale prices for a batch. The full dossier stays on a one-property open."""
    hist = detail.get("sale_history") if isinstance(detail.get("sale_history"), list) else []
    sales = []
    for leg in hist:
        if not isinstance(leg, dict):
            continue
        sales.append({k: leg.get(k) for k in ("sale_date", "sale_price", "buyer_name", "seller_name") if leg.get(k) not in (None, "")})
    return {
        "id": detail.get("id"),
        "address": detail.get("address"),
        "estimated_value": detail.get("estimatedValue") if detail.get("estimatedValue") is not None else detail.get("estimated_value"),
        "sales": sales[:12],
    }


def _detail_ids(value: Any) -> list[int]:
    """One id, a comma-separated string, or a list. Order kept, duplicates dropped."""
    if isinstance(value, (list, tuple)):
        raw = list(value)
    elif isinstance(value, str) and "," in value:
        raw = value.split(",")
    elif value in (None, ""):
        raw = []
    else:
        raw = [value]
    ids: list[int] = []
    for item in raw:
        number = _int(item)
        if not number or number < 1:
            raise CRMError("property_id is the id from map-find or map-search.")
        if number not in ids:
            ids.append(number)
    if not ids:
        raise CRMError("property_id is the id from map-find or map-search.")
    return ids


def _many(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        value = value.split(",")
    return [str(v).strip() for v in value if str(v).strip()]


def _int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _flag(value: Any) -> bool:
    return value.strip().lower() in ("1", "true", "yes") if isinstance(value, str) else bool(value)


def _fold(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().casefold()


def _titles(rows: list) -> list[dict]:
    return [{"uuid": r.get("uuid"), "title": r.get("title")} for r in rows]


_STATE_CODES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA", "colorado": "CO",
    "connecticut": "CT", "delaware": "DE", "district of columbia": "DC", "florida": "FL", "georgia": "GA",
    "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA",
    "michigan": "MI", "minnesota": "MN", "mississippi": "MS", "missouri": "MO", "montana": "MT",
    "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM",
    "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC", "south dakota": "SD",
    "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT", "virginia": "VA", "washington": "WA",
    "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
}
# SiftMap autocomplete hit type → the field holding its name. Address hits carry owners; never kept.
_PLACE_TYPES = {"zip": "zip", "municipality": "municipality", "county": "county", "neighborhood": "neighborhood"}


def state_code(state: str) -> str:
    text = re.sub(r"\s+", " ", str(state or "")).strip()
    return text.upper() if len(text) == 2 else _STATE_CODES.get(text.casefold(), "")


def resolve_place(account, place: str, state: str = "") -> dict:
    """Which state and county a ZIP, city, county or neighborhood belongs to, from SiftMap autocomplete.

    One exact match in one county is an answer. Anything else is a choice for the operator, never a guess.
    """
    name = re.sub(r"\s+", " ", str(place or "")).strip(" ,")
    if not name:
        raise CRMError("Give a ZIP, city, county or neighborhood.")
    code = state_code(state)
    if state and not code:
        raise CRMError(f"{state} is not a US state.")
    wanted = re.sub(r"\s+county$", "", name, flags=re.I).casefold()
    query = f"{name}, {code}" if code and not re.fullmatch(r"\d{5}", name) else name
    got = account._call("POST", "/properties/search-autocomplete/", body={"search": query, "limit": 25}, base="map")
    rows = got.get("data", []) if isinstance(got, dict) else got if isinstance(got, list) else []
    matches = []
    for row in rows:
        kind = row.get("searchType") if isinstance(row, dict) else None
        if kind not in _PLACE_TYPES or (code and row.get("state") != code):
            continue
        label = str(row.get(_PLACE_TYPES[kind]) or "")
        if label.casefold() != wanted:
            continue
        counties = [{"county": c.get("county_name"), "fips": str(c.get("fips") or "")}
                    for c in row.get("counties") or [] if isinstance(c, dict) and c.get("fips")]
        hit = {"type": "city" if kind == "municipality" else kind, "name": label, "state": row.get("state"),
               "counties": counties}
        if hit not in matches:
            matches.append(hit)
    out = {"place": name, "state": code or None, "matches": matches}
    if len(matches) == 1 and len(matches[0]["counties"]) == 1:
        only = matches[0]
        out["answer"] = {"type": only["type"], "state": only["state"], **only["counties"][0]}
    elif not matches:
        out["note"] = "No ZIP, city, county or neighborhood by that exact name. Ask for the spelling or the state."
    elif len(matches) > 1:
        out["note"] = "Several places match. Ask which state or type, never guess."
    else:
        out["note"] = "This place spans several counties. Ask which one, or check each record's own county."
    return out


def _finder_items(got: Any) -> list[dict]:
    if isinstance(got, list):
        return [r for r in got if isinstance(r, dict)]
    if isinstance(got, dict):
        for key in ("items", "results", "data"):
            rows = got.get(key)
            if isinstance(rows, list):
                return [r for r in rows if isinstance(r, dict)]
    return []


def _num(value: Any) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if abs(number) < 1:
        return round(number, 4)
    if abs(number) >= 1000:
        return int(round(number))
    if number.is_integer():
        return int(number)
    return round(number, 2)


def _metric_brief(metrics: dict) -> dict:
    keep = {
        "investor_transactions": "num_investor_transactions",
        "monthly_investor_transactions": "median_monthly_investor_transactions",
        "transactions": "num_transactions",
        "homes_on_market": "homes_on_market",
        "homes_sold_last_month": "number_of_homes_sold",
        "median_days_on_market": "median_days_on_market",
        "median_sale_price": "median_sale_price",
        "median_value": "median_property_value",
        "median_rent": "median_property_rental_value",
        "gross_rental_yield": "gross_rental_yield",
        "market_strength": "market_strength_score",
        "owners": "num_owners",
        "renters": "num_renters",
        "total_properties": "total_properties",
    }
    return {name: _num(metrics.get(key)) for name, key in keep.items() if _num(metrics.get(key)) is not None}


def _type_brief(row: dict) -> dict:
    metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
    brief = _metric_brief(metrics)
    brief["name"] = row.get("name")
    return brief


# Sold Properties query, proven against the live routes (the spec lists parameters: []).
# A key not in here is dropped by the server with no error, so it is not a filter.
_SOLD_TYPES = {
    "single family": "single_family_residence", "single-family": "single_family_residence",
    "sfr": "single_family_residence", "single_family_residence": "single_family_residence",
    "condo": "condo", "townhouse": "townhouse", "townhome": "townhouse",
    "mobile": "mobile_home", "mobile home": "mobile_home", "mobile_home": "mobile_home",
    "multi family": "multi_family_residential", "multifamily": "multi_family_residential",
    "multi_family_residential": "multi_family_residential",
    "land": "land_residential", "land_residential": "land_residential",
}


def finder_property_types(raw: Any = "") -> list[str]:
    """Market Finder propertyTypes[] values. Empty means the unfiltered product mix."""
    if raw in (None, "", []):
        return []
    if isinstance(raw, (list, tuple)):
        parts = [str(item).strip() for item in raw if str(item).strip()]
    else:
        parts = [part.strip() for part in re.split(r"[,+/]| and ", str(raw), flags=re.I) if part.strip()]
    out: list[str] = []
    for part in parts:
        key = _SOLD_TYPES.get(part.casefold()) or _SOLD_TYPES.get(part.casefold().replace("_", " "))
        if not key:
            raise CRMError(
                f"Market Finder has no property type '{part}'. "
                "Use sfr, condo, townhouse, mobile, multi family, or land."
            )
        if key not in out:
            out.append(key)
    return out


_SOLD_DISTRESSORS = {
    "is_absentee_owners", "is_bad_credit", "is_bankruptcy_property", "is_court_order",
    "is_criminal_felony", "is_divorce_property", "is_estate_sales", "is_eviction",
    "is_federal_lien", "is_final_judgment", "is_free_and_clear", "is_heirs_property",
    "is_high_equity", "is_hoa_lien", "is_inheritance_property", "is_judgment_liens",
    "is_lis_pendens", "is_low_income", "is_notice_of_default", "is_notice_of_foreclosure",
    "is_obituary_property", "is_oos_owners", "is_other_lien", "is_pre_probate",
    "is_probate_properties", "is_recent_deliquent", "is_senior_homeowners",
    "is_short_term_loan", "is_state_tax", "is_tired_landlord", "is_vacant_property",
    "is_zombie_property",
}
_SOLD_DISTRESSOR_ALIAS = {
    "absentee": "is_absentee_owners", "senior": "is_senior_homeowners", "senior owner": "is_senior_homeowners",
    "high equity": "is_high_equity", "tax delinquent": "is_recent_deliquent", "vacant": "is_vacant_property",
    "out of state": "is_oos_owners", "tired landlord": "is_tired_landlord", "free and clear": "is_free_and_clear",
    "heirs": "is_heirs_property", "probate": "is_probate_properties", "pre-probate": "is_pre_probate",
    "pre probate": "is_pre_probate", "divorce": "is_divorce_property", "bankruptcy": "is_bankruptcy_property",
    "lis pendens": "is_lis_pendens", "foreclosure": "is_notice_of_foreclosure", "hoa lien": "is_hoa_lien",
    "zombie": "is_zombie_property", "tax lien": "is_state_tax",
}
_SOLD_BOUNDS = (
    ("equity_min", "equity_max", "equity_percentage_est"),
    ("beds_min", "beds_max", "bedroom_count"),
    ("baths_min", "baths_max", "bath_count"),
    ("value_min", "value_max", "property_value"),
    ("year_built_min", "year_built_max", "year_built"),
    ("lot_sqft_min", "lot_sqft_max", "area_lot_sf"),
)


def _csv(value: Any) -> list[str]:
    if value is None or value == "":
        return []
    raw = value if isinstance(value, (list, tuple)) else re.split(r"[,|]", str(value))
    return [str(part).strip() for part in raw if str(part).strip()]


def _sold_number(name: str, value: Any) -> int | None:
    if value is None or value == "":
        return None
    number = _int(value)
    if number is None:
        raise CRMError(f"{name} needs a whole number.")
    return number


def _sold_type(name: str) -> str:
    key = _fold(name).replace("_", " ")
    code = _SOLD_TYPES.get(key) or _SOLD_TYPES.get(str(name).strip())
    if not code:
        raise CRMError(f"Sold Properties has no property type '{name}'. Use {sorted(set(_SOLD_TYPES.values()))}.")
    return code


def _sold_distressor(name: str) -> str:
    raw = str(name).strip()
    code = raw if raw in _SOLD_DISTRESSORS else _SOLD_DISTRESSOR_ALIAS.get(_fold(raw))
    if not code:
        raise CRMError(
            f"Sold Properties has no distressor '{name}'. Tax delinquent is is_recent_deliquent. "
            f"Tax lien is is_state_tax. Flags: {sorted(_SOLD_DISTRESSORS)}."
        )
    return code


_SOLD_FLAG_LABEL = {
    "is_absentee_owners": "Absentee",
    "is_free_and_clear": "Free and clear",
    "is_heirs_property": "Heirs",
    "is_high_equity": "High equity",
    "is_oos_owners": "Out of state",
    "is_pre_probate": "Pre-probate",
    "is_probate_properties": "Probate",
    "is_recent_deliquent": "Tax delinquent",
    "is_senior_homeowners": "Senior",
    "is_state_tax": "Tax lien",
    "is_tired_landlord": "Tired landlord",
    "is_vacant_property": "Vacant",
}


def _sold_when(value: Any) -> Any:
    if not isinstance(value, int):
        return value
    text = str(value)
    if len(text) == 8 and text[:2] in ("19", "20"):
        return f"{text[:4]}-{text[4:6]}-{text[6:]}"
    return value


def _sold_row(item: dict) -> dict:
    """One Sold Properties sale. The screen's address columns. Buyer and seller names stay off."""
    street = str(item.get("property_address") or "").strip()
    city = str(item.get("property_city") or "").strip()
    state = str(item.get("state") or "").strip()
    postal = str(item.get("property_zip") or "").strip()
    tail = " ".join(part for part in (state, postal) if part)
    city_line = ", ".join(part for part in (city, tail) if part)
    place = ", ".join(part for part in (street, city_line) if part)
    flags = item.get("distressor_data") if isinstance(item.get("distressor_data"), dict) else {}
    return {
        "address": place,
        "county": item.get("county"),
        "sale_amount": _num(item.get("sale_amount")),
        "sale_date": _sold_when(item.get("sale_date")),
        "investor_score": _num(item.get("investor_score")),
        "distressors": [_SOLD_FLAG_LABEL.get(key, key) for key, on in flags.items()
                        if on is True or (isinstance(on, dict) and on.get("is_active") is True)],
    }


def _sold_months(months: Any, available: list[str]) -> list[str]:
    wanted = _csv(months)
    if not wanted:
        return list(available)
    picked = []
    for month in wanted:
        text = month + "-01" if re.fullmatch(r"\d{4}-\d{2}", month) else month
        if text not in available:
            raise CRMError(f"{month} is not a Sold Properties month. The route has: {', '.join(available)}.")
        if text not in picked:
            picked.append(text)
    return picked


def sold_property_query(
    *,
    fips: str,
    dates: list[str],
    months: Any = "",
    zips: Any = "",
    neighborhoods: Any = "",
    property_types: Any = "",
    exclude_property_types: Any = "",
    distressors: Any = "",
    equity_min: Any = None,
    equity_max: Any = None,
    beds_min: Any = None,
    beds_max: Any = None,
    baths_min: Any = None,
    baths_max: Any = None,
    value_min: Any = None,
    value_max: Any = None,
    year_built_min: Any = None,
    year_built_max: Any = None,
    lot_sqft_min: Any = None,
    lot_sqft_max: Any = None,
    in_my_records: Any = None,
) -> dict:
    """Query pairs for the Sold Properties routes. Raises on a filter the server would ignore."""
    chosen = _sold_months(months, dates)
    code = str(fips)
    pairs: list[tuple] = [("product_type", "INVESTOR"), ("states", code[:2])]
    applied: dict[str, Any] = {
        "product_type": "INVESTOR",
        "states": code[:2],
        "dates": chosen,
    }
    if len(code) > 2:
        pairs.append(("counties", code))
        applied["counties"] = code
    pairs += [("dates", month) for month in chosen]
    zip_codes = _csv(zips)
    for code in zip_codes:
        if not re.fullmatch(r"\d{5}", code):
            raise CRMError(f"Sold Properties zip_codes takes a 5-digit zip, not '{code}'.")
    if zip_codes:
        pairs += [("zip_codes", code) for code in zip_codes]
        applied["zip_codes"] = zip_codes
    hoods = _csv(neighborhoods)
    if hoods:
        pairs += [("neighborhoods", name) for name in hoods]
        applied["neighborhoods"] = hoods
    if _flag(in_my_records):
        pairs.append(("is_in_my_records", "true"))
        applied["is_in_my_records"] = True
    advanced: dict[str, Any] = {}
    include = [_sold_type(name) for name in _csv(property_types)]
    exclude = [_sold_type(name) for name in _csv(exclude_property_types)]
    if include:
        advanced["property_type_group_include"] = include
    if exclude:
        advanced["property_type_group_exclude"] = exclude
    flags = []
    for name in _csv(distressors):
        code = _sold_distressor(name)
        if code not in flags:
            flags.append(code)
            advanced[code] = True
    bounds = {
        "equity_min": equity_min, "equity_max": equity_max, "beds_min": beds_min, "beds_max": beds_max,
        "baths_min": baths_min, "baths_max": baths_max, "value_min": value_min, "value_max": value_max,
        "year_built_min": year_built_min, "year_built_max": year_built_max,
        "lot_sqft_min": lot_sqft_min, "lot_sqft_max": lot_sqft_max,
    }
    for low_name, high_name, field in _SOLD_BOUNDS:
        low, high = _sold_number(low_name, bounds[low_name]), _sold_number(high_name, bounds[high_name])
        if low is not None and high is not None and low > high:
            raise CRMError(f"{low_name} is above {high_name}.")
        if low is not None:
            advanced[f"{field}_min"] = low
        if high is not None:
            advanced[f"{field}_max"] = high
    if advanced:
        pairs.append(("applyAllFilters", "true"))
        pairs.append(("advanced", json.dumps(advanced, separators=(",", ":"))))
        applied["applyAllFilters"] = True
        applied["advanced"] = advanced
    notes = [
        "states is the 2-digit state FIPS, not the postal abbreviation. counties is the county FIPS.",
        "dates repeat. zip_codes repeat and are OR. neighborhoods repeat and are OR.",
        "Distressor flags are OR. Equity, beds, baths, value, year built, lot, and property type AND with those.",
        "advanced filters the sales total only with applyAllFilters=true. Investor score is a result band, not a request filter.",
    ]
    return {"pairs": pairs, "applied": applied, "notes": notes}


def _place_row(row: dict, names: dict | None = None, *, full: bool = False) -> dict:
    fields = row.get("property_fields") if isinstance(row.get("property_fields"), dict) else {}
    code = str(fields.get("code") or fields.get("zip") or "")
    name = (fields.get("name") or fields.get("zip") or (names or {}).get(code)
            or fields.get("neighborhood") or code)
    metrics = row.get("metrics") if isinstance(row.get("metrics"), dict) else {}
    brief = _metric_brief(metrics)
    if full:
        # Every Market Finder column for analysis; the friendly names above win.
        renamed = {"num_investor_transactions", "median_monthly_investor_transactions", "num_transactions",
                   "homes_on_market", "number_of_homes_sold", "median_days_on_market", "median_sale_price",
                   "median_property_value", "median_property_rental_value", "gross_rental_yield",
                   "market_strength_score", "num_owners", "num_renters", "total_properties"}
        brief.update({k: _num(v) for k, v in metrics.items() if k not in renamed and _num(v) is not None})
        brief["code"] = code
    brief["name"] = name
    return brief


# Board → columns. The board list does not include columns, and walking every
# board behind the human throttle is ~8s. One unpaced pass, reused for a minute.
_CATALOG_TTL = 60.0
_catalog_lock = threading.Lock()
_catalog: dict[str, Any] = {"ts": 0.0, "boards": None}


def _clear_column_catalog() -> None:
    with _catalog_lock:
        _catalog["boards"] = None
        _catalog["ts"] = 0.0


def _card_brief(row: dict) -> dict:
    """What a voice answer needs. The raw card drags the whole property blob."""
    prop = row.get("prop") if isinstance(row.get("prop"), dict) else {}
    brief = _record(prop)
    if not prop.get("uuid"):
        brief["uuid"] = row.get("prop_uuid") or (row.get("prop") if isinstance(row.get("prop"), str) else brief["uuid"])
    brief["card"] = row.get("uuid")
    brief["entered"] = row.get("created")
    brief["updated"] = row.get("updated")
    return brief


def _record(row: dict) -> dict:
    address, owner = row.get("address"), row.get("owner") or {}
    location = {}
    if isinstance(address, dict):
        # Use the property's structured location, never the owner's mailing address.
        location = {key: address.get(key) for key in ("street", "city", "county", "state")}
        location["zip"] = address.get("zip5") or address.get("postal_code")
        unit = address.get("unit") or address.get("address_2")
        if unit:
            location["unit"] = unit
        # Comma-separated so text matching can still tell the street from the city.
        tail = " ".join(str(v) for v in (location["state"], address.get("postal_code") or location["zip"]) if v)
        parts = (location["street"], f"Unit {unit}" if unit else "", location["city"], tail)
        address = ", ".join(str(v) for v in parts if v) if location["street"] else ""
    name = " ".join(str(owner.get(k)) for k in ("first_name", "last_name") if owner.get(k)) if isinstance(owner, dict) else ""
    out = {
        "uuid": row.get("uuid") or row.get("id"), "address": address or row.get("full_address"),
        "owner": name or (owner.get("company") if isinstance(owner, dict) else None), "status": row.get("status"),
        **location,
    }
    for key in ("lists", "tags", "assigned_to", "hotness"):
        if row.get(key):
            out[key] = row[key]
    return out


def _end_of_day(timezone: str) -> str:
    zone = ZoneInfo(timezone)
    return datetime.combine(datetime.now(zone).date(), clock(23, 59, 59), zone).isoformat()


# Shorthand operators (and models) invent → real list / tag filters.
_FILTER_ALIASES = {
    "absentee": ("any_system_lists", "Absentee Owners"),
    "absentee_owner": ("any_system_lists", "Absentee Owners"),
    "absentee_owners": ("any_system_lists", "Absentee Owners"),
    "owner_occupied": ("any_system_lists", "Owner Occupied"),
    "free_and_clear": ("any_system_lists", "Free & Clear"),
    "free_clear": ("any_system_lists", "Free & Clear"),
    "senior": ("any_system_lists", "Senior Homeowners"),
    "senior_owner": ("any_system_lists", "Senior Homeowners"),
    "senior_homeowners": ("any_system_lists", "Senior Homeowners"),
}


def _must(filters: Any) -> dict:
    """The conditions inside a filter, whether it came as {"must": {...}} or just {...}."""
    filters = _obj(filters, "filters")
    inner = filters.get("must")
    raw = _obj(inner, "must") if inner is not None else {k: v for k, v in filters.items() if k != "account"}
    out: dict = {}
    for key, value in raw.items():
        alias = _FILTER_ALIASES.get(_fold(key).replace(" ", "_"))
        if alias and value not in (False, None, "", 0, "0", "false", "False"):
            list_key, title = alias
            existing = out.get(list_key) or []
            if not isinstance(existing, list):
                existing = [existing]
            if title not in existing:
                existing.append(title)
            out[list_key] = existing
            continue
        out[key] = value
    return out


_MAP_TYPES = {
    "sfr": "type_single_family",
    "single family": "type_single_family",
    "single-family": "type_single_family",
    "single_family": "type_single_family",
    "house": "type_single_family",
    "multi": "type_multi_family",
    "multifamily": "type_multi_family",
    "multi family": "type_multi_family",
    "multi-family": "type_multi_family",
    "2-4": "type_multi_family",
    "townhouse": "type_townhouse",
    "townhome": "type_townhouse",
    "condo": "type_condo",
    "condominium": "type_condo",
    "mobile": "type_mobile_home",
    "mobile home": "type_mobile_home",
    "manufactured": "type_mobile_home",
    "land": "type_land",
    "vacant land": "type_land",
    "warehouse": "type_warehouse",
}
_MAP_INVESTOR = {
    "flip": "flip",
    "flipper": "flip",
    "flipping": "flip",
    "flips": "flip",
    "rental": "rental",
    "rentals": "rental",
    "wholesale": "wholesale",
    "wholesaler": "wholesale",
    "wholetail": "wholetail",
}
# Spoken distress → distressor code. Absentee is the owner toggle, not this list.
_MAP_DISTRESS = {
    "senior": "is_senior_homeowners",
    "senior owner": "is_senior_homeowners",
    "senior owners": "is_senior_homeowners",
    "seniors": "is_senior_homeowners",
    "vacant": "is_vacant_property",
    "probate": "is_probate_properties",
    "preprobate": "is_pre_probate",
    "pre-probate": "is_pre_probate",
    "pre probate": "is_pre_probate",
    "tired landlord": "is_tired_landlord",
    "free and clear": "is_free_and_clear",
    "free & clear": "is_free_and_clear",
    "high equity": "is_high_equity",
    "lis pendens": "is_lis_pendens",
    "divorce": "is_divorce_property",
    "bankruptcy": "is_bankruptcy_property",
    "tax lien": "is_state_tax",
    "inheritance": "is_inheritance_property",
    "heirs": "is_heirs_property",
    "zombie": "is_zombie_property",
    "out of state": "is_oos_owners",
    "out-of-state": "is_oos_owners",
}
# Top-level / filter keys the model may invent. Stripped after translation.
_MAP_FRIENDLY = frozenset({
    "zip", "zips", "county", "state", "city", "absentee", "senior", "vacant",
    "probate", "flip", "investor", "investor_type", "sold_within_months",
    "sold_within_days", "property_type", "property_types", "distressors",
    "ask",
})


def _truthy(value: Any) -> bool:
    return value not in (False, None, "", 0, "0", "false", "False", "no", "No")


def _hood_typed(value: Any) -> list[str]:
    """Neighborhood names the operator said. A comma can be part of the name, so it does not split."""
    if value is None or value == "":
        return []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
    return [part.strip() for part in text.replace(";", "\n").split("\n") if part.strip()]


def neighborhood_matches(typed: str, names: list[str]) -> list[str]:
    """Autocomplete against one county's neighborhood list.

    The list is GET /api/internal/market-finder/counties/neighborhoods/?fips=.
    Those names are the Sold Properties neighborhood strings.
    """
    needle = _fold(typed)
    bare = needle.split(",")[0].strip()
    if not needle:
        return []
    exact = [name for name in names if _fold(name) == needle or _fold(name) == bare]
    if exact:
        return exact[:1]
    starts = [name for name in names if _fold(name).startswith(needle) or (bare and _fold(name).startswith(bare))]
    if starts:
        return starts
    return [name for name in names if needle in _fold(name) or (bare and bare in _fold(name))]


def _csv_codes(existing: Any, extra: list[str]) -> str:
    have = [p.strip() for p in str(existing or "").split(",") if p.strip()]
    for code in extra:
        if code not in have:
            have.append(code)
    return ",".join(have)


def normalize_map_query(query: dict) -> dict:
    """Turn spoken shortcuts into a real SiftMap search body.

    Unknown official keys are left for SiftMap (it ignores misspellings).
    Friendly keys are removed so they cannot silently widen the search.
    """
    query = dict(query or {})
    ask = query.pop("ask", None)
    if isinstance(ask, dict):
        query = {**ask, **query}
    filters = dict(query.get("filters") or {})
    for key in list(filters):
        if key in _MAP_FRIENDLY or key in ("zip", "county", "state", "city"):
            query.setdefault(key, filters.pop(key))
    addresses = list(query.get("addresses") or [])
    state = str(query.get("state") or "").strip()
    county = str(query.get("county") or "").strip()
    city = str(query.get("city") or "").strip()
    zips = query.get("zips") or query.get("zip") or []
    if isinstance(zips, str):
        zips = [p.strip() for p in zips.replace(";", ",").split(",") if p.strip()]
    elif not isinstance(zips, list):
        zips = [str(zips)] if zips else []
    zip_digits = [re.sub(r"\D", "", str(z))[:5] for z in zips]
    zip_digits = [z for z in zip_digits if len(z) == 5]
    if not addresses:
        if county:
            row = {"type": "county", "search": county.removesuffix(" County").strip()}
            if state:
                row["state"] = state
            addresses.append(row)
            if zip_digits:
                # Zip narrows the county. Two address rows would OR them together.
                filters["zip_codes"] = json.dumps([f"{z}, {state}" if state else z for z in zip_digits])
                filters["zip_codes_mode"] = "include"
        elif city and state:
            addresses.append({"type": "city", "search": city, "state": state})
        elif zip_digits and not state:
            for z in zip_digits:
                addresses.append({"type": "zip", "search": z})
        elif state and not zip_digits:
            addresses.append({"type": "state", "search": state})
        else:
            for z in zip_digits:
                addresses.append({"type": "zip", "search": z})

    if _truthy(query.get("absentee")) or _truthy(filters.pop("absentee", None)):
        filters["extra_owner_absentee"] = True
    distress: list[str] = []
    for key in ("senior", "vacant", "probate"):
        if _truthy(query.get(key)):
            distress.append(_MAP_DISTRESS[key])
    named = query.get("distressors") or []
    if isinstance(named, str):
        named = [p.strip() for p in named.split(",") if p.strip()]
    for item in named:
        code = _MAP_DISTRESS.get(_fold(item)) or (item if str(item).startswith("is_") else None)
        if code:
            distress.append(code)
    if distress:
        filters["distressors_method"] = filters.get("distressors_method") or "custom"
        filters["distressors_include"] = _csv_codes(filters.get("distressors_include"), distress)
        filters["distressors_include_min_match"] = int(
            filters.get("distressors_include_min_match") or len(set(distress))
        )
    investor = query.get("investor_type") or query.get("investor") or query.get("flip")
    if investor is True or _fold(investor) in _MAP_INVESTOR:
        kind = "flip" if investor is True else _MAP_INVESTOR[_fold(investor)]
        have = filters.get("extra_last_sale_investor_transaction_type") or []
        if isinstance(have, str):
            have = [have]
        if kind not in have:
            have.append(kind)
        filters["extra_last_sale_investor_transaction_type"] = have
    months = query.get("sold_within_months")
    days = query.get("sold_within_days")
    if months or days:
        span = int(days or 0) or int(float(months) * 30)
        start = (datetime.now(timezone.utc).date() - timedelta(days=span)).isoformat()
        filters.setdefault("extra_last_sale_date_min", start)
    types = query.get("property_types") or query.get("property_type") or []
    if isinstance(types, str):
        types = [p.strip() for p in types.split(",") if p.strip()]
    for item in types:
        flag = _MAP_TYPES.get(_fold(item))
        if flag:
            filters[flag] = True
    # Drop leftover friendly keys if they were nested only in filters.
    for key in list(filters):
        if key in _MAP_FRIENDLY:
            filters.pop(key, None)
    # Official keys such as in_my_account_mode and beds_min belong in filters.
    for key, value in query.items():
        if key in ("addresses", "polygon", "filters") or key in _MAP_FRIENDLY:
            continue
        if key not in filters and value not in (None, ""):
            filters[key] = value
    out: dict = {}
    if addresses:
        out["addresses"] = addresses
    if query.get("polygon"):
        out["polygon"] = query["polygon"]
    if filters:
        out["filters"] = filters
    return out


def _filter_warning(filters: Any) -> dict:
    """SiftMap ignores a key it does not know, which quietly matches more properties."""
    if not isinstance(filters, dict) or not SIFTMAP_FILTERS.is_file():
        return {}
    known = set(re.findall(r"`([a-z_]+)`", SIFTMAP_FILTERS.read_text(encoding="utf-8")))
    odd = sorted(k for k in filters if k not in known)
    return {"warning": f"DataSift's filter list does not have {odd}. A key it does not know is ignored, so this may match too much."} if odd else {}


def _confirm_code(plan: dict) -> str:
    raw = json.dumps([plan.get("method"), plan.get("path"), plan.get("body"), plan.get("price")], sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:6]


@lru_cache(maxsize=1)
def catalog() -> list[dict]:
    return json.loads(CATALOG_FILE.read_text(encoding="utf-8"))


def find_operation(method: str, path: str) -> dict | None:
    """The published operation for this call, or None. A plain path wins over one with a placeholder."""
    hits = []
    for op in catalog():
        pattern = "/".join("[^/?#]+" if part.startswith("{") else re.escape(part) for part in op["path"].split("/"))
        if op["method"] == method and re.fullmatch(pattern, path):
            hits.append(op)
    return min(hits, key=lambda op: op["path"].count("{")) if hits else None


def risk(method: str, path: str, body: Any = None) -> str:
    """read, write, or confirm. Raises for a route an agent may not use."""
    if method == "GET":
        return "read"
    for pattern, why in BLOCKED_ROUTES:
        if pattern.search(path):
            raise CRMError(why)
    if path in READ_POSTS:
        return "read"
    sent = body if isinstance(body, dict) else {}
    if BULK_ROUTES.search(path):
        if sent.get("dry_run") is True:
            return "read"
        query = sent.get("query")
        if sent.get("select_all") or not isinstance(query, dict) or not query.get("must"):
            raise CRMError("Refused: this would act on the whole account. Name the records in query.must.")
        if _int(sent.get("expected_count")) is None:
            raise CRMError("Refused: send expected_count, the number of records a dry_run returned.")
    if method == "DELETE" or CONFIRM_ROUTES.search(path):
        return "confirm"
    if path.startswith("/filters/") and sent.get("auto_add_enabled"):
        return "confirm"  # keeps adding records, and spending usage, on its own
    if re.search(r"<(user|role)>", str(sent.get("message") or "")):
        return "confirm"  # emails the people tagged
    return "write"


# ── request bodies ───────────────────────────────────────────────────────────

def property_body(
    *, street: str, city: str, state: str, postal_code: str, first_name: str = "", last_name: str = "",
    company: str = "", lists: str = "", tags: str = "",
) -> dict:
    """One record for POST /api/internal/property/. The owner's mailing address starts as the property's."""
    address = {"street": street, "city": city, "state": state, "postal_code": str(postal_code)}
    owner: dict[str, Any] = {"address": dict(address)}
    for key, value in (("first_name", first_name), ("last_name", last_name), ("company", company)):
        if str(value or "").strip():
            owner[key] = str(value).strip()
    body: dict[str, Any] = {"address": address, "owner": owner}
    if lists:
        body["lists"] = lists
    if tags:
        body["tags"] = tags
    return body


FIELD_TYPES = (
    "text", "text_input", "url", "boolean", "number", "phone", "money", "date", "select", "multiselect",
)
SEQUENCE_TRIGGERS = {
    "property.status.updated": "Property Status Change",
    "property.assigned": "Property Assignee Change",
    "property.tags.added": "Property Tags Added",
    "property.tags.removed": "Property Tags Removed",
    "property.lists.added": "Property Lists Added",
    "property.lists.removed": "Property Lists Removed",
    "task.created": "Task Created",
    "task.completed": "Task Completed",
    "card.created": "SiftLine Card Created",
    "card.moved": "SiftLine Card Moved",
}
# Live-proven on the Open API key. Not in the published catalog.
CAPTURED_ROUTES = re.compile(
    r"^/api/internal/(?:"
    r"custom-status(?:/[^/]+)?/|"
    r"properties/status/|"
    r"status/|"
    r"sequence(?:-folder)?(?:/[^/]+)?/|"
    r"siftline/board/[^/]+/column(?:/[^/]+)?/"
    r")$"
)


def custom_field_body(
    *, label: str, field_type: str, group_id: int | str | None = None, options: list[str] | None = None,
    placeholder: str = "", required: bool = False, position: int | None = None,
) -> dict:
    kind = str(field_type or "").strip()
    if kind not in FIELD_TYPES:
        raise CRMError(f"Unknown field type '{field_type}'. Use one of: {', '.join(FIELD_TYPES)}")
    body: dict = {
        "entity_type": "property", "label": label, "field_type": kind,
        "required": bool(required), "is_active": True,
    }
    if group_id is not None:
        body["group_id"] = group_id
    if placeholder:
        body["placeholder"] = placeholder
    if position is not None:
        body["position"] = int(position)
    if options:
        body["options"] = [{"label": option} for option in options]
    return body


def filter_preset_body(*, folder: str, title: str, must: dict, quick_filter: bool = False) -> dict:
    return {"title": title, "folder": folder, "quick_filter": quick_filter, "filters": {"must": must}, "type": "properties"}


def map_filter_body(*, name: str, filter_data: dict, description: str = "", auto_add: bool = False) -> dict:
    return {
        "name": name, "description": description, "auto_add_enabled": auto_add, "replace_owners_enabled": False,
        "lists": [], "tags": [], "filter_data": filter_data,
    }


# ── the account ──────────────────────────────────────────────────────────────

class CRMError(RuntimeError):
    pass


class WriteUncertain(CRMError):
    """A write timed out or failed ambiguously. DataSift may have applied it: check before retrying."""

    uncertain = True


class StaleApproval(CRMError):
    """The write no longer resolves to the change the operator approved. Nothing was sent."""


class ReadOnly(CRMError):
    """This run may only read. The change was refused before it left the process."""


def _hold_read_only(method: str, path: str, body: Any = None, *, as_get: bool = False) -> None:
    why = _READ_ONLY.get()
    if why and not as_get and not _USAGE_VIEW.search(path) and risk(method, path, body) != "read":
        raise ReadOnly(f"Nothing was changed: {why}.")


_SEQUENCE_ROUTE = re.compile(r"/sequence(?:/[^/?]*)?/?(?:\?.*)?$")


def _on(value: Any) -> bool:
    return value is True or value == 1 or str(value).strip().lower() in ("1", "true", "yes", "on")


def _hold_sequence_off(method: str, path: str, body: Any) -> None:
    """A sequence acts on records by itself, so switching one on is always its own approved change."""
    if not _SEQUENCE_ROUTE.search(path) or not isinstance(body, dict) or not _on(body.get("is_active")):
        return
    if method == "POST":
        raise CRMError("A new sequence is saved switched off. Create it, then preview turning it on as its own change.")
    if set(body) != {"is_active"}:
        raise CRMError("Turning a sequence on is its own change. Save the other edits first, then preview "
                       "is_active true by itself so the operator sees what will run.")


# Digests of the write plans the operator approved. While set, a commit whose resolved
# method, path, body or price is not in this set is refused before it leaves the process.
_APPROVED_PLANS: ContextVar[frozenset | None] = ContextVar("approved_plans", default=None)


def plan_digest(plan: dict) -> str:
    """What an approval covers: the exact request, its price, and what it acts on when that was shown."""
    material = [plan.get("method"), plan.get("path"), plan.get("body"), plan.get("price")]
    if plan.get("acts_on") is not None:
        material.append(plan["acts_on"])
    raw = json.dumps(material, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def write_plans(data: Any) -> list[dict]:
    """Every write plan (method + path + risk) inside a preview result, in order."""
    found: list[dict] = []

    def walk(node: Any) -> None:
        if isinstance(node, dict):
            if node.get("method") and node.get("path") and "risk" in node:
                found.append({k: node.get(k) for k in ("method", "path", "body", "price", "risk")}
                             | ({"acts_on": node["acts_on"]} if node.get("acts_on") is not None else {}))
                return
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    return found


class Account:
    """One DataSift account. Other scripts construct this and call its methods."""

    @staticmethod
    @contextmanager
    def detail_budget(limit: int, reason: str = ""):
        """Yields the allowance, so callers can report estimated and actual opens."""
        allowance = DetailAllowance(limit, _DETAIL_REMAINING.get(), reason)
        token = _DETAIL_REMAINING.set(allowance)
        try:
            yield allowance
        finally:
            _DETAIL_REMAINING.reset(token)

    @staticmethod
    def detail_allowance() -> DetailAllowance | None:
        return _DETAIL_REMAINING.get()

    @staticmethod
    @contextmanager
    def read_only(reason: str):
        """Refuse every account change inside this block, whichever method sends it."""
        token = _READ_ONLY.set(reason)
        try:
            yield
        finally:
            _READ_ONLY.reset(token)

    @staticmethod
    @contextmanager
    def approved_plans(digests):
        token = _APPROVED_PLANS.set(frozenset(digests))
        try:
            yield
        finally:
            _APPROVED_PLANS.reset(token)

    def __init__(self, throttle: Throttle | None = None) -> None:
        self._base = BASE_URLS["api"]
        self._already_fetched: set[int] = set()
        self._throttle = throttle if throttle is not None else DEFAULT_THROTTLE
        self._map_throttle = throttle if throttle is not None else DEFAULT_MAP_THROTTLE
        self._cache: dict[str, list] = {}
        self._cf_schema_cache: list[dict] | None = None
        self._cf_option_lookup: dict | None = None

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict | None = None,
        params: dict | list[tuple] | None = None,
        method_override: str | None = None,
        timeout: float = 20.0,
        pace: bool = True,
    ) -> Any:
        """One HTTP call on the CRM base. Named methods and _call sit on this."""
        _hold_read_only(method, path, body, as_get=method_override == "GET")
        if pace:
            self._throttle.wait()
            try:
                DEFAULT_RATE_BUDGET.record("api")
            except RateLimitError as e:
                raise CRMError(str(e)) from e

        url = self._base + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)

        content_type = "application/json" if body is not None else None
        headers = get_headers(content_type=content_type, method_override=method_override)
        data = json.dumps(body).encode() if body is not None else None

        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            body_txt = e.read().decode("utf-8", "replace")[:400]
            if e.code == 401:
                raise DataSiftAuthError(f"DataSift rejected the API key on {method} {path}. {body_txt}") from e
            raise CRMError(f"HTTP {e.code} on {method} {path}: {body_txt}") from e
        except urllib.error.URLError as e:
            raise CRMError(f"Network error on {method} {path}: {e}") from e

    # plumbing

    def _call(self, method: str, path: str, *, body: Any = None, params: dict | list[tuple] | None = None,
              base: str = "api", as_get: bool = False, pace: bool = True) -> Any:
        """One request. Waits out a rate limit. Retries a server error only on a read."""
        read = method == "GET" or as_get or path in READ_POSTS
        for attempt in range(4):
            try:
                if base == "map":
                    return self._map(path, method=method, body=body, params=params)
                return self.request(path, method=method, body=body, params=params,
                                    method_override="GET" if as_get else None, timeout=60, pace=pace)
            except CRMError as e:
                text = str(e)
                if "HTTP 402" in text:
                    raise CRMError(f"{OUT_OF_USAGE} ({text})") from e
                if "hourly budget reached" in text:
                    raise
                wait = re.search(r"available in (\d+)", text)
                if "HTTP 429" in text and attempt < 3 and int(wait.group(1) if wait else 5) <= 60:
                    time.sleep(int(wait.group(1)) + 1 if wait else 5)
                elif read and re.search(r"HTTP 50[234]", text) and attempt < 2:
                    time.sleep(2 ** attempt)
                elif not read and ("Network error" in text or "HTTP 5" in text):
                    raise WriteUncertain(f"{text} It may have gone through. Check DataSift before trying again.") from e
                else:
                    raise
            except OSError as e:
                if read:
                    raise CRMError(f"Network error on {method} {path}: {e}.") from e
                raise WriteUncertain(f"Network error on {method} {path}: {e}. It may have gone through. "
                                     "Check DataSift before trying again.") from e
        raise CRMError(f"Gave up on {method} {path}")

    def _get(self, path: str, params: dict | None = None, *, pace: bool = True) -> Any:
        return self._call("GET", path, params=params, pace=pace)

    def _map(self, path: str, *, method: str = "GET", body: dict | None = None, params: dict | list[tuple] | None = None) -> Any:
        _hold_read_only(method, path, body)
        self._map_throttle.wait()
        try:
            DEFAULT_RATE_BUDGET.record("map")
        except RateLimitError as e:
            raise CRMError(str(e)) from e
        url = BASE_URLS["map"] + path
        if params:
            url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
        headers = get_headers(content_type="application/json" if body is not None else None)
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                raw = resp.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:400]
            if e.code == 401:
                raise DataSiftAuthError(f"DataSift rejected the API key on {method} {path}. {text}") from e
            raise CRMError(f"HTTP {e.code} on {method} {path}: {text}") from e

    def _all(self, path: str, params: dict | None = None, cap: int = MAX_ROWS, *, strict=False) -> list[dict]:
        """Every row of a paged listing. Exhaustive reads must prove they got the last page."""
        rows: list[dict] = []
        expected = None
        while len(rows) < cap:
            limit = min(200, cap - len(rows))
            payload = self._get(path, {**(params or {}), "limit": limit, "offset": len(rows)})
            page = _rows(payload)
            total = payload.get("count") if isinstance(payload, dict) else None
            if strict:
                if not isinstance(page, list) or not all(isinstance(r, dict) for r in page):
                    raise CRMError("The catalog did not return a list.")
                if isinstance(payload, list) and len(page) < limit:
                    total = len(page)
                if (type(total) is not int or not len(rows) + len(page) <= total <= cap
                        or not page and len(rows) < total or expected is not None and total != expected):
                    raise CRMError("The catalog is incomplete or changed while reading it.")
                expected = total
            rows.extend(page)
            if not page or total is None or len(rows) >= total:
                break
        return rows[:cap]

    def _write(self, method: str, path: str, body: Any = None, *, commit: bool, base: str = "api",
               floor: str = "", **context: Any) -> dict:
        """The one way a write leaves this file. A preview until commit, then read back."""
        _hold_sequence_off(method, path, body)
        level = floor or risk(method, path, body)
        shown = (BASE_URLS["map"] if base == "map" else "") + path
        plan = {"commit": False, "risk": level, "method": method, "path": shown, "body": body, **context}
        if not commit:
            return plan
        _hold_read_only(method, path, body)
        approved = _APPROVED_PLANS.get()
        if approved is not None and plan_digest(plan) not in approved:
            raise StaleApproval(f"{method} {shown} is not the change that was approved (the name may now point "
                                "to a different item, or its details changed). Nothing was sent. Preview it again.")
        result = self._call(method, path, body=body, base=base)
        self._cache.clear()
        _clear_column_catalog()
        return {"commit": True, "method": method, "path": shown, **context, "result": result,
                **self._read_back(method, path, result, base)}

    def _read_back(self, method: str, path: str, result: Any, base: str) -> dict:
        """What DataSift now holds. A failed read here never looks like a failed write."""
        target = None
        record = re.match(rf"{API}/property/([0-9a-f-]{{36}})/[^/]+/$", path)
        if record and method == "POST":
            target = f"{API}/property/{record.group(1)}/"
        elif method in ("PATCH", "PUT"):
            target = path
        elif method == "POST" and isinstance(result, dict):
            key = result.get("uuid") or result.get("id")
            target = f"{path}{key}/" if key else None
        if method == "DELETE" or not target or not (find_operation("GET", target) or CAPTURED_ROUTES.fullmatch(target)):
            return {}
        try:
            now = self._call("GET", target, base=base)
            return {"read_back": _record(now) if record else now}
        except (CRMError, DataSiftAuthError) as e:
            return {"read_back_failed": f"The write was accepted, but reading it back failed: {e}"}

    # names → ids

    def _index(self, kind: str) -> list[dict]:
        paths = {
            "list": "/list/", "list folder": "/list-folder/", "tag": "/tag/", "tag folder": "/tag-folder/",
            "phone tag": "/phone/tag/", "filter preset": "/filter-preset/", "filter folder": "/filter-preset-folder/",
            "board": "/siftline/board/", "task group": "/task-group/", "task preset": "/task-preset/",
            "status": "/global-status/", "property status": "/custom-status/", "system list": "/system-list/",
            "sequence": "/sequence/", "sequence folder": "/sequence-folder/",
        }
        if kind not in self._cache:
            self._cache[kind] = self._all(API + paths[kind])
        return self._cache[kind]

    def resolve(self, kind: str, name: str, *, exact: bool = False) -> str:
        """A uuid for a title. Refuses to guess between two.

        Lists also search system lists (Absentee Owners, Free & Clear, …).
        A unique title substring counts (Absentee → Absentee Owners) unless `exact=True`.
        When a title exists on both a user list and a system list, prefer the **user**
        list uuid — property filters (`any_lists`) only match those.
        """
        name = str(name or "").strip()
        if UUID.match(name):
            return name
        user_rows = list(self._index(kind))
        system_rows: list[dict] = []
        if kind == "list":
            try:
                system_rows = list(self._all(API + "/system-list/"))
            except CRMError:
                system_rows = []
        # User lists first: any_lists filters use those uuids, not system-list uuids.
        rows = list({r.get("uuid"): r for r in user_rows + system_rows if r.get("uuid")}.values())
        user_ids = {r.get("uuid") for r in user_rows if r.get("uuid")}
        needle = _fold(name)

        def _pick(cands: list[dict]) -> str | None:
            hits = list({r.get("uuid"): r for r in cands if r.get("uuid")}.values())
            if len(hits) == 1:
                return hits[0]["uuid"]
            if len(hits) > 1 and user_ids:
                user_hits = [h for h in hits if h.get("uuid") in user_ids]
                if len(user_hits) == 1:
                    return user_hits[0]["uuid"]
            if hits:
                raise CRMError(f"{len(hits)} {kind}s are titled '{name}'. Use the uuid: {_titles(hits[:10])}")
            return None

        exact_hits = [r for r in rows if r.get("title") == name] or [r for r in rows if _fold(r.get("title")) == needle]
        if kind == "status" and not exact_hits:
            exact_hits = [r for r in rows if any(_fold(label) == needle for label in (r.get("statuses") or []) if label)]
        got = _pick(exact_hits)
        if got:
            return got
        if exact:
            raise CRMError(f"No {kind} titled '{name}'.")
        near = [
            r for r in rows
            if needle and (
                needle in _fold(r.get("title")) or _fold(r.get("title")) in needle
            )
        ]
        got = _pick(near)
        if got:
            return got
        raise CRMError(f"No {kind} titled '{name}'.")

    def resolve_system_list(self, name: str) -> str:
        """A system-list uuid. Records filters use any_system_lists, not any_lists."""
        return self.resolve("system list", name)

    def resolve_record(self, record: str) -> str:
        """A record uuid for an address already in the account."""
        record = str(record or "").strip()
        if UUID.match(record):
            return record
        hits = [r for r in self._autocomplete(record) if isinstance(r, dict)]
        if len(hits) == 1 and hits[0].get("uuid"):
            return hits[0]["uuid"]
        if hits:
            raise CRMError(f"More than one record matches '{record}'. Use the uuid: {[_record(h) for h in hits[:10]]}")
        raise CRMError(f"No record in the account matches '{record}'. Try the street the way DataSift stores it (Rd, not Road).")

    def resolve_column(self, name: str) -> str:
        """A SiftLine column uuid from its title (e.g. 'HOT Leads') or a uuid as-is.

        API columns use `uuid` + `title` — there is no separate label field.
        """
        name = str(name or "").strip()
        if UUID.match(name):
            return name
        needle = _fold(name)
        exact: list[dict] = []
        near: list[dict] = []
        for board in self.column_catalog():
            board_title = board.get("title") or ""
            for col in board.get("columns") or []:
                # API field is title (human name); accept label/name if ever present.
                title = str(col.get("title") or col.get("label") or col.get("name") or "")
                folded = _fold(title)
                row = {
                    "uuid": col.get("uuid"),
                    "title": title,
                    "board": board_title,
                }
                if not row.get("uuid") or not folded:
                    continue
                stem = needle[:-1] if needle.endswith("s") and not needle.endswith("ss") else ""
                if folded == needle:
                    exact.append(row)
                elif needle and (needle in folded or folded in needle):
                    near.append(row)
                elif stem and len(stem) >= 4 and (stem in folded or folded in stem):
                    near.append(row)
        hits = list({r["uuid"]: r for r in exact}.values())
        if len(hits) == 1:
            return hits[0]["uuid"]
        if hits:
            raise CRMError(
                f"{len(hits)} columns are titled '{name}'. Use the uuid: "
                f"{[{'uuid': h['uuid'], 'title': h['title'], 'board': h['board']} for h in hits[:10]]}"
            )
        near = list({r["uuid"]: r for r in near}.values())
        if len(near) == 1:
            return near[0]["uuid"]
        if near:
            raise CRMError(
                f"{len(near)} columns match '{name}'. Use the uuid: "
                f"{[{'uuid': h['uuid'], 'title': h['title'], 'board': h['board']} for h in near[:10]]}"
            )
        raise CRMError(f"No SiftLine column titled '{name}'.")

    def _records_arg(self, records: Any) -> list[str]:
        """One address, or uuids separated by commas."""
        text = records if isinstance(records, str) else ",".join(records or [])
        parts = [p.strip() for p in text.split(",") if p.strip()]
        ids = parts if parts and all(UUID.match(p) for p in parts) else [self.resolve_record(text)]
        if len(ids) > MAX_PER_RECORD:
            raise CRMError(f"{len(ids)} records is too many for one go. DataSift's limit for single changes is {MAX_PER_RECORD}.")
        return list(dict.fromkeys(ids))

    def _each(self, records: Any, tail: str, bodies: list, commit: bool) -> dict:
        """The same change on up to 20 records. One failure does not hide the ones that worked."""
        jobs = [(uuid, body) for uuid in self._records_arg(records) for body in bodies]
        if len(jobs) == 1:
            return self._write("POST", f"{API}/property/{jobs[0][0]}/{tail}/", jobs[0][1], commit=commit)
        done: list[dict] = []
        for uuid, body in jobs:
            try:
                done.append(self._write("POST", f"{API}/property/{uuid}/{tail}/", body, commit=commit))
            except CRMError as e:
                done.append({"record": uuid, "body": body, "error": str(e)})
        return {"commit": commit, "risk": "write", "method": "POST", "path": f"{API}/property/(each)/{tail}/",
                "changes": done, "failed": sum("error" in d for d in done)}

    # ── Records page: counts and filters ─────────────────────────────────────

    def _status_filter_value(self, name: Any) -> str:
        """The status token DataSift stores on presets. Live filters match slug or display name, not uuid."""
        text = str(name or "").strip()
        token = _fold(text).replace(" ", "_")
        if token in {"all", "follow_up"}:
            return token
        rows = list(self._index("status"))
        if UUID.match(text):
            rows = [r for r in rows if r.get("uuid") == text]
            if not rows:
                return text
            labels = [label for label in (rows[0].get("statuses") or []) if label]
            return labels[0] if len(labels) == 1 else (rows[0].get("title") or text)
        hits = []
        for row in rows:
            labels = [row.get("title"), *(row.get("statuses") or [])]
            if any(_fold(label) == _fold(text) or _fold(label).replace(" ", "_") == token for label in labels if label):
                hits.append(row)
        if len(hits) > 1:
            raise CRMError(f"{len(hits)} statuses match '{name}'.")
        if not hits:
            raise CRMError(f"No status titled '{name}'.")
        labels = [label for label in (hits[0].get("statuses") or []) if label]
        for label in labels:
            if _fold(label) == _fold(text) or _fold(label).replace(" ", "_") == token:
                return label
        if _fold(hits[0].get("title")) == _fold(text) or _fold(hits[0].get("title")).replace(" ", "_") == token:
            return labels[0] if len(labels) == 1 else (hits[0].get("title") or text)
        return text

    def _ids_for_titles(self, must: dict) -> dict:
        """Titles become ids, including inside must_not. DataSift only takes ids for these keys."""
        out = {}
        for key, value in must.items():
            if key in TITLE_FILTERS:
                values = value if isinstance(value, list) else _many(value)
                if TITLE_FILTERS[key] == "status":
                    out[key] = [self._status_filter_value(v) for v in values]
                elif TITLE_FILTERS[key] == "tag":
                    out[key] = [self.resolve("tag", v, exact=True) for v in values]
                else:
                    out[key] = [self.resolve(TITLE_FILTERS[key], v) for v in values]
            elif key in SYSTEM_LIST_FILTERS:
                values = value if isinstance(value, list) else _many(value)
                out[key] = [self.resolve_system_list(v) for v in values]
            elif key in COLUMN_FILTERS:
                values = value if isinstance(value, list) else _many(value)
                out[key] = [self.resolve_column(v) for v in values]
            elif key == "any_structure_type":
                values = value if isinstance(value, list) else _many(value)
                out[key] = [_STRUCTURE_ALIASES.get(_fold(v), v) for v in values]
            elif key == "must_not" and isinstance(value, dict):
                out[key] = self._ids_for_titles(value)
            else:
                out[key] = value
        return out

    def _compile(self, must: dict) -> dict:
        """The filter as DataSift will run it. This is also what turns '30-days' into real dates."""
        try:
            got = self._call("POST", f"{API}/filter-preset/compile/", body={"filters": {"must": must}})
        except CRMError as e:
            if "HTTP 400" not in str(e):
                raise
            got = self._call("POST", f"{API}/filter-preset/compile/", body={"filters": must})
        query = (got or {}).get("query")
        if not isinstance(query, dict):
            raise CRMError("DataSift did not return a usable filter.")
        inner = query.get("must", query)
        if isinstance(inner, dict) and set(inner) == {"must"}:
            inner = inner["must"]
        if not isinstance(inner, dict):
            raise CRMError("DataSift did not return a usable filter.")
        return inner

    def _search(self, must: dict, *, limit: int = 1, offset: int = 0, ordering: str = "") -> tuple[int, list[dict]]:
        # ordering goes in the body: in the query string DataSift drops the filter without saying so.
        body: dict = {"limit": limit, "offset": offset, "query": {"must": must}}
        if ordering:
            body["ordering"] = ordering
        got = self._call("POST", f"{API}/property/", body=body, as_get=True)
        count = _int(got.get("count")) if isinstance(got, dict) else None
        if count is None:
            raise CRMError("DataSift did not return a count.")
        return count, _rows(got)

    def total_records(self) -> int:
        got = self._get(f"{API}/property/", {"limit": 1, "offset": 0})
        count = _int(got.get("count")) if isinstance(got, dict) else None
        if count is None:
            raise CRMError("DataSift did not return a count.")
        return count

    def _filtered(self, filters: Any) -> tuple[dict, dict]:
        """(the filter to run, warnings). DataSift ignores a filter it does not know, which widens the result."""
        asked = self._ids_for_titles(_must(filters))
        ready = self._compile(asked)
        dropped = sorted(set(asked) - set(ready))
        if not ready:
            raise CRMError(f"DataSift did not recognize this filter: {sorted(asked)}")
        return ready, {"warning": f"DataSift may have ignored these filters, so this may include too many records: {dropped}"} if dropped else {}

    @action("record-count", "Records", "Records in the account, or matching a filter")
    def record_count(self, filters: Any = None) -> dict:
        total = self.total_records()
        if not _must(filters):
            return {"count": total}
        ready, warning = self._filtered(filters)
        count, _ = self._search(ready)
        if count == total and not warning:
            warning = {"warning": "This matched every record in the account. The filter may have been ignored."}
        return {"count": count, "account_total": total, **warning}

    @action("records", "Records", "List records matching a filter")
    def records(self, filters: Any, limit: int = 25, offset: int = 0, ordering: str = "") -> dict:
        ready, warning = self._filtered(filters)
        count, rows = self._search(ready, limit=min(int(limit), 100), offset=int(offset), ordering=ordering)
        return {"count": count, "shown": len(rows), "records": [_record(r) for r in rows], **warning}

    def _autocomplete(self, address: str) -> list[dict]:
        """Records already in the account whose stored address starts with this fragment."""
        resp = self.request(f"{API}/property/autocomplete/", params={"address": address})
        return resp.get("results") or resp.get("data") or []

    def _search_address(self, address: str, *, limit: int = 10) -> list[dict]:
        body = {
            "limit": limit,
            "offset": 0,
            "ordering": "-list_count",
            "query": {"must": {"property_type": "clean", "search": f"address_prefix:{address}"}},
        }
        resp = self.request(f"{API}/property/", method="POST", body=body, method_override="GET")
        return resp.get("results") or resp.get("data") or []

    @action("find-record", "Records", "Find records in the account by address")
    def find_record(self, address: str) -> list[dict]:
        try:
            rows = self._autocomplete(address)
        except CRMError:
            rows = self._search_address(address, limit=10)
        return [_record(r) for r in (rows or [])[:10]]

    @action("record", "Records", "One record in full. record is an address or uuid, here and below")
    def record(self, record: str) -> dict:
        return self._get(f"{API}/property/{self.resolve_record(record)}/")

    @action("record-notes", "Records", "The message board on a record")
    def record_notes(self, record: str, limit: int = 25) -> list[dict]:
        resp = self.request(
            f"{API}/property/{self.resolve_record(record)}/message/",
            params={"limit": int(limit), "offset": 0, "ordering": "-created"},
        )
        return resp.get("results", [])

    @action("record-log", "Records", "What changed on a record")
    def record_log(self, record: str, limit: int = 50) -> list[dict]:
        resp = self.request(
            f"{API}/property/{self.resolve_record(record)}/logs/",
            params={"limit": min(int(limit), 100), "offset": 0},
        )
        return resp.get("results") or resp.get("data") or []

    @action("record-fields", "Records", "Custom field values on a record")
    def record_fields(self, record: str) -> list[dict]:
        resp = self.request(
            f"{API}/property/{self.resolve_record(record)}/custom-field/",
            params={"limit": 1000, "offset": 0},
        )
        return resp.get("results", [])

    def label_field(self, item: dict) -> str:
        """The value a person sees. A select field stores an option uuid."""
        field = item.get("custom_field") or {}
        value = item.get("value")
        if value is None or value == "":
            return ""
        if field.get("field_type") == "select":
            return self._option_labels().get(str(value), str(value))
        return str(value)

    def _option_labels(self) -> dict:
        if self._cf_option_lookup is None:
            if self._cf_schema_cache is None:
                resp = self.request(f"{API}/custom-fields/", params={"limit": 500})
                self._cf_schema_cache = resp.get("results", [])
            lookup: dict = {}
            for field in self._cf_schema_cache:
                for opt in field.get("options") or []:
                    if opt.get("uuid") and opt.get("label"):
                        lookup[opt["uuid"]] = opt["label"]
            self._cf_option_lookup = lookup
        return self._cf_option_lookup

    @action("record-cards", "Records", "Which SiftLine boards a record is on")
    def record_cards(self, record: str) -> list[dict]:
        resp = self.request(
            f"{API}/siftline/property/{self.resolve_record(record)}/card/",
            params={"limit": 100, "offset": 0},
        )
        return resp.get("results", [])

    @action("record-tasks", "Records", "Tasks on a record")
    def record_tasks(self, record: str, completed: bool | None = None) -> list[dict]:
        params: dict[str, Any] = {
            "property": self.resolve_record(record),
            "limit": 100,
            "offset": 0,
            "ordering": "-created",
        }
        if completed is not None:
            params["completed"] = 1 if completed else 0
        resp = self.request(f"{API}/task/", params=params)
        return resp.get("results", [])

    @action("statuses", "Records", "Global status buckets and the property statuses mapped into each")
    def statuses(self) -> list[dict]:
        return _rows(self._get(f"{API}/global-status/"))

    @action("property-statuses", "Records", "Every property status, including inactive ones. is_active is the on/off switch.")
    def property_statuses(self) -> list[dict]:
        return [
            {
                "uuid": r.get("uuid"), "title": r.get("title"), "color": r.get("color"),
                "is_active": r.get("is_active"), "order": r.get("order"),
            }
            for r in self._all(f"{API}/custom-status/")
        ]

    def resolve_property_status(self, name: str) -> dict:
        name = str(name or "").strip()
        rows = self._all(f"{API}/custom-status/")
        if UUID.match(name):
            hits = [r for r in rows if r.get("uuid") == name]
        else:
            needle = _fold(name)
            hits = [r for r in rows if _fold(r.get("title")) == needle]
            if not hits:
                hits = [r for r in rows if needle and needle in _fold(r.get("title"))]
        if len(hits) != 1:
            raise CRMError(
                f"{len(hits)} property statuses match '{name}'." if hits else f"No property status titled '{name}'."
            )
        return hits[0]

    @action("create-status", "Records", "Make a property status. title, optional color and is_active")
    def create_status(self, title: str, color: str = "#9b9ea6", is_active: bool = True, *, commit: bool = False) -> dict:
        body = {"title": str(title).strip(), "color": str(color or "#9b9ea6"), "is_active": bool(is_active)}
        if not body["title"]:
            raise CRMError("Pass title.")
        return self._write("POST", f"{API}/custom-status/", body, commit=commit)

    @action("update-status", "Records", "Rename, recolor, turn on, or turn off a property status")
    def update_status(
        self, status: str, title: str = "", color: str = "", is_active: Any = None, *, commit: bool = False,
    ) -> dict:
        row = self.resolve_property_status(status)
        body: dict[str, Any] = {}
        if str(title or "").strip():
            body["title"] = str(title).strip()
        if str(color or "").strip():
            body["color"] = str(color).strip()
        if is_active is not None and is_active != "":
            body["is_active"] = is_active is True or str(is_active).strip().lower() in ("1", "true", "yes", "on")
        if not body:
            raise CRMError("Pass title, color, or is_active.")
        floor = "confirm" if body.get("is_active") is False else ""
        extra = {"turning_off": row.get("title")} if floor else {}
        return self._write(
            "PATCH", f"{API}/custom-status/{_seg(row['uuid'])}/", body, commit=commit, floor=floor, **extra,
        )

    @action("delete-status", "Records", "Delete a property status")
    def delete_status(self, status: str, *, commit: bool = False) -> dict:
        row = self.resolve_property_status(status)
        return self._write(
            "DELETE", f"{API}/custom-status/{_seg(row['uuid'])}/", commit=commit, deleting=row.get("title"),
        )

    @action("add-property", "Records", "Add one property by hand. An LLC or trust goes in company. Checks for a duplicate first. A new address may use 1 property usage. mailing replaces the owner's mailing address when it is not the property")
    def add_property(self, street: str, city: str, state: str, zip: str, first_name: str = "", last_name: str = "",
                     company: str = "", phones: Any = None, emails: Any = None, lists: str = "", tags: str = "",
                     notes: str = "", mailing: dict | None = None, *, commit: bool = False) -> dict:
        body = property_body(street=street, city=city, state=state, postal_code=zip, first_name=first_name,
                             last_name=last_name, company=company, lists=lists, tags=tags)
        if phones:
            body["owner"]["phones"] = [p if isinstance(p, dict) else {"number": p} for p in (phones if isinstance(phones, list) else _many(phones))]
        if emails:
            body["owner"]["emails"] = _many(emails)
        if notes:
            body["notes"] = notes
        if mailing and str(mailing.get("street") or "").strip():
            body["owner"]["address"] = {
                "street": mailing["street"],
                "city": mailing.get("city", ""),
                "state": mailing.get("state", ""),
                "postal_code": str(mailing.get("postal_code") or mailing.get("zip") or ""),
            }
        found = self.find_record(street)
        extra = {"already_in_account": found, "floor": "confirm"} if found else {}
        return self._write("POST", f"{API}/property/", body, commit=commit, **extra)

    @action("update-record", "Records", "Change fields on a record")
    def update_record(self, record: str, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/property/{self.resolve_record(record)}/", _obj(fields, "fields"), commit=commit)

    @action("delete-record", "Records", "Delete a record")
    def delete_record(self, record: str, *, commit: bool = False) -> dict:
        uuid = self.resolve_record(record)
        shown = {} if commit else {"deleting": _record(self.record(uuid))}
        return self._write("DELETE", f"{API}/property/{uuid}/", commit=commit, **shown)

    @action("set-status", "Records", "Set the property status. records: an address, or up to 20 uuids, here and below")
    def set_status(self, records: Any, status: str, *, commit: bool = False) -> dict:
        return self._each(records, "status", [{"status": status}], commit)

    @action("assign", "Records", "Assign records to a user uuid")
    def assign(self, records: Any, user_uuid: str, *, commit: bool = False) -> dict:
        return self._each(records, "assign", [{"user_uuid": user_uuid}], commit)

    @action("set-hotness", "Records", "Lead temperature, 0 to 5")
    def set_hotness(self, records: Any, hotness: int, *, commit: bool = False) -> dict:
        return self._each(records, "hotness", [{"hotness": int(hotness)}], commit)

    @action("add-note", "Records", "Post to a record's message board")
    def add_note(self, record: str, message: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/property/{self.resolve_record(record)}/message/", {"message": message}, commit=commit)

    @action("record-documents", "Records", "Files on a record's Documents tab")
    def record_documents(self, record: str, limit: int = 50) -> list[dict]:
        uuid = self.resolve_record(record)
        return self._all(f"{API}/property/{uuid}/document/", {"limit": min(int(limit), 100)})

    @action("upload-document", "Records", "Attach a local file to a record's Documents tab (PDF, etc.)")
    def upload_document(self, record: str, file_path: str, filename: str = "", *, commit: bool = False) -> dict:
        """Presign → upload bytes → create document row. Catalog: property document + presigned-url."""
        path = Path(file_path)
        if not path.is_file():
            raise CRMError(f"File not found: {file_path}")
        uuid = self.resolve_record(record)
        name = filename or path.name
        extension = path.suffix.lstrip(".").lower() or "bin"
        size = path.stat().st_size
        base = f"{API}/property/{uuid}/document"
        if not commit:
            return {"commit": False, "method": "POST", "path": f"{base}/",
                    "filename": name, "extension": extension, "size": size,
                    "note": "Attaches the file to the record Documents tab."}
        _hold_read_only("POST", f"{base}/")
        # The record GET carries no numeric id; the uuid in the path names the record.
        detail = self.record(uuid)
        prop_id = detail.get("id") or detail.get("pk") or detail.get("prop")
        presign = self._get(f"{base}/presigned-url/")
        if not isinstance(presign, dict):
            raise CRMError("Presign did not return an object.")
        storage_key = presign.get("storage_key")
        presigned_post = presign.get("presigned_post") or {}
        if not storage_key or not presigned_post:
            raise CRMError(f"Bad presign response keys={list(presign.keys())}")
        self._post_presigned_file(presigned_post, path, name)
        body = {"filename": name, "extension": extension, "storage_key": storage_key, "size": size}
        if isinstance(prop_id, int) and not isinstance(prop_id, bool):
            body["prop"] = prop_id
        created = self._call("POST", f"{base}/", body=body)
        return {"commit": True, "document": created, "filename": name, "size": size}

    @staticmethod
    def _post_presigned_file(presigned_post: dict, file_path: Path, filename: str) -> None:
        """POST file bytes to an S3-style presigned_post {url, fields}."""
        url = presigned_post.get("url") or presigned_post.get("upload_url")
        fields = dict(presigned_post.get("fields") or {})
        if not url:
            raise CRMError(f"presigned_post missing url; keys={list(presigned_post.keys())}")
        file_bytes = Path(file_path).read_bytes()
        fields.pop("file", None)
        boundary = f"----DataSiftBoundary{os.urandom(8).hex()}"
        parts: list[bytes] = []
        for key, value in fields.items():
            parts.append(
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="{key}"\r\n\r\n'
                f"{value}\r\n".encode()
            )
        parts.append(
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                f"Content-Type: application/octet-stream\r\n\r\n"
            ).encode()
            + file_bytes
            + b"\r\n"
        )
        parts.append(f"--{boundary}--\r\n".encode())
        body = b"".join(parts)
        req = urllib.request.Request(
            url, data=body, method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            with urllib.request.urlopen(req, timeout=120) as resp:
                resp.read()
        except urllib.error.HTTPError as e:
            text = e.read().decode("utf-8", "replace")[:400]
            raise CRMError(f"Presigned upload HTTP {e.code}: {text}") from e

    @action("add-to-list", "Records", "Put records on lists, by list title")
    def add_to_list(self, records: Any, lists: Any, *, commit: bool = False) -> dict:
        return self._each(records, "add-lists", [{"lists": title} for title in _many(lists)], commit)

    @action("remove-from-list", "Records", "Take records off lists")
    def remove_from_list(self, records: Any, lists: Any, *, commit: bool = False) -> dict:
        return self._each(records, "remove-lists", [{"lists": title} for title in _many(lists)], commit)

    @action("add-tag", "Records", "Tag records, by tag title")
    def add_tag(self, records: Any, tags: Any, *, commit: bool = False) -> dict:
        return self._each(records, "add-tags", [{"tags": title} for title in _many(tags)], commit)

    @action("remove-tag", "Records", "Untag records")
    def remove_tag(self, records: Any, tags: Any, *, commit: bool = False) -> dict:
        return self._each(records, "remove-tags", [{"tags": title} for title in _many(tags)], commit)

    @action("set-record-fields", "Records", "Set custom fields. values: {field label: value}; a select takes the option's label")
    def set_record_fields(self, record: str, values: Any, *, commit: bool = False) -> dict:
        schema = {_fold(f.get("label")): f for f in self._all(f"{API}/custom-fields/")}
        body = []
        for label, value in _obj(values, "values").items():
            field = schema.get(_fold(label))
            if not field:
                raise CRMError(f"No custom field labelled '{label}'.")
            if field.get("field_type") == "select":
                option = next((o for o in field.get("options") or [] if _fold(o.get("label")) == _fold(value)), None)
                if not option:
                    raise CRMError(f"'{value}' is not an option on '{label}'. Options: {[o.get('label') for o in field.get('options') or []]}")
                value = option.get("uuid")
            if not field.get("uuid"):
                raise CRMError(f"DataSift did not return an id for '{label}'.")
            body.append({"field_uuid": field["uuid"], "value": str(value)})
        path = f"{API}/property/{self.resolve_record(record)}/custom-field/update-values/"
        return self._write("PATCH", path, body, commit=commit)

    def _bulk(self, path: str, filters: Any, extra: dict, commit: bool) -> dict:
        ready, warning = self._filtered(filters)
        if warning:
            raise CRMError(warning["warning"])
        query = {"query": {"must": ready}}
        count = _int((self._call("POST", path, body={**query, "dry_run": True}) or {}).get("count"))
        if not count:
            raise CRMError("That filter matches no records.")
        cost = {}
        if path.endswith("/visual-distress/"):
            cost = {"estimate": self._call("POST", path, body={**query, "estimate": True, "dry_run": True})}
        # expected_count makes DataSift refuse the run if the number of records changes before it starts.
        return self._write("POST", path, {**query, **extra, "expected_count": count}, commit=commit, records=count, **cost)

    @action("skip-trace", "Records", "Skip trace the records a filter matches. Spends account credits, not property usage")
    def skip_trace(self, filters: Any, *, commit: bool = False) -> dict:
        return self._bulk(f"{API}/property/skip-trace/", filters, {}, commit)

    @action("visual-distress", "Records", "Score records for visual distress. Costs money; the preview shows the price")
    def visual_distress(self, filters: Any, tags: Any = None, *, commit: bool = False) -> dict:
        return self._bulk(f"{API}/property/visual-distress/", filters, {"tags": _many(tags)} if tags else {}, commit)

    # ── Filter presets ───────────────────────────────────────────────────────

    @action("filter-folders", "Filter presets", "Preset folders")
    def filter_folders(self) -> list[dict]:
        return [{**t, "type": r.get("type"), "permissions": r.get("permissions") or []} for t, r in
                ((_titles([r])[0], r) for r in self._all(f"{API}/filter-preset-folder/", {"type": "properties"}))]

    @action("filter-presets", "Filter presets", "Saved presets, all or in one folder")
    def filter_presets(self, folder: str = "") -> list[dict]:
        path = f"{API}/filter-preset/"
        if folder:
            path = f"{API}/filter-preset-folder/{self.resolve('filter folder', folder)}/filter-preset/"
        return [{"uuid": r.get("uuid"), "title": r.get("title"), "folder": r.get("folder")}
                for r in self._all(path, {"type": "properties"})]

    @action("filter-preset", "Filter presets", "One preset and its filter. preset is a title or uuid, here and below")
    def filter_preset(self, preset: str) -> dict:
        return self._get(f"{API}/filter-preset/{self.resolve('filter preset', preset)}/")

    def _preset_filter(self, preset: str) -> tuple[dict, dict]:
        saved = self.filter_preset(preset)
        must = _must(saved.get("filters"))
        if not must:
            return saved, {}
        try:
            ready = self._compile(must)
        except CRMError as e:
            if "HTTP 4" not in str(e) and "usable filter" not in str(e):
                raise
            ready = must  # the preset was saved by DataSift, so its own filter is safe to run as it is
        return saved, ready or must

    @action("preset-count", "Filter presets", "How many records are in a preset right now")
    def preset_count(self, preset: str) -> dict:
        saved, must = self._preset_filter(preset)
        count = self._search(must)[0] if must else self.total_records()
        out = {"preset": saved.get("title"), "count": count}
        if saved.get("type") == "soldProperties":
            out["warning"] = "This is a Sold Properties preset. The count is from the records page, so check it in the app."
        return out

    @action("preset-counts", "Filter presets", "Record count for every preset in a folder, up to 40")
    def preset_counts(self, folder: str, limit: int = 40) -> dict:
        presets = self.filter_presets(folder)
        rows = []
        for p in presets[: min(int(limit), 40)]:
            try:
                rows.append(self.preset_count(p["uuid"]))
            except CRMError as e:
                rows.append({"preset": p["title"], "error": str(e)})
        return {"folder": folder, "presets": len(presets), "shown": len(rows), "counts": rows}

    @action("preset-records", "Filter presets", "List the records in a preset")
    def preset_records(self, preset: str, limit: int = 25, offset: int = 0) -> dict:
        saved, must = self._preset_filter(preset)
        if not must:
            raise CRMError("That preset has no filter.")
        count, rows = self._search(must, limit=min(int(limit), 100), offset=int(offset))
        return {"preset": saved.get("title"), "count": count, "shown": len(rows), "records": [_record(r) for r in rows]}

    @action("check-filter", "Filter presets", "Test a filter before saving it")
    def check_filter(self, filters: Any) -> dict:
        ready, warning = self._filtered(filters)
        return {"filter": ready, **warning}

    @action("create-filter-folder", "Filter presets", "Make a preset folder")
    def create_filter_folder(self, title: str, *, commit: bool = False) -> dict:
        return self._write(
            "POST", f"{API}/filter-preset-folder/",
            {"title": title, "type": "properties", "permissions": []},
            commit=commit,
        )

    @action("create-filter-preset", "Filter presets", "Save a preset in a folder. must is the filter")
    def create_filter_preset(self, folder: str, title: str, must: Any, *, commit: bool = False) -> dict:
        conditions = self._ids_for_titles(_must(must))
        if not conditions:
            raise CRMError("A preset needs at least one filter.")
        body = filter_preset_body(folder=self.resolve("filter folder", folder), title=title, must=conditions)
        return self._write("POST", f"{API}/filter-preset/", body, commit=commit)

    @action("update-filter-preset", "Filter presets", "Rename a preset or replace its filter")
    def update_filter_preset(self, preset: str, title: str = "", must: Any = None, *, commit: bool = False) -> dict:
        body: dict = {"title": title} if title else {}
        if must:
            saved = self.filter_preset(preset).get("filters")
            body["filters"] = {**(saved if isinstance(saved, dict) else {}), "must": self._ids_for_titles(_must(must))}
        if not body:
            raise CRMError("Say what to change: title or must.")
        return self._write("PATCH", f"{API}/filter-preset/{self.resolve('filter preset', preset)}/", body, commit=commit)

    @action("delete-filter-preset", "Filter presets", "Delete a preset")
    def delete_filter_preset(self, preset: str, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"{API}/filter-preset/{self.resolve('filter preset', preset)}/", commit=commit, deleting=preset)

    # ── Lists and tags ───────────────────────────────────────────────────────

    def _labels(self, path: str, search: str, min_records: Any, max_records: Any) -> list[dict]:
        low, high = _int(min_records), _int(max_records)
        out = []
        for r in self._all(path, {"count": 1, "ordering": "title"}):
            n = _int(r.get("properties_count"))
            if search and _fold(search) not in _fold(r.get("title")):
                continue
            if (low is not None and (n is None or n < low)) or (high is not None and (n is None or n > high)):
                continue
            out.append({"uuid": r.get("uuid"), "title": r.get("title"), "records": n})
        return sorted(out, key=lambda x: -(x["records"] or 0))

    def _make(self, kind: str, title: str, folder: str, commit: bool) -> dict:
        taken = [r for r in self._index(kind) if _fold(r.get("title")) == _fold(title)] if commit else []
        if taken:
            raise CRMError(f"A {kind} titled '{title}' already exists: {taken[0].get('uuid')}")
        body = {"title": title}
        if folder:
            body["folder_uuid"] = self.resolve(f"{kind} folder", folder)
        return self._write("POST", f"{API}/{kind}/", body, commit=commit)

    @action("lists", "Lists", "Lists with record counts, biggest first")
    def lists(self, search: str = "", min_records: Any = None, max_records: Any = None, folder: str = "") -> list[dict]:
        path = f"{API}/list-folder/{self.resolve('list folder', folder)}/list/" if folder else f"{API}/list/"
        return self._labels(path, search, min_records, max_records)

    @action("system-lists", "Lists", "DataSift's built-in lists with record counts")
    def system_lists(self, search: str = "", min_records: Any = None, max_records: Any = None) -> list[dict]:
        return self._labels(f"{API}/system-list/", search, min_records, max_records)

    @action("list-folders", "Lists", "List folders")
    def list_folders(self) -> list[dict]:
        return _titles(self._index("list folder"))

    @action("create-list", "Lists", "Make an empty list")
    def create_list(self, title: str, folder: str = "", *, commit: bool = False) -> dict:
        return self._make("list", title, folder, commit)

    @action("rename-list", "Lists", "Rename a list")
    def rename_list(self, list: str, title: str, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/list/{self.resolve('list', list)}/", {"title": title}, commit=commit)

    @action("delete-list", "Lists", "Delete a list")
    def delete_list(self, list: str, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"{API}/list/{self.resolve('list', list)}/", commit=commit, deleting=list)

    @action("create-list-folder", "Lists", "Make a list folder")
    def create_list_folder(self, title: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/list-folder/", {"title": title}, commit=commit)

    @action("tags", "Tags", "Tags with record counts, biggest first")
    def tags(self, search: str = "", min_records: Any = None, max_records: Any = None, folder: str = "") -> list[dict]:
        path = f"{API}/tag-folder/{self.resolve('tag folder', folder)}/tag/" if folder else f"{API}/tag/"
        return self._labels(path, search, min_records, max_records)

    @action("tag-folders", "Tags", "Tag folders")
    def tag_folders(self) -> list[dict]:
        return _titles(self._index("tag folder"))

    @action("create-tag", "Tags", "Make a tag")
    def create_tag(self, title: str, folder: str = "", *, commit: bool = False) -> dict:
        return self._make("tag", title, folder, commit)

    @action("rename-tag", "Tags", "Rename a tag")
    def rename_tag(self, tag: str, title: str, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/tag/{self.resolve('tag', tag)}/", {"title": title}, commit=commit)

    @action("delete-tag", "Tags", "Delete a tag")
    def delete_tag(self, tag: str, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"{API}/tag/{self.resolve('tag', tag)}/", commit=commit, deleting=tag)

    @action("create-tag-folder", "Tags", "Make a tag folder")
    def create_tag_folder(self, title: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/tag-folder/", {"title": title}, commit=commit)

    @action("phone-tags", "Tags", "Phone tags")
    def phone_tags(self) -> list[dict]:
        return _titles(self._index("phone tag"))

    @action("phone-tag-count", "Tags", "Records with a phone carrying this tag")
    def phone_tag_count(self, tag: str) -> dict:
        return self._get(f"{API}/phone/tag/{self.resolve('phone tag', tag)}/properties-count/")

    @action("create-phone-tag", "Tags", "Make a phone tag")
    def create_phone_tag(self, title: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/phone/tag/", {"title": title}, commit=commit)

    # ── SiftLine ─────────────────────────────────────────────────────────────

    def _board_columns(self, board: dict, *, strict=False) -> list:
        uuid = board.get("uuid")
        columns = board.get("columns")
        if columns:
            return columns
        try:
            detail = self._get(f"{API}/siftline/board/{_seg(uuid)}/", pace=False)
            columns = (detail or {}).get("columns") if isinstance(detail, dict) else None
        except CRMError:
            if strict:
                raise
            columns = None
        if columns or strict:
            return columns
        try:  # not in the published spec, but older accounts answer here
            return _rows(self._get(
                f"{API}/siftline/board/{_seg(uuid)}/column/", {"limit": 100}, pace=False,
            ))
        except CRMError:
            return []

    def board_phases(self, name: str) -> tuple[str, list[dict]]:
        """Resolve just this board, independent of the one-minute conversational catalog."""
        boards = self._all(f"{API}/siftline/board/", strict=True)
        if len({b.get("uuid") for b in boards if b.get("uuid")}) != len(boards):
            raise CRMError("The board catalog returned missing or repeated board IDs.")
        wanted = _fold(name)
        matches = [b for b in boards if wanted in (_fold(b.get("title")), b.get("uuid"))]
        if not matches:
            matches = [b for b in boards if wanted and wanted in _fold(b.get("title"))]
        if len(matches) != 1:
            choices = ", ".join(str(b.get("title")) for b in matches[:8])
            raise CRMError(f"Which board? Matches: {choices}." if matches else "No matching board. Which board title should I use?")
        board = matches[0]
        phases = self._board_columns(board, strict=False)
        if (not isinstance(phases, list) or not phases or not board.get("title")
                or not all(isinstance(c, dict) and c.get("title") and UUID.fullmatch(str(c.get("uuid"))) for c in phases)
                or len({c["uuid"] for c in phases}) != len(phases)):
            raise CRMError("The board's phase list could not be verified.")
        return board["title"], _titles(phases)

    def column_catalog(self) -> list[dict]:
        """Boards and column titles. Cached for a minute so a second look is free."""
        now = time.time()
        with _catalog_lock:
            cached = _catalog.get("boards")
            if cached is not None and now - float(_catalog.get("ts") or 0) < _CATALOG_TTL:
                return cached
        boards = list(self._index("board"))
        if not boards:
            return []
        workers = min(8, len(boards))
        with ThreadPoolExecutor(max_workers=workers) as pool:
            columns = list(pool.map(self._board_columns, boards))
        out = [
            {"uuid": board.get("uuid"), "title": board.get("title"), "columns": _titles(cols)}
            for board, cols in zip(boards, columns, strict=False)
        ]
        with _catalog_lock:
            _catalog["boards"] = out
            _catalog["ts"] = time.time()
        return out

    @action("siftline", "SiftLine", "Boards and their columns. Discover phases for a whole board; not a count of its cards.")
    def siftline(self) -> list[dict]:
        return self.column_catalog()

    @action(
        "column-cards",
        "SiftLine",
        "One page of one column. Pass a title for a single named phase, or a column UUID from board discovery.",
    )
    def column_cards(self, column_uuid: str, limit: int = 50, offset: int = 0) -> dict:
        column_uuid = self.resolve_column(column_uuid)
        got = self._get(
            f"{API}/siftline/board/column/{_seg(column_uuid)}/card/",
            {"limit": min(int(limit), 100), "offset": int(offset)},
        )
        rows = [_card_brief(r) for r in _rows(got)]
        return {
            "count": got.get("count") if isinstance(got, dict) else None,
            "shown": len(rows),
            "cards": rows,
        }

    @action("card-history", "SiftLine", "Where a card has been")
    def card_history(self, column_uuid: str, card_uuid: str) -> Any:
        column_uuid = self.resolve_column(column_uuid)
        return self._get(f"{API}/siftline/board/column/{_seg(column_uuid)}/card/{_seg(card_uuid)}/timeline/")

    @action("create-board", "SiftLine", "Make a board")
    def create_board(self, title: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/siftline/board/", {"title": title}, commit=commit)

    @action("update-board", "SiftLine", "Rename a board or change its order")
    def update_board(self, board: str, title: str = "", order: Any = None, *, commit: bool = False) -> dict:
        uuid = self.resolve("board", board)
        body: dict[str, Any] = {}
        if str(title or "").strip():
            body["title"] = str(title).strip()
        if order is not None and order != "":
            body["order"] = int(order)
        if not body:
            raise CRMError("Pass title or order.")
        return self._write("PATCH", f"{API}/siftline/board/{_seg(uuid)}/", body, commit=commit)

    def resolve_board_column(self, board: str, column: str) -> tuple[str, dict]:
        board_uuid = self.resolve("board", board)
        rows = self._all(f"{API}/siftline/board/{_seg(board_uuid)}/column/")
        name = str(column or "").strip()
        if UUID.match(name):
            hits = [r for r in rows if r.get("uuid") == name]
        else:
            needle = _fold(name)
            hits = [r for r in rows if _fold(r.get("title")) == needle]
            if not hits:
                hits = [r for r in rows if needle and needle in _fold(r.get("title"))]
        if len(hits) != 1:
            raise CRMError(
                f"{len(hits)} columns match '{column}' on that board." if hits else f"No column titled '{column}' on that board."
            )
        return board_uuid, hits[0]

    @action("create-column", "SiftLine", "Make a phase on a board. board and title. order is optional")
    def create_column(self, board: str, title: str, order: Any = None, *, commit: bool = False) -> dict:
        board_uuid = self.resolve("board", board)
        body: dict[str, Any] = {"title": str(title).strip()}
        if not body["title"]:
            raise CRMError("Pass title.")
        if order is None or order == "":
            body["order"] = len(self._all(f"{API}/siftline/board/{_seg(board_uuid)}/column/"))
        else:
            body["order"] = int(order)
        return self._write("POST", f"{API}/siftline/board/{_seg(board_uuid)}/column/", body, commit=commit)

    @action("update-column", "SiftLine", "Rename a phase or change its order")
    def update_column(
        self, board: str, column: str, title: str = "", order: Any = None, *, commit: bool = False,
    ) -> dict:
        board_uuid, row = self.resolve_board_column(board, column)
        body: dict[str, Any] = {}
        if str(title or "").strip():
            body["title"] = str(title).strip()
        if order is not None and order != "":
            body["order"] = int(order)
        if not body:
            raise CRMError("Pass title or order.")
        return self._write(
            "PATCH", f"{API}/siftline/board/{_seg(board_uuid)}/column/{_seg(row['uuid'])}/", body, commit=commit,
        )

    @action("delete-column", "SiftLine", "Delete a phase. The phase should be empty.")
    def delete_column(self, board: str, column: str, *, commit: bool = False) -> dict:
        board_uuid, row = self.resolve_board_column(board, column)
        return self._write(
            "DELETE", f"{API}/siftline/board/{_seg(board_uuid)}/column/{_seg(row['uuid'])}/",
            commit=commit, deleting=row.get("title"),
        )

    @action("add-card", "SiftLine", "Put a record in a column")
    def add_card(self, record: str, column_uuid: str, *, commit: bool = False) -> dict:
        column_uuid = self.resolve_column(column_uuid)
        return self._write("POST", f"{API}/siftline/board/column/{_seg(column_uuid)}/card/",
                           {"prop": self.resolve_record(record), "column": column_uuid}, commit=commit)

    @action("move-card", "SiftLine", "Move a card to another column")
    def move_card(self, card_uuid: str, from_column: str, to_column: str, *, commit: bool = False) -> dict:
        from_column = self.resolve_column(from_column)
        to_column = self.resolve_column(to_column)
        return self._write("PATCH", f"{API}/siftline/board/column/{_seg(from_column)}/card/{_seg(card_uuid)}/",
                           {"column": to_column}, commit=commit)

    @action("remove-card", "SiftLine", "Take a card off a board")
    def remove_card(self, card_uuid: str, column_uuid: str, *, commit: bool = False) -> dict:
        column_uuid = self.resolve_column(column_uuid)
        return self._write("DELETE", f"{API}/siftline/board/column/{_seg(column_uuid)}/card/{_seg(card_uuid)}/", commit=commit)

    # ── Tasks ────────────────────────────────────────────────────────────────

    @action("tasks", "Tasks", "Tasks in the account")
    def tasks(self, limit: int = 100, offset: int = 0) -> dict:
        got = self._get(f"{API}/task/", {"limit": min(int(limit), 200), "offset": int(offset)})
        rows = [{"uuid": r.get("uuid"), "title": r.get("title"), "due_date": r.get("due_date"),
                 "completed": (bool(r.get("completed_at")) if "completed_at" in r and "completed" not in r
                               else r.get("completed") if type(r.get("completed")) is bool else None)} for r in _rows(got)]
        return {"count": got.get("count") if isinstance(got, dict) else None, "shown": len(rows), "tasks": rows}

    @action("task", "Tasks", "One task")
    def task(self, task: str) -> dict:
        return self._get(f"{API}/task/{_seg(task)}/")

    @action("task-records", "Tasks", "The record a task is on")
    def task_on_records(self, task: str) -> dict:
        row = self._get(f"{API}/task/{_seg(task)}/property/")
        return _record(row) if row else {}

    @action("task-presets", "Tasks", "Task presets and their groups")
    def task_presets(self) -> list[dict]:
        out = []
        for group in self._index("task group"):
            for preset in self._all(f"{API}/task-group/{group['uuid']}/task-preset/"):
                row = dict(preset)
                row["group"] = group.get("title")
                out.append(row)
        return out

    @action("create-task", "Tasks", "Put a task on a record from a task preset")
    def create_task(self, record: str, preset: str, user_uuid: str = "", timezone: str = "America/New_York", *, commit: bool = False) -> dict:
        body = {"task_preset": self.resolve("task preset", preset), "assigned_to_property": self.resolve_record(record),
                "end_of_day": _end_of_day(timezone)}
        if user_uuid:
            body["assigned_to_user"] = user_uuid
        return self._write("POST", f"{API}/task/create-by-preset/", body, commit=commit)

    @action("create-custom-task", "Tasks", "Make a task without a preset. due_date like 2026-12-15T21:00:00Z")
    def create_custom_task(self, title: str, record: str = "", due_date: str = "", notes: str = "", user_uuid: str = "", *, commit: bool = False) -> dict:
        body: dict = {"title": title}
        if record:
            body["assigned_to_property"] = self.resolve_record(record)
        if due_date:
            body["due_date"] = due_date
        if notes:
            body["notes"] = notes
        if user_uuid:
            body["assigned_to_users"] = [user_uuid]
        return self._write("POST", f"{API}/task/", body, commit=commit)

    @action("update-task", "Tasks", "Change a task")
    def update_task(self, task: str, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/task/{_seg(task)}/", _obj(fields, "fields"), commit=commit)

    @action("complete-task", "Tasks", "Mark a task done")
    def complete_task(self, task: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/task/{_seg(task)}/complete/", commit=commit)

    @action("reopen-task", "Tasks", "Reopen a task")
    def reopen_task(self, task: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/task/{_seg(task)}/uncomplete/", commit=commit)

    @action("delete-task", "Tasks", "Delete a task")
    def delete_task(self, task: str, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"{API}/task/{_seg(task)}/", commit=commit)

    @action("create-task-group", "Tasks", "Make a task preset group")
    def create_task_group(self, title: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/task-group/", {"title": title}, commit=commit)

    @action("rename-task-group", "Tasks", "Rename a task preset group")
    def rename_task_group(self, group: str, title: str, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/task-group/{self.resolve('task group', group)}/", {"title": title}, commit=commit)

    @action("delete-task-group", "Tasks", "Delete a task preset group")
    def delete_task_group(self, group: str, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"{API}/task-group/{self.resolve('task group', group)}/", commit=commit, deleting=group)

    @action("task-preset", "Tasks", "One task preset")
    def task_preset(self, preset: str) -> dict:
        return self._get(f"{API}/task-preset/{self.resolve('task preset', preset)}/")

    @action("create-task-preset", "Tasks", "Make a task preset in a group. order is required by the API")
    def create_task_preset(self, title: str, group: str, order: Any = None, notes: str = "",
                           skip_weekends: Any = None, all_day: Any = None, expires_in: Any = None,
                           due_time: Any = None, assigned_to_role: Any = None, assigned_to_user: Any = None,
                           assigned_to_users: Any = None, round_robin: Any = None, *, commit: bool = False) -> dict:
        group_uuid = self.resolve("task group", group)
        if order in (None, ""):
            existing = self._all(f"{API}/task-group/{group_uuid}/task-preset/")
            order = len(existing)
        body: dict[str, Any] = {"title": title, "task_group_uuid": group_uuid, "order": int(order)}
        if notes:
            body["notes"] = notes
        if skip_weekends is not None:
            body["skip_weekends"] = _flag(skip_weekends)
        if all_day is not None:
            body["all_day"] = _flag(all_day)
        if expires_in not in (None, ""):
            body["expires_in"] = _obj(expires_in, "expires_in") if not isinstance(expires_in, dict) else expires_in
        if due_time not in (None, ""):
            body["due_time"] = due_time
        if assigned_to_role not in (None, ""):
            body["assigned_to_role"] = assigned_to_role
        if assigned_to_user not in (None, ""):
            body["assigned_to_user"] = assigned_to_user
        if assigned_to_users not in (None, ""):
            body["assigned_to_users"] = _many(assigned_to_users)
        if round_robin is not None:
            body["round_robin"] = _flag(round_robin)
        return self._write("POST", f"{API}/task-preset/", body, commit=commit)

    @action("update-task-preset", "Tasks", "Change a task preset")
    def update_task_preset(self, preset: str, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/task-preset/{self.resolve('task preset', preset)}/", _obj(fields, "fields"), commit=commit)

    @action("delete-task-preset", "Tasks", "Delete a task preset")
    def delete_task_preset(self, preset: str, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"{API}/task-preset/{self.resolve('task preset', preset)}/", commit=commit, deleting=preset)

    # ── Custom fields ────────────────────────────────────────────────────────

    @action("custom-fields", "Custom fields", "Custom fields and their options")
    def custom_fields(self) -> list[dict]:
        out = []
        for row in self._all(f"{API}/custom-fields/"):
            group = row.get("group") or {}
            out.append({
                "id": row.get("id"), "uuid": row.get("uuid"), "label": row.get("label"),
                "field_type": row.get("field_type"),
                "group": group.get("label") if isinstance(group, dict) else None,
                "group_id": group.get("id") if isinstance(group, dict) else None,
                "required": row.get("required"), "is_active": row.get("is_active"),
                "placeholder": row.get("placeholder"), "position": row.get("position"),
                "options": [opt.get("label") for opt in (row.get("options") or []) if opt.get("label")],
            })
        return out

    @action("custom-field-groups", "Custom fields", "Custom field groups")
    def custom_field_groups(self) -> list[dict]:
        return [
            {
                "id": r.get("id"), "uuid": r.get("uuid"), "label": r.get("label"),
                "is_active": r.get("is_active"), "position": r.get("position"),
                "total_custom_fields": r.get("total_custom_fields"),
            }
            for r in self._all(f"{API}/custom-fields/group/", {"entity_type": "property"})
        ]

    def resolve_field_group(self, group: Any) -> dict:
        name = str(group or "").strip()
        rows = self._all(f"{API}/custom-fields/group/", {"entity_type": "property"})
        hits = [
            r for r in rows
            if str(r.get("id")) == name or r.get("uuid") == name or _fold(r.get("label")) == _fold(name)
        ]
        if not hits:
            hits = [r for r in rows if name and _fold(name) in _fold(r.get("label"))]
        if len(hits) != 1:
            raise CRMError(f"{len(hits)} field groups match '{group}'." if hits else f"No field group titled '{group}'.")
        return hits[0]

    def resolve_custom_field(self, field: Any) -> dict:
        name = str(field or "").strip()
        rows = self._all(f"{API}/custom-fields/")
        hits = [
            r for r in rows
            if str(r.get("id")) == name or r.get("uuid") == name or _fold(r.get("label")) == _fold(name)
        ]
        if not hits:
            hits = [r for r in rows if name and _fold(name) in _fold(r.get("label"))]
        if len(hits) != 1:
            raise CRMError(f"{len(hits)} fields match '{field}'." if hits else f"No field titled '{field}'.")
        return hits[0]

    @action("create-custom-field-group", "Custom fields", "Make a field group")
    def create_custom_field_group(self, title: str, *, commit: bool = False) -> dict:
        body = {"entity_type": "property", "label": title, "is_active": True}
        return self._write("POST", f"{API}/custom-fields/group/", body, commit=commit)

    @action("update-custom-field-group", "Custom fields", "Rename a field group, change order, or turn it on or off")
    def update_custom_field_group(self, group: str, fields: Any = None, *, commit: bool = False) -> dict:
        row = self.resolve_field_group(group)
        body = _obj(fields, "fields")
        if not body:
            raise CRMError("Pass fields.")
        return self._write("PATCH", f"{API}/custom-fields/group/{_seg(row['id'])}/", body, commit=commit)

    @action("create-custom-field", "Custom fields", "Make a field. Types: text, text_input, url, boolean, number, phone, money, date, select, multiselect")
    def create_custom_field(
        self, label: str, field_type: str = "text", group_id: Any = None, options: Any = None,
        placeholder: str = "", required: bool = False, position: Any = None, group: str = "",
        *, commit: bool = False,
    ) -> dict:
        gid = group_id
        if group or (group_id not in (None, "") and not str(group_id).isdigit()):
            gid = self.resolve_field_group(group or group_id)["id"]
        body = custom_field_body(
            label=label, field_type=field_type, group_id=gid, options=_many(options),
            placeholder=placeholder, required=required is True or str(required).strip().lower() in ("1", "true", "yes"),
            position=None if position in (None, "") else int(position),
        )
        return self._write("POST", f"{API}/custom-fields/", body, commit=commit)

    @action("update-custom-field", "Custom fields", "Change a field")
    def update_custom_field(self, field_id: Any, fields: Any, *, commit: bool = False) -> dict:
        row = self.resolve_custom_field(field_id)
        return self._write("PATCH", f"{API}/custom-fields/{_seg(row['id'])}/", _obj(fields, "fields"), commit=commit)

    @action("add-field-option", "Custom fields", "Add a choice to a select field")
    def add_field_option(self, field_id: Any, label: str, *, commit: bool = False) -> dict:
        row = self.resolve_custom_field(field_id)
        return self._write("POST", f"{API}/custom-fields/{_seg(row['id'])}/option/", {"label": label}, commit=commit)

    # ── Sequences ────────────────────────────────────────────────────────────

    def _json_list(self, value: Any, name: str) -> list:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            value = json.loads(value) if value.strip() else []
        if not isinstance(value, list):
            raise CRMError(f"{name} must be a list.")
        return value

    def _sequence_uuid(self, value: Any, kind: str) -> str:
        text = str(value or "").strip()
        if not text:
            raise CRMError(f"Pass a {kind}.")
        if UUID.match(text):
            return text
        if kind == "column":
            return self.resolve_column(text)
        if kind == "board":
            return self.resolve("board", text)
        if kind == "task preset":
            return self.resolve("task preset", text)
        if kind == "tag":
            return self.resolve("tag", text)
        if kind == "list":
            return self.resolve("list", text)
        return text

    def _resolve_sequence_parts(self, items: list, *, actions: bool) -> list:
        out = []
        for item in items:
            if not isinstance(item, dict):
                raise CRMError("Each sequence condition or action must be an object.")
            row = json.loads(json.dumps(item))
            payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
            if payload.get("updated_to") and not UUID.match(str(payload.get("updated_to"))):
                field = str(payload.get("field") or "")
                if field == "column" or payload.get("label") == "card.moved":
                    payload["updated_to"] = self._sequence_uuid(payload["updated_to"], "column")
            if payload.get("task_preset"):
                payload["task_preset"] = self._sequence_uuid(payload["task_preset"], "task preset")
            values = payload.get("values")
            if isinstance(values, list) and payload.get("field") in ("tags_uuid", "lists_uuid"):
                kind = "tag" if payload.get("field") == "tags_uuid" else "list"
                payload["values"] = [self._sequence_uuid(v, kind) for v in values]
            if isinstance(values, dict):
                for key in ("board", "column"):
                    if values.get(key):
                        values[key] = self._sequence_uuid(values[key], key)
                for side in ("to", "from"):
                    block = values.get(side)
                    if isinstance(block, dict):
                        for key in ("board", "column"):
                            if block.get(key):
                                block[key] = self._sequence_uuid(block[key], key)
            meta = payload.get("meta")
            if isinstance(meta, dict) and isinstance(meta.get("boards"), list):
                meta["boards"] = [self._sequence_uuid(b, "board") for b in meta["boards"]]
            if payload:
                row["payload"] = payload
            if actions and not row.get("action"):
                raise CRMError("Each sequence action needs action.")
            if not actions and not row.get("condition"):
                raise CRMError("Each sequence condition needs condition.")
            out.append(row)
        return out

    def _sequence_brief(self, row: dict) -> dict:
        folder = row.get("folder") if isinstance(row.get("folder"), dict) else {}
        return {
            "uuid": row.get("uuid"),
            "title": row.get("title"),
            "is_active": row.get("is_active"),
            "trigger": row.get("trigger"),
            "folder": folder.get("title") or row.get("folder"),
            "conditions": row.get("conditions") or [],
            "actions": row.get("actions") or [],
            "runs": row.get("runs"),
        }

    @action("sequence-folders", "Sequences", "Sequence folders")
    def sequence_folders(self) -> list[dict]:
        return [{"uuid": r.get("uuid"), "title": r.get("title")} for r in self._all(f"{API}/sequence-folder/")]

    @action("sequences", "Sequences", "Sequences, optionally in one folder")
    def sequences(self, folder: str = "") -> list[dict]:
        rows = [self._sequence_brief(r) for r in self._all(f"{API}/sequence/")]
        if str(folder or "").strip():
            want = _fold(folder)
            rows = [r for r in rows if _fold(r.get("folder")) == want or r.get("folder") == folder]
        return rows

    @action("sequence", "Sequences", "One sequence, with trigger, conditions, and actions")
    def sequence(self, sequence: str) -> dict:
        uuid = self.resolve("sequence", sequence)
        return self._sequence_brief(self._get(f"{API}/sequence/{_seg(uuid)}/"))

    @action("sequence-catalog", "Sequences", "Triggers, conditions, and actions the account's sequences actually use")
    def sequence_catalog(self) -> dict:
        rows = self._all(f"{API}/sequence/")
        triggers: dict[str, int] = {}
        conditions: dict[str, int] = {}
        actions: dict[str, int] = {}
        action_shapes: dict[str, dict] = {}
        condition_shapes: dict[str, dict] = {}
        for row in rows:
            trig = str(row.get("trigger") or "")
            triggers[trig] = triggers.get(trig, 0) + 1
            for cond in row.get("conditions") or []:
                name = str(cond.get("condition") or "")
                conditions[name] = conditions.get(name, 0) + 1
                condition_shapes.setdefault(name, cond)
            for act in row.get("actions") or []:
                name = str(act.get("action") or "")
                actions[name] = actions.get(name, 0) + 1
                action_shapes.setdefault(name, act)
        return {
            "triggers_on_account": triggers,
            "builder_triggers": SEQUENCE_TRIGGERS,
            "conditions_on_account": conditions,
            "condition_examples": condition_shapes,
            "actions_on_account": actions,
            "action_examples": action_shapes,
            "create_body": ["title", "trigger", "conditions", "actions", "folder", "is_active"],
        }

    @action("create-sequence-folder", "Sequences", "Make a sequence folder")
    def create_sequence_folder(self, title: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/sequence-folder/", {"title": str(title).strip()}, commit=commit)

    @action("create-sequence", "Sequences",
            "Make a sequence, always saved switched off. trigger, folder, conditions, and actions. Turn it on "
            "afterwards with update-sequence")
    def create_sequence(
        self, title: str, trigger: str, folder: str, conditions: Any = None, actions: Any = None,
        is_active: bool = False, *, commit: bool = False,
    ) -> dict:
        body = {
            "title": str(title).strip(),
            "trigger": str(trigger).strip(),
            "folder": self.resolve("sequence folder", folder),
            "conditions": self._resolve_sequence_parts(self._json_list(conditions, "conditions"), actions=False),
            "actions": self._resolve_sequence_parts(self._json_list(actions, "actions"), actions=True),
            "is_active": False,
        }
        if not body["title"] or not body["trigger"]:
            raise CRMError("Pass title and trigger.")
        if not body["actions"]:
            raise CRMError("Pass at least one action.")
        extra = {"note": ("Saved switched off, so it won't run yet. Turning it on is a separate change: preview "
                          "update-sequence with is_active true once this one exists.")} if _on(is_active) else {}
        return self._write("POST", f"{API}/sequence/", body, commit=commit, **extra)

    @action("update-sequence", "Sequences",
            "Change a sequence. Turning it on is its own change: send is_active true alone")
    def update_sequence(self, sequence: str, fields: Any = None, *, commit: bool = False) -> dict:
        uuid = self.resolve("sequence", sequence)
        body = _obj(fields, "fields")
        if not body:
            raise CRMError("Pass fields.")
        if "folder" in body:
            body["folder"] = self.resolve("sequence folder", body["folder"])
        if "conditions" in body:
            body["conditions"] = self._resolve_sequence_parts(self._json_list(body["conditions"], "conditions"), actions=False)
        if "actions" in body:
            body["actions"] = self._resolve_sequence_parts(self._json_list(body["actions"], "actions"), actions=True)
        path = f"{API}/sequence/{_seg(uuid)}/"
        if "is_active" not in body:
            return self._write("PATCH", path, body, commit=commit)
        body["is_active"] = _on(body["is_active"])
        _hold_sequence_off("PATCH", path, body)
        if not body["is_active"]:
            return self._write("PATCH", path, body, commit=commit)
        # The approval covers what the sequence does right now. If someone edits it first, ask again.
        now = self._sequence_brief(self._get(path))
        acts_on = {k: now.get(k) for k in ("title", "trigger", "conditions", "actions")}
        return self._write("PATCH", path, body, commit=commit, acts_on=acts_on)

    @action("delete-sequence", "Sequences", "Delete a sequence")
    def delete_sequence(self, sequence: str, *, commit: bool = False) -> dict:
        uuid = self.resolve("sequence", sequence)
        return self._write("DELETE", f"{API}/sequence/{_seg(uuid)}/", commit=commit, deleting=sequence)

    # ── Owners and deals ─────────────────────────────────────────────────────

    @action("owner", "Owners", "One owner")
    def owner(self, owner_uuid: str) -> dict:
        return self._get(f"{API}/owner/{_seg(owner_uuid)}/")

    @action("owner-current", "Owners", "On a property already in the account, is this owner still current? Compares the name to Owner 1 and the other deed names, and the mailing to Owner 1. Does not write. Pass mailing_taken=free, or that owner's uuid, only after the mailing was checked. Omit it and a mailing change comes back as lookup")
    def owner_current(self, record: str, name: str, street: str = "", city: str = "", state: str = "", zip: str = "", mailing_taken: str = "") -> dict:
        from owner_current import decide

        mailing = {"street": street, "city": city, "state": state, "postal_code": zip} if str(street or "").strip() else None
        taken = None if not str(mailing_taken or "").strip() else str(mailing_taken).strip()
        return decide(self.record(record), name, mailing, taken)

    @action("update-owner", "Owners", "Change an owner's name, company, or mailing address. On a property already in the account, call owner-current first. Send a mailing only when that action is update")
    def update_owner(self, owner_uuid: str, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/owner/{_seg(owner_uuid)}/update/", _obj(fields, "fields"), commit=commit)

    @action("add-phones", "Owners", "Add or update phones. phones: numbers, or [{number, type, status, tags}]")
    def add_phones(self, owner_uuid: str, phones: Any, *, commit: bool = False) -> dict:
        rows = phones if isinstance(phones, list) else _many(phones)
        body = {"phones": [p if isinstance(p, dict) else {"number": p} for p in rows]}
        if any(len(re.sub(r"\D", "", str(p.get("number") or ""))) < 10 for p in body["phones"]):
            raise CRMError("Every phone needs all ten digits. Agents only see the last four, so the operator has to type it.")
        return self._write("POST", f"{API}/owner/{_seg(owner_uuid)}/upsert-phones/", body, commit=commit)

    @action("add-emails", "Owners", "Add emails to an owner")
    def add_emails(self, owner_uuid: str, emails: Any, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/owner/{_seg(owner_uuid)}/upsert-emails/", {"emails": _many(emails)}, commit=commit)

    @action("add-owner-note", "Owners", "Post to an owner's message board")
    def add_owner_note(self, owner_uuid: str, message: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/owner/{_seg(owner_uuid)}/message/", {"message": message, "owner": owner_uuid}, commit=commit)

    @action("deals", "Deals", "Deals in the account")
    def deals(self, limit: int = 50, offset: int = 0) -> dict:
        got = self._get(f"{API}/deal/", {"limit": min(int(limit), 200), "offset": int(offset)})
        return {"count": got.get("count"), "deals": _rows(got)}

    @action("create-deal", "Deals", "Make a deal. body needs deal_type, post_contract_status, initial_investment")
    def create_deal(self, record: str, body: Any, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/deal/", {**_obj(body, "body"), "prop": self.resolve_record(record)}, commit=commit)

    @action("update-deal", "Deals", "Change a deal")
    def update_deal(self, deal_uuid: str, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/deal/{_seg(deal_uuid)}/", _obj(fields, "fields"), commit=commit)

    # ── SiftMap ──────────────────────────────────────────────────────────────

    @action("map-filters", "SiftMap", "Saved SiftMap filters")
    def map_filters(self) -> list[dict]:
        payload = self._call("GET", "/filters/", base="map", params={"scope": "account", "page_size": 100, "is_active": "true"})
        return [{"id": r.get("id"), "name": r.get("name"), "favorite": bool(r.get("is_favorite")),
                 "auto_add": bool(r.get("auto_add_enabled"))} for r in _rows(payload)]

    @action("map-filter", "SiftMap", "One saved SiftMap filter")
    def map_filter(self, filter_id: Any) -> dict:
        return self._call("GET", f"/filters/{_seg(filter_id)}/", base="map")

    @action("create-map-filter", "SiftMap", "Save a SiftMap filter. auto_add keeps adding matches and spending usage, so it needs limit and limit_type (hourly, daily, weekly, monthly)")
    def create_map_filter(self, name: str, filter_data: Any, auto_add: Any = False, limit: Any = None, limit_type: str = "", *, commit: bool = False) -> dict:
        data = _obj(filter_data, "filter_data")
        body = map_filter_body(name=name, filter_data=data, auto_add=_flag(auto_add))
        if _flag(auto_add) and not (_int(limit) and limit_type):
            raise CRMError("auto_add needs limit and limit_type, so it cannot add without end. Example: limit 50, limit_type weekly.")
        if _int(limit):
            body.update(limit=_int(limit), limit_type=limit_type or None)
        return self._write("POST", "/filters/", body, commit=commit, base="map", **_filter_warning(data.get("filters")))

    @action("update-map-filter", "SiftMap", "Change a SiftMap filter")
    def update_map_filter(self, filter_id: Any, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"/filters/{_seg(filter_id)}/", _obj(fields, "fields"), commit=commit, base="map")

    @action("delete-map-filter", "SiftMap", "Delete a SiftMap filter")
    def delete_map_filter(self, filter_id: Any, *, commit: bool = False) -> dict:
        return self._write("DELETE", f"/filters/{_seg(filter_id)}/", commit=commit, base="map")

    @action("map-filter-keys", "SiftMap", "DataSift's list of SiftMap filter keys. Read it before building a filter")
    def map_filter_keys(self) -> str:
        return SIFTMAP_FILTERS.read_text(encoding="utf-8")

    @action("record-filter-keys", "Records", "Records-page filter keys for properties already in the account. Read it before building a records filter")
    def record_filter_keys(self) -> str:
        return RECORDS_FILTERS.read_text(encoding="utf-8")

    # SiftMap needs a world polygon when searching by property ids (same as the map UI).
    _MAP_WORLD = (
        {"lat": -90, "lon": -180}, {"lat": -90, "lon": 180},
        {"lat": 90, "lon": 180}, {"lat": 90, "lon": -180}, {"lat": -90, "lon": -180},
    )

    def _map_body(self, query: dict) -> dict:
        body = {k: v for k, v in query.items() if k in ("addresses", "polygon", "filters") and v}
        if not body:
            raise CRMError("query needs addresses, polygon, or filters.")
        # Fuzzy type=address without a polygon returns unrelated rows — prefer ids / zip / county.
        addrs = body.get("addresses") or []
        if addrs and all(isinstance(a, dict) and a.get("type") == "ids" for a in addrs):
            body.setdefault("polygon", list(self._MAP_WORLD))
            body.setdefault("filters", {})
            body.setdefault("with_boundaries", False)
        return body

    def map_query(self, query: Any) -> dict:
        """The normalized SiftMap search, or {"pending": pick-list} when a neighborhood is ambiguous."""
        incoming = dict(_obj(query, "query"))
        ask = incoming.pop("ask", None)
        if isinstance(ask, dict):
            incoming = {**ask, **incoming}
        pending = self._resolve_neighborhoods(incoming)
        return {"pending": pending} if pending is not None else {"query": normalize_map_query(incoming)}

    def map_page(self, query: dict, size: int, offset: int) -> dict:
        """One raw page of a normalized SiftMap search. result_index is the 1-based first row."""
        body = {**self._map_body(query), "size": max(1, min(int(size), 100)), "result_index": int(offset) + 1}
        got = self._call("POST", "/properties/search/", body=body, base="map")
        return {"total": got.get("total_results") if isinstance(got, dict) else None, "rows": _rows(got)}

    def mark_fetched(self, rows: list[dict]) -> None:
        """Search rows the server marked opened this period cost nothing to open again under a detail budget."""
        for row in rows or ():
            number = _int(row.get("id") or row.get("dataflik_id")) if isinstance(row, dict) else None
            if number and row.get("fetched_this_period") is True:
                self._already_fetched.add(number)

    def _map_rows(self, query: dict, limit: Any, offset: Any) -> dict:
        body = self._map_body(query)
        body.update(size=max(1, min(_int(limit) or 10, 25)), result_index=max(1, (_int(offset) or 0) + 1))
        got = self._call("POST", "/properties/search/", body=body, base="map")
        keep = (
            "id", "address", "county", "bedrooms", "bathrooms", "squareFeet", "estimatedValue",
            "equityPercent", "absenteeOwner", "mlsActive", "mlsListed", "mlsPending", "mlsSold",
            "mlsListingPrice", "latitude", "longitude", "saved", "saved_uuid", "fetched_this_period",
        )
        rows = [{k: r.get(k) for k in keep if r.get(k) is not None} for r in _rows(got)]
        if _DETAIL_REMAINING.get() is not None:
            for row in rows:
                number = _int(row.get("id"))
                if number and row.get("fetched_this_period") is True:
                    self._already_fetched.add(number)
        return {"total": got.get("total_results"), "shown": len(rows), "properties": rows, **_filter_warning(query.get("filters"))}

    def _resolve_neighborhoods(self, query: dict) -> dict | None:
        """County first, then the Pro Advanced Geography neighborhood autocomplete.

        Returns a pick-list when more than one county name matches. None when the
        query is ready to search, with filters.neighborhoods set to the exact names.
        """
        filters = dict(query.get("filters") or {})
        names_in = []
        for container in (query, filters):
            for key in ("neighborhood", "neighborhoods"):
                names_in.extend(_hood_typed(container.pop(key, None)))
        if not names_in:
            query["filters"] = filters
            return None
        county = str(query.get("county") or filters.get("county") or "").strip()
        state = str(query.get("state") or filters.get("state") or "").strip().upper()
        addresses = query.get("addresses") or []
        if addresses:
            if len(addresses) != 1 or not isinstance(addresses[0], dict) or addresses[0].get("type") != "county":
                raise CRMError("Choose one county as the search area before selecting a neighborhood.")
            area = addresses[0]
            area_name = str(area.get("search") or "").strip()
            area_state = str(area.get("state") or "").strip().upper()
            if (county and area_name and _fold(county).removesuffix(" county") != _fold(area_name).removesuffix(" county")
                    or state and area_state and state != area_state):
                raise CRMError("The search area and neighborhood county differ. Choose one county and state.")
            county, state = county or area_name, state or area_state
            query.pop("addresses")  # rebuild the county area, including any ZIP narrowing
        if not county or not state:
            raise CRMError(
                "Set the county on the SiftMap search first. "
                "Advanced Geography neighborhoods only exist inside a county. "
                "Pass county and state, then the neighborhood name."
            )
        found = self._finder_county(county, state)
        rows = _finder_items(self._finder_get(f"{FINDER}/counties/neighborhoods/", {"fips": str(found["code"])}))
        catalog = []
        for row in rows:
            name = str(row.get("name") or "").strip()
            if name and name not in catalog:
                catalog.append(name)
        if not catalog:
            raise CRMError(f"DataSift has no neighborhoods for {found.get('name') or county}.")
        picked: list[str] = []
        choices: list[str] = []
        for name in names_in:
            hits = neighborhood_matches(name, catalog)
            if len(hits) == 1:
                if hits[0] not in picked:
                    picked.append(hits[0])
            elif hits:
                for hit in hits:
                    if hit not in choices:
                        choices.append(hit)
            else:
                raise CRMError(
                    f"No neighborhood matching '{name}' in {found.get('name') or county}. "
                    "The names are the same list Sold Properties uses."
                )
        if choices:
            return {
                "county": f"{found.get('name') or county}, {found.get('state') or state.upper()}",
                "typed": names_in,
                "neighborhoods": choices[:12],
                "match_count": len(choices),
                "note": (
                    "County is set. These are the neighborhood names that match. "
                    "They are the same names Sold Properties uses. Pick one and search again."
                ),
            }
        filters["neighborhoods"] = json.dumps(picked)
        filters["neighborhoods_mode"] = filters.get("neighborhoods_mode") or "include"
        query["county"] = re.sub(r"\s+county$", "", str(found.get("name") or county), flags=re.I)
        query["state"] = state
        query["filters"] = filters
        return None

    @action(
        "map-search",
        "SiftMap",
        "Nationwide count/search. Pass zip/county/state plus filters, or plain keys: absentee, senior, vacant, probate, flip, sold_within_months, property_type. "
        "A neighborhood needs county and state first, then neighborhood with the start of the name. "
        "That reads the county neighborhood list (the same names Sold Properties uses) and searches Pro Advanced Geography with the exact name. "
        "Several matches come back as names to pick from, not a count. Returns total. Free. Do not use map-detail to count.",
    )
    def map_search(self, query: Any, limit: int = 10, offset: int = 0) -> dict:
        prepared = self.map_query(query)
        if "pending" in prepared:
            return prepared["pending"]
        normalized = prepared["query"]
        found = self._map_rows(normalized, limit, offset)
        found["applied"] = {
            "addresses": normalized.get("addresses") or [],
            "filters": normalized.get("filters") or {},
        }
        return found

    @action("map-autocomplete", "SiftMap", "Address suggestions with SiftMap property ids (dataflik_id)")
    def map_autocomplete(self, search: str, limit: int = 10) -> list[dict]:
        got = self._call("POST", "/properties/search-autocomplete/", body={"search": search, "limit": max(1, min(int(limit), 25))}, base="map")
        return _rows(got)

    @action("place-lookup", "SiftMap", "Which state and county a ZIP, city, county or neighborhood is in, with the county FIPS. Free. Several matches mean ask which one.")
    def place_lookup(self, place: str, state: str = "") -> dict:
        return resolve_place(self, place, state)

    @action("map-find", "SiftMap", "Find one address in SiftMap, to get its property id")
    def map_find(self, address: str) -> dict:
        """Autocomplete → id search. Do not fuzzy-search type=address (returns neighbors)."""
        suggestions = self.map_autocomplete(address, limit=5)
        ids: list[str] = []
        for row in suggestions:
            if not isinstance(row, dict):
                continue
            pid = row.get("dataflik_id") or row.get("id") or row.get("property_id")
            if pid is not None:
                ids.append(str(pid))
        if not ids:
            # Street-only retry — full city/zip strings sometimes return empty autocomplete.
            street = (address or "").split(",")[0].strip()
            if street and street != address:
                for row in self.map_autocomplete(street, limit=5):
                    if not isinstance(row, dict):
                        continue
                    pid = row.get("dataflik_id") or row.get("id") or row.get("property_id")
                    if pid is not None:
                        ids.append(str(pid))
        if not ids:
            return {"total": 0, "shown": 0, "properties": [], "note": "No SiftMap autocomplete match."}
        return self._map_rows({"addresses": [{"type": "ids", "search": i} for i in ids[:5]]}, 5, 0)

    @action("map-filter-search", "SiftMap", "What a saved SiftMap filter matches right now, with the total")
    def map_filter_search(self, filter_id: Any, limit: int = 10, offset: int = 0) -> dict:
        saved = self.map_filter(filter_id)
        data = saved.get("filter_data") or {}
        return {"filter": saved.get("name"), **self._map_rows(_obj(data, "filter_data"), limit, offset)}

    @action("map-detail", "SiftMap", "Open SiftMap property details. One call is one pull: pass one id or a list. Under this agent's detail_opens_per_pull it opens with no confirm code. The next call starts over. COSTS ONE PROPERTY USAGE each, or credits, unless already owned or opened this period")
    def map_detail(self, property_id: Any, *, commit: bool = False) -> dict:
        numbers = _detail_ids(property_id)
        path, body = f"{API}/property-usage/view/", {"dataflik_id": numbers[0], "dataflik_ids": numbers}
        if not commit:
            try:
                usage = self.usage_left()
            except (CRMError, DataSiftAuthError):
                usage = {"note": "Usage balance unavailable for this key. The open still runs, and DataSift stops it if the allowance is gone and Auto-use is off."}
            return {"commit": False, "risk": "confirm", "method": "POST", "path": path, "body": body, "usage": usage,
                    "count": len(numbers),
                    "cost": "One property usage each, or credits if the allowance is gone. Free if already in the account "
                            "or opened this month. A record added before January 2026 may be charged again."}
        allowance = _DETAIL_REMAINING.get()
        if allowance is not None:
            # Only a current server response can establish that a detail was already opened.
            # A CRM UUID or a model-supplied "saved" flag is not a spending grant.
            required = len(set(numbers) - self._already_fetched)
            if required and not allowance.take(required):
                if allowance.refusal():
                    raise CRMError(f"No property usage: {allowance.refusal()}. Nothing was opened.")
                raise CRMError("SiftMap detail needs property usage beyond this assignment's approval. "
                               "Ask the specialist directly and approve property usage for this pull.")
        opened: list[dict] = []
        last_meter: dict = {}
        for number in numbers:
            one = {"dataflik_id": number}
            try:
                meter = self._call("POST", path, body=one)
            except (CRMError, DataSiftAuthError) as e:
                meter = {"out_of_usage": False, "note": f"usage meter skipped: {e}"}
            if isinstance(meter, dict) and meter.get("out_of_usage") is True:
                done = f"Opened {len(opened)} of {len(numbers)}. " if opened else ""
                raise CRMError(done + OUT_OF_USAGE)
            last_meter = meter if isinstance(meter, dict) else {}
            try:
                detail = self._call("GET", f"/properties/detail/{number}/", base="map")
            except CRMError as e:
                raise CRMError(f"The usage was counted, but the details did not load. Opening it again this period is free. {e}") from e
            if isinstance(detail, dict):
                detail = {**detail, "id": detail.get("id") or number}
            opened.append(detail if isinstance(detail, dict) else {"id": number, "detail": detail})
        charged = {k: last_meter.get(k) for k in ("usage_consumed", "usage_used", "usage_limit", "credits_consumed", "credits_remaining", "usage_state", "note") if k in last_meter}
        if len(opened) == 1:
            return {"commit": True, "charged": charged, "detail": opened[0]}
        return {"commit": True, "count": len(opened), "charged": charged, "details": [_detail_brief(row) for row in opened]}

    @action("add-from-map", "SiftMap", "Add SiftMap properties to the account. COSTS USAGE, or credits; the preview shows the quote")
    def add_from_map(self, ids: Any, lists: Any = None, tags: Any = None, *, commit: bool = False) -> dict:
        body = {"ids": _many(ids), "lists": _many(lists), "tags": _many(tags), "replace_owners": False}
        if not body["ids"]:
            raise CRMError("Name the SiftMap property ids.")
        quote = self._call("POST", "/properties/add-properties/quote/", body=body, base="map")
        if _int((quote or {}).get("blocked_count")):
            raise CRMError(f"{quote['blocked_count']} of these cannot be added. {OUT_OF_USAGE}")
        # The quote is part of the confirm code, so an OK given for one price does not cover another.
        price = {k: (quote or {}).get(k) for k in ("billable", "cost")}
        return self._write("POST", "/properties/add-properties/", body, commit=commit, base="map", quote=quote, price=price)

    # ── Account ──────────────────────────────────────────────────────────────

    @action("me", "Account", "Who the API key belongs to")
    def me(self) -> Any:
        return self._get(f"{API}/user/")

    @action("api-rate-status", "Account", "How many DataSift API calls we used in the last minute and hour")
    def api_rate_status(self) -> dict:
        return DEFAULT_RATE_BUDGET.status()

    @action("usage", "Account", "Property usage left, credits, and whether Auto Use and Auto Add are on")
    def usage_left(self) -> dict:
        # GET account/details is what the docs name, and a valid Open API key gets 401
        # "credentials were not provided" from it. POST upload/usage returns the same
        # property_usage object and accepts this key. credits/settings is Auto Use only.
        try:
            got = self._call("POST", f"{API}/upload/usage/", body={})
        except DataSiftAuthError as exc:
            return {"note": str(exc)}
        usage = (got or {}).get("property_usage") if isinstance(got, dict) else None
        usage = usage if isinstance(usage, dict) else {}
        if not usage:
            return {"note": "DataSift did not report a usage balance for this account."}
        if usage.get("usage_state") == "reached_blocked":
            return {**usage, "note": OUT_OF_USAGE}
        return usage

    @action("usage-history", "Account", "What used property usage, and who. Dates like 2026-12-01")
    def usage_history(self, start_date: str = "", end_date: str = "", limit: int = 50, offset: int = 0) -> dict:
        params = {"start_date": start_date, "end_date": end_date, "limit": min(int(limit), 100), "offset": int(offset)}
        got = self._get(f"{API}/property-usage/history/", {k: v for k, v in params.items() if v != ""})
        return {"count": got.get("count") if isinstance(got, dict) else None, "events": _rows(got)}

    @action("calls", "Account", "Calls logged on one day. day like 2026-12-09")
    def calls(self, day: str, timezone: str = "America/New_York") -> dict:
        zone, utc = ZoneInfo(timezone), ZoneInfo("UTC")
        date = datetime.fromisoformat(day).date()
        ends = [datetime.combine(date, t, zone).astimezone(utc).strftime("%Y-%m-%dT%H:%M:%SZ") for t in (clock.min, clock(23, 59, 59))]
        params: dict = {"limit": 100, "query": json.dumps({"must": {"timestamp": ends, "any_event_type": "owner.call.made"}})}
        count, more = 0, None
        for _ in range(20):
            got = self._get(f"{API}/property/logs/", params)
            count += len(_rows(got))
            more = got.get("next_cursor") if isinstance(got, dict) else None
            if not more or not _rows(got):
                break
            params["cursor"] = more
        return {"day": day, "calls": count, **({"warning": "There are more. This stopped at 2,000."} if more and count >= 2000 else {})}

    @action("activity", "Account", "Recent imports, exports, and bulk jobs")
    def activity(self, limit: int = 20) -> list[dict]:
        return _rows(self._get(f"{API}/activity/", {"limit": min(int(limit), 100), "ordering": "-created"}))

    # ── Market Finder and Sold Properties ────────────────────────────────────
    # Routes: developers.datasift.ai Market Map, Buy Box, Sold Properties.
    # Query names are not in the spec (parameters: []). They are the ones the
    # app sends, proven on this key: county is fips, a page is offset+limit,
    # a buy-box bound is the same key twice, a sold month is dates repeated,
    # property type is propertyTypes[] with the full group name.

    def _finder_get(self, path: str, params: dict | list[tuple] | None = None) -> Any:
        return self._call("GET", path, params=params or None, pace=False)

    def _finder_query(self, pairs: list[tuple], property_types: Any = "") -> dict | list[tuple]:
        types = finder_property_types(property_types)
        if not types:
            return dict(pairs)
        out = list(pairs)
        for name in types:
            out.append(("propertyTypes[]", name))
        return out

    def _finder_pairs(self, path: str, pairs: list[tuple]) -> Any:
        qs = urllib.parse.urlencode(pairs)
        return self.request(f"{path}?{qs}" if qs else path, pace=False)

    def _finder_state(self, state: str) -> dict:
        raw = str(state or "").strip()
        wanted = raw.upper()
        rows = _finder_items(self._finder_get(f"{FINDER}/states/", {}))
        match = next(
            (r for r in rows if str(r.get("abbreviation") or "").upper() == wanted or str(r.get("name") or "").casefold() == raw.casefold()),
            None,
        )
        if not match or not match.get("code"):
            raise CRMError(f"DataSift has no state {state}.")
        return match

    def _finder_county(self, county: str, state: str) -> dict:
        state = str(state or "").strip().upper()
        if len(state) != 2:
            raise CRMError("Name the state as two letters, like NC.")
        wanted = re.sub(r"\s+county$", "", str(county or "").strip(), flags=re.I).casefold()
        if not wanted:
            raise CRMError("Name the county.")
        rows = _finder_items(self._finder_get(f"{FINDER}/counties/", {"state": state}))
        match = next((r for r in rows if re.sub(r"\s+county$", "", str(r.get("name") or ""), flags=re.I).casefold() == wanted), None)
        if not match or not match.get("code"):
            raise CRMError(f"DataSift has no county named {county} in {state}.")
        return match

    def _finder_places(self, fips: str, group: str, names: dict | None = None, *, strict=False,
                       full=False, property_types: Any = "") -> tuple[list[dict], int | None]:
        rows: list[dict] = []
        total = None
        offset = 0
        while offset < 600:
            page = self._finder_get(
                f"{FINDER}/paginated/",
                self._finder_query(
                    [("fips", fips), ("geo_group", group), ("offset", offset), ("limit", 100)],
                    property_types,
                ),
            )
            if not isinstance(page, dict) or not isinstance(page.get("data"), list):
                break
            if strict and (type(page.get("total")) is not int or total is not None and page["total"] != total
                           or not all(isinstance(r, dict) for r in page["data"])
                           or offset + len(page["data"]) > page["total"]):
                raise CRMError("Market Finder did not return a stable geography count.")
            if total is None and isinstance(page.get("total"), int):
                total = page["total"]
            batch = page["data"]
            rows.extend(r for r in batch if isinstance(r, dict))
            offset += len(batch)
            if not batch or (total is not None and offset >= total):
                break
        ranked = sorted((_place_row(r, names, full=full) for r in rows),
                        key=lambda r: (-(r.get("investor_transactions") or 0), str(r.get("name") or "")))
        return ranked, total

    def zip_activity(self, county: str, state: str, *, sold: bool, last_months: int | None = None,
                     months=None, filters: dict | None = None, property_types: Any = "") -> dict:
        """Full ZIP universe for an assignment. Never use the top-N display or count address rows as investors."""
        found = self._finder_county(county, state)
        fips = str(found["code"])
        if not re.fullmatch(r"[0-9]{5}", fips):
            raise CRMError("The county lookup did not return a county FIPS.")
        scope = {"county": found["name"], "state": state.upper(), "fips": fips}
        # Sold Properties keeps the full ZIP list. Market Finder weather can filter by type.
        places, total = self._finder_places(
            fips, "zip", strict=True, full=not sold, property_types="" if sold else property_types,
        )
        zips = [str(p.get("name") or "").strip() for p in places]
        if (not total or len(set(zips)) != total or len(places) != total
                or any(not re.fullmatch(r"[0-9]{5}", z) for z in zips)):
            raise CRMError(f"Could not verify the county ZIP list ({len(set(zips))} unique of {total}).")
        scope["zip_count"] = total
        if not sold:
            if months or filters or last_months not in (None, 6):
                raise CRMError("Market Finder uses its own six-month window. Use Sold Properties for custom dates.")
            chosen = finder_property_types(property_types)
            scope.update(window="Market Finder: last six completed months", last_months=6)
            if chosen:
                scope["property_types"] = chosen
            return {"scope": scope, "rows": [dict(zip=z, **{k: v for k, v in p.items() if k not in ("name", "code")})
                                             for z, p in zip(zips, places, strict=True)]}
        if total > 200:
            raise CRMError(f"County has {total} ZIPs, beyond the 200 ZIP verification limit. No partial ranking.")
        if {"zips", "zip_codes", "months", "dates", "fips", "state", "county"} & set(filters or {}):
            raise CRMError("The comparison must use the entire county and the same dates for every ZIP.")
        query = self._sold_window(fips, scope, last_months, months, filters)

        def investor_count(pairs):
            # Repeated dates and a single zip_codes pair. Use normal pacing and read retries for fan-out.
            payload = self._call("GET", f"{FINDER}/back-testing/conversion/", params=pairs)
            selected = payload.get("selectedTotals") if isinstance(payload, dict) else None
            count = selected.get("investorTransactions") if isinstance(selected, dict) else None
            if type(count) not in (float, int) or count < 0 or isinstance(count, float) and not count.is_integer():
                raise CRMError("Sold Properties returned no verified investor transaction count.")
            return int(count)

        county_total = investor_count(query["pairs"])
        rows = []
        for code in zips:
            count = investor_count([*query["pairs"], ("zip_codes", code)])
            rows.append({"zip": code, "investor_transactions": count})
        actual = sum(row["investor_transactions"] for row in rows)
        scope["investor_transactions"] = county_total
        if actual != county_total:
            scope["zip_sum"] = actual
            scope["note"] = (
                f"Per-ZIP totals ({actual}) differ from county total ({county_total}) "
                f"by {abs(county_total - actual)} (sales without a ZIP or spanning ZIPs)."
            )
        return {"scope": scope, "rows": rows}

    def _sold_window(self, fips: str, scope: dict, last_months: int | None, months, filters: dict | None) -> dict:
        """The Sold Properties query for exactly these months. Updates scope with the months used."""
        available = self._finder_get(f"{FINDER}/back-testing/filters/", {"product_type": "INVESTOR"})
        dates = available.get("dates") if isinstance(available, dict) else None
        if not isinstance(dates, list) or not dates or not all(
            isinstance(d, str) and re.fullmatch(r"\d{4}-(?:0[1-9]|1[012])-01", d) for d in dates
        ):
            raise CRMError("Sold Properties did not return a usable month list.")
        dates = sorted(set(dates))
        if last_months is not None:
            if months or type(last_months) is not int or not 1 <= last_months <= len(dates):
                raise CRMError(f"Choose exact months or a lookback within the {len(dates)} available months.")
            months = dates[-last_months:]
            indices = [int(d[:4]) * 12 + int(d[5:7]) for d in months]
            if indices[-1] - indices[0] + 1 != last_months:
                raise CRMError("Sold Properties is missing a month inside the requested window.")
        query = sold_property_query(fips=fips, dates=dates, months=months, **(filters or {}))
        chosen = sorted(query["applied"]["dates"])
        scope.update(months=chosen, filters=filters or {})
        # An equally long but older set of explicit dates is not the latest N months.
        indices = [int(d[:4]) * 12 + int(d[5:7]) for d in chosen]
        if chosen == dates[-len(chosen):] and indices[-1] - indices[0] + 1 == len(chosen):
            scope["last_months"] = len(chosen)
        return query

    def neighborhood_activity(self, county: str, state: str, property_types: Any = "") -> dict:
        """Every Market Finder neighborhood in a county, with every metric column."""
        found = self._finder_county(county, state)
        fips = str(found["code"])
        hood_list = _finder_items(self._finder_get(f"{FINDER}/counties/neighborhoods/", {"fips": fips}))
        names = {str(r.get("code") or r.get("id")): str(r.get("name"))
                 for r in hood_list if (r.get("code") or r.get("id")) and r.get("name")}
        places, total = self._finder_places(
            fips, "neighborhood", names, strict=True, full=True, property_types=property_types,
        )
        codes = [p.get("code") for p in places]
        if not total or len(places) != total or len(set(codes)) != total:
            raise CRMError(f"Could not verify the county neighborhood list ({len(set(codes))} unique of {total}).")
        scope = {"county": found["name"], "state": state.upper(), "fips": fips, "neighborhood_count": total,
                 "window": "Market Finder: last six completed months", "last_months": 6}
        chosen = finder_property_types(property_types)
        if chosen:
            scope["property_types"] = chosen
        return {"scope": scope, "rows": [{"neighborhood": p["name"], **{k: v for k, v in p.items() if k != "name"}}
                                         for p in places]}

    def sold_table(self, county: str, state: str, *, last_months: int | None = None, months=None,
                   filters: dict | None = None, cap: int = MAX_ROWS) -> dict:
        """Every Sold Properties sale row (the address table) for a county and window. Raw rows, all pages."""
        found = self._finder_county(county, state)
        fips = str(found["code"])
        if {"months", "dates", "fips", "state", "county"} & set(filters or {}):
            raise CRMError("Pass months or last_months beside filters, not inside them.")
        scope = {"county": found["name"], "state": state.upper(), "fips": fips}
        query = self._sold_window(fips, scope, last_months, months, filters)
        rows: list[dict] = []
        total, page, seen = None, 1, set()
        while total is None or len(rows) < total:
            got = self._finder_pairs(f"{FINDER}/back-testing/properties/", [*query["pairs"], ("limit", 500), ("page", page)])
            items = got.get("items") if isinstance(got, dict) else None
            count = got.get("total") if isinstance(got, dict) else None
            if type(count) is not int or not isinstance(items, list) or total is not None and count != total:
                raise CRMError("Sold Properties did not return a stable sale count.")
            total = count
            if total > cap:
                raise CRMError(f"{total} sales is over the {cap}-row limit. Narrow the months or filters.")
            if not items and len(rows) < total:
                raise CRMError(f"Sold Properties stopped at {len(rows)} of {total} sales.")
            for item in items:
                key = item.get("transaction_id") if isinstance(item, dict) else None
                if key is None or key in seen:
                    raise CRMError("Sold Properties repeated or omitted a sale ID.")
                seen.add(key)
                rows.append(item)
            page += 1
        scope["sales"] = total
        return {"scope": scope, "rows": rows}

    @action("market-finder", "Market Finder", "County market health: investor sales, prices, DOM, inventory, strength, top zips and neighborhoods, and the recommended buy box match. Optional property_types filters the card and the ZIP/neighborhood tables. Not doors per deal. Not a SiftMap count.")
    def market_finder(self, county: str, state: str, top: int = 8, property_types: str = "") -> dict:
        found = self._finder_county(county, state)
        fips = str(found["code"])
        show = max(1, min(_int(top) or 8, 25))
        chosen = finder_property_types(property_types)
        summary = self._finder_get(f"{FINDER}/metrics/", self._finder_query([("fips", fips)], chosen))
        types = _finder_items(self._finder_get(f"{FINDER}/metrics/property-types/", {"fips": fips}))
        zips, zip_total = self._finder_places(fips, "zip", property_types=chosen)
        hood_list = _finder_items(self._finder_get(f"{FINDER}/counties/neighborhoods/", {"fips": fips}))
        names = {str(r.get("code") or r.get("id")): str(r.get("name")) for r in hood_list if (r.get("code") or r.get("id")) and r.get("name")}
        hoods, hood_total = self._finder_places(fips, "neighborhood", names, property_types=chosen)
        buy_box: dict = {}
        try:
            recs = _finder_items(self._finder_get(f"{FINDER}/buy-box/recommendations/", {"fips": fips}))
            rec = recs[0] if recs else {}
            pairs = [("fips", fips)]
            bounds = {}
            for key, low, high in (
                ("year_built", "year_built_low", "year_built_high"),
                ("property_value", "property_value_low", "property_value_high"),
                ("bedrooms_count", "bedrooms_count_low", "bedrooms_count_high"),
                ("bath_count", "bath_count_low", "bath_count_high"),
                ("living_area_sqft", "living_area_sqft_low", "living_area_sqft_high"),
            ):
                if rec.get(low) is None or rec.get(high) is None:
                    continue
                pairs.append((key, rec[low]))
                pairs.append((key, rec[high]))
                bounds[key] = [_num(rec[low]), _num(rec[high])]
            match = self._finder_pairs(f"{FINDER}/buy-box/metrics/", pairs) if len(pairs) > 1 else {}
            buy_box = {
                "ranges": bounds,
                "match_percent": None if not isinstance(match, dict) else match.get("buyBoxMatch"),
                "properties": None if not isinstance(match, dict) else _num(match.get("totalCount")),
                "investor_properties": None if not isinstance(match, dict) else _num(match.get("investorCount")),
            }
        except CRMError as exc:
            buy_box = {"note": str(exc)}
        return {
            "product": "Market Finder",
            "market": f"{found.get('name')}, {found.get('state') or state.upper()}",
            "fips": fips,
            "window": "DataSift's market window (investor transactions are the last six completed months)",
            "property_types_filter": chosen,
            "summary": _metric_brief(summary if isinstance(summary, dict) else {}),
            "property_types": [_type_brief(r) for r in types],
            "zip_count": zip_total if zip_total is not None else len(zips),
            "zips": zips[:show],
            "neighborhood_count": hood_total if hood_total is not None else len(hoods),
            "neighborhoods": hoods[:show],
            "buy_box": buy_box,
            "not_doors_per_deal": "Buy box match_percent is the share of this county inside the recommended ranges. Doors per deal is the doors_to_deal skill.",
        }

    @action(
        "sold-properties",
        "Sold Properties",
        "Investor-sale back-test. Filters: months, zips, neighborhoods, property_types, exclude_property_types, "
        "distressors (OR), equity_min/max, beds_min/max, baths_min/max, value_min/max, year_built_min/max, "
        "lot_sqft_min/max, in_my_records. Leave county blank for the whole state. Returns totals, score bands, "
        "and sale rows with the property address. Buyer and seller names are not included. "
        "Score bands are a result, not a request filter.",
    )
    def sold_properties(
        self,
        state: str,
        county: str = "",
        zips: str = "",
        neighborhoods: str = "",
        months: str = "",
        property_types: str = "",
        exclude_property_types: str = "",
        distressors: str = "",
        equity_min: Any = None,
        equity_max: Any = None,
        beds_min: Any = None,
        beds_max: Any = None,
        baths_min: Any = None,
        baths_max: Any = None,
        value_min: Any = None,
        value_max: Any = None,
        year_built_min: Any = None,
        year_built_max: Any = None,
        lot_sqft_min: Any = None,
        lot_sqft_max: Any = None,
        in_my_records: Any = None,
        top: Any = None,
    ) -> dict:
        county_name = re.sub(r"\s+county$", "", str(county or "").strip(), flags=re.I)
        if county_name and county_name.casefold() not in {"all", "any", "statewide", "state"}:
            try:
                found = self._finder_county(county, state)
            except CRMError as exc:
                state_row = self._finder_state(state)
                labels = {
                    str(state_row.get("name") or "").casefold(),
                    str(state_row.get("abbreviation") or "").casefold(),
                }
                if county_name.casefold() not in labels:
                    raise exc
                found = state_row
        else:
            found = self._finder_state(state)
        fips = str(found["code"])
        filters = self._finder_get(f"{FINDER}/back-testing/filters/", {"product_type": "INVESTOR"})
        dates = filters.get("dates") if isinstance(filters, dict) else None
        if not isinstance(dates, list) or not dates:
            raise CRMError("Sold Properties did not return its months.")
        query = sold_property_query(
            fips=fips, dates=list(dates), months=months, zips=zips, neighborhoods=neighborhoods,
            property_types=property_types, exclude_property_types=exclude_property_types, distressors=distressors,
            equity_min=equity_min, equity_max=equity_max, beds_min=beds_min, beds_max=beds_max,
            baths_min=baths_min, baths_max=baths_max, value_min=value_min, value_max=value_max,
            year_built_min=year_built_min, year_built_max=year_built_max,
            lot_sqft_min=lot_sqft_min, lot_sqft_max=lot_sqft_max, in_my_records=in_my_records,
        )
        pairs = query["pairs"]
        conversion = self._finder_pairs(f"{FINDER}/back-testing/conversion/", pairs)
        insights = self._finder_pairs(f"{FINDER}/back-testing/insights/", pairs)
        selected = conversion.get("selectedTotals") if isinstance(conversion, dict) else None
        monthly = conversion.get("monthly") if isinstance(conversion, dict) else None
        bands = {}
        if isinstance(insights, list):
            for cat in insights:
                if isinstance(cat, dict) and cat.get("category"):
                    bands[str(cat["category"])] = [
                        {"label": b.get("label"), "count": _num(b.get("count")), "percentage": b.get("percentage")}
                        for b in (cat.get("buckets") or []) if isinstance(b, dict)
                    ]
        totals = selected if isinstance(selected, dict) else {}
        show = max(1, min(_int(top) or 8, 25))
        page = self._finder_pairs(f"{FINDER}/back-testing/properties/", [*pairs, ("limit", show), ("page", 1)])
        items = page.get("items") if isinstance(page, dict) else []
        return {
            "product": "Sold Properties",
            "market": (
                f"{found.get('name')}, {found.get('state') or state.upper()}"
                if len(fips) > 2
                else str(found.get("name") or state.upper())
            ),
            "fips": fips,
            "months": query["applied"]["dates"],
            "filters": {"applied": query["applied"], "notes": query["notes"]},
            "totals": {
                "sales": _num(totals.get("totalTransactions")),
                "investor_sales": _num(totals.get("investorTransactions")),
                "already_on_datasift_list": _num(totals.get("inOurListTransactions")),
                "list_hit_rate": totals.get("conversionRate"),
            },
            "monthly": [
                {
                    "month": row.get("month"),
                    "sales": _num(row.get("totalTransactions")),
                    "investor_sales": _num(row.get("investorTransactions")),
                    "already_on_datasift_list": _num(row.get("inOurListTransactions")),
                    "list_hit_rate": row.get("conversionRate"),
                }
                for row in (monthly or []) if isinstance(row, dict)
            ],
            "investor_score": bands.get("investor_score") or [],
            "sale_count": _num(page.get("total")) if isinstance(page, dict) else None,
            "sales": [_sold_row(row) for row in items if isinstance(row, dict)][:show],
            "distressors": bands.get("distressors") or [],
            "bands": {k: v for k, v in bands.items() if k not in ("investor_score", "distressors")},
            "read_this": "Answer from totals.investor_sales, investor_score, distressors, and sales. Those are the Sold Properties cards, top patterns, and address table. Do not offer Doors to Deal unless they asked for doors per deal.",
        }

    # ── Anything else DataSift publishes ─────────────────────────────────────

    @action("api-search", "Any other API call", "Find a published DataSift route by words, like 'task recurrence'")
    def api_search(self, words: str) -> list[dict]:
        terms = _fold(words).replace("-", " ").split()
        hits = []
        for op in catalog():
            text = f"{op['method']} {op['path']} {op['summary']}".lower().replace("-", " ")
            if all(t in text for t in terms):
                hits.append(op)
        return hits[:40]

    @action("api-call", "Any other API call", "Call a published route with the real ids in the path")
    def api_call(self, method: str, path: str, body: Any = None, params: Any = None, *, commit: bool = False) -> Any:
        method = str(method or "").strip().upper()
        op = find_operation(method, str(path or ""))
        if not op or "{" in path or ".." in path or path.startswith("/webhook/"):
            raise CRMError(f"{method} {path} is not a published DataSift route. Use api-search first.")
        if METERED_ROUTES.search(path):
            raise CRMError("That route costs property usage. Use map-detail or add-from-map, which check usage first.")
        if isinstance(body, str):
            body = json.loads(body) if body.strip() else None
        params = _obj(params, "params")
        if risk(method, path, body) == "read":
            return self._call(method, path, body=body, params=params or None, base=op["base"])
        if params:
            raise CRMError("A write takes its values in body, not params.")
        return self._write(method, path, body, commit=commit, base=op["base"])

    # ── run an action by name ────────────────────────────────────────────────

    def run(
        self,
        name: str,
        args: dict | None = None,
        *,
        commit: bool = False,
        confirm: str = "",
        detail_opens_per_pull: int | None = None,
    ) -> Any:
        """Run an action. A risky write needs commit and the confirm code from its own preview."""
        if name == "help":
            area = _fold((args or {}).get("area"))
            return [{"use": usage(n), "area": a["area"], "does": a["help"]} for n, a in ACTIONS.items()
                    if not area or area in _fold(a["area"]) or area in n]
        spec = ACTIONS.get(name)
        if not spec:
            near = [n for n in ACTIONS if any(w in n for w in str(name).split("-") if len(w) > 3)][:8]
            raise CRMError(f"Unknown action '{name}'." + (f" Close: {near}" if near else " Try help."))
        args = {k: v for k, v in (args or {}).items() if v is not None}
        missing = [k for k in spec["required"] if args.get(k) in (None, "")]
        unknown = [k for k in args if k not in spec["required"] + spec["optional"]]
        if missing or unknown:
            raise CRMError(f"{usage(name)}." + (f" Missing: {missing}." if missing else "") + (f" Not used here: {unknown}." if unknown else ""))
        method = getattr(self, spec["method"])
        if not spec["write"]:
            return method(**args)
        # One map-detail call is one pull. Under the agent's cap it opens now.
        # The next call gets its own cap. This is not a balance that runs down.
        if name == "map-detail":
            cap = DEFAULT_DETAIL_OPENS_PER_PULL if detail_opens_per_pull is None else max(0, int(detail_opens_per_pull))
            count = len(_detail_ids((args or {}).get("property_id")))
            if count <= cap:
                opened = method(**args, commit=True)
                if isinstance(opened, dict):
                    opened["opened_without_confirm"] = True
                    opened["pull_limit"] = cap
                return opened
        plan = method(**args, commit=False)
        if not isinstance(plan, dict) or "risk" not in plan:
            return plan  # api-call on a read
        if plan["risk"] == "confirm":
            plan["confirm_code"] = _confirm_code(plan)
            if name == "map-detail":
                cap = DEFAULT_DETAIL_OPENS_PER_PULL if detail_opens_per_pull is None else max(0, int(detail_opens_per_pull))
                count = plan.get("count") or len(_detail_ids((args or {}).get("property_id")))
                plan["next"] = (
                    f"This pull is {count} properties. This agent opens up to {cap} per pull with no code, "
                    "and the next pull starts over. Reply with the confirm code to open this larger pull."
                )
            else:
                plan["next"] = ("Show the operator exactly what this does and ask them to reply with the confirm code. "
                                "Then send the same call with commit true and confirm set to that code.")
            if not commit:
                return plan
            if str(confirm).strip() != plan["confirm_code"]:
                raise CRMError("Nothing was sent. This needs the operator's OK. " + plan["next"] + f" Code: {plan['confirm_code']}")
        elif not commit:
            plan["next"] = "Nothing was sent. Show the operator, then send the same call with commit true."
            return plan
        return method(**args, commit=True)


def main(argv: list[str] | None = None) -> int:
    words = list(sys.argv[1:] if argv is None else argv)
    commit = "--commit" in words
    words = [w for w in words if w != "--commit"]
    args = dict(w.split("=", 1) for w in words[1:] if "=" in w)
    confirm = args.pop("confirm", "")
    stray = [w for w in words[1:] if "=" not in w]
    if not words or stray:
        print(__doc__ if not words else f"Write each value as name=value. Not understood: {stray}")
        return 1
    try:
        result = Account().run(words[0], args, commit=commit, confirm=confirm)
    except (DataSiftAuthError, CRMError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc), "portal": PORTAL_URL}))
        return 2 if isinstance(exc, DataSiftAuthError) else 1
    print(json.dumps(result, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
