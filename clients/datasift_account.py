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
from throttle import DEFAULT_THROTTLE, Throttle

PORTAL_URL = "https://developers.datasift.ai/"
SIFTMAP_FILTERS = Path(__file__).resolve().parents[1] / "reference" / "siftmap-filters.md"
CATALOG_FILE = Path(__file__).resolve().parent / "datasift_catalog.json"
API = "/api/internal"
UUID = re.compile(r"^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$", re.I)
MAX_ROWS = 5000          # most rows one listing will page through
MAX_PER_RECORD = 20      # DataSift: more records than this belongs in a bulk job, not single calls
TITLE_FILTERS = {"any_tags": "tag", "all_tags": "tag", "any_lists": "list", "all_lists": "list"}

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
    brief["card"] = row.get("uuid")
    brief["entered"] = row.get("created")
    brief["updated"] = row.get("updated")
    return brief


def _record(row: dict) -> dict:
    address, owner = row.get("address"), row.get("owner") or {}
    if isinstance(address, dict):
        address = " ".join(str(address.get(k)) for k in ("street", "city", "state", "postal_code") if address.get(k))
    name = " ".join(str(owner.get(k)) for k in ("first_name", "last_name") if owner.get(k)) if isinstance(owner, dict) else ""
    out = {
        "uuid": row.get("uuid") or row.get("id"), "address": address or row.get("full_address"),
        "owner": name or (owner.get("company") if isinstance(owner, dict) else None), "status": row.get("status"),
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
    "absentee": ("any_lists", "Absentee Owners"),
    "absentee_owner": ("any_lists", "Absentee Owners"),
    "absentee_owners": ("any_lists", "Absentee Owners"),
    "owner_occupied": ("any_lists", "Owner Occupied"),
    "free_and_clear": ("any_lists", "Free & Clear"),
    "free_clear": ("any_lists", "Free & Clear"),
    "senior": ("any_lists", "Senior Homeowners"),
    "senior_owner": ("any_lists", "Senior Homeowners"),
    "senior_homeowners": ("any_lists", "Senior Homeowners"),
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


def custom_field_body(
    *, label: str, field_type: str, group_id: int | str | None = None, options: list[str] | None = None,
) -> dict:
    body: dict = {"entity_type": "property", "label": label, "field_type": field_type, "required": False, "is_active": True}
    if group_id is not None:
        body["group_id"] = group_id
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


class Account:
    """One DataSift account. Other scripts construct this and call its methods."""

    def __init__(self, throttle: Throttle | None = None) -> None:
        self._base = BASE_URLS["api"]
        self._throttle = throttle if throttle is not None else DEFAULT_THROTTLE
        self._cache: dict[str, list] = {}
        self._cf_schema_cache: list[dict] | None = None
        self._cf_option_lookup: dict | None = None

    def request(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict | None = None,
        params: dict | None = None,
        method_override: str | None = None,
        timeout: float = 20.0,
        pace: bool = True,
    ) -> Any:
        """One HTTP call on the CRM base. Named methods and _call sit on this."""
        if pace:
            self._throttle.wait()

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

    def _call(self, method: str, path: str, *, body: Any = None, params: dict | None = None,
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
                wait = re.search(r"available in (\d+)", text)
                if "HTTP 429" in text and attempt < 3 and int(wait.group(1) if wait else 5) <= 60:
                    time.sleep(int(wait.group(1)) + 1 if wait else 5)
                elif read and re.search(r"HTTP 50[234]", text) and attempt < 2:
                    time.sleep(2 ** attempt)
                elif not read and ("Network error" in text or "HTTP 5" in text):
                    raise CRMError(f"{text} It may have gone through. Check DataSift before trying again.") from e
                else:
                    raise
            except OSError as e:
                tail = "" if read else " It may have gone through. Check DataSift before trying again."
                raise CRMError(f"Network error on {method} {path}: {e}.{tail}") from e
        raise CRMError(f"Gave up on {method} {path}")

    def _get(self, path: str, params: dict | None = None, *, pace: bool = True) -> Any:
        return self._call("GET", path, params=params, pace=pace)

    def _map(self, path: str, *, method: str = "GET", body: dict | None = None, params: dict | None = None) -> Any:
        self._throttle.wait()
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

    def _all(self, path: str, params: dict | None = None, cap: int = MAX_ROWS) -> list[dict]:
        """Every row of a paged listing."""
        rows: list[dict] = []
        while len(rows) < cap:
            payload = self._get(path, {**(params or {}), "limit": min(200, cap), "offset": len(rows)})
            page = _rows(payload)
            rows.extend(page)
            total = payload.get("count") if isinstance(payload, dict) else None
            if not page or total is None or len(rows) >= total:
                break
        return rows[:cap]

    def _write(self, method: str, path: str, body: Any = None, *, commit: bool, base: str = "api",
               floor: str = "", **context: Any) -> dict:
        """The one way a write leaves this file. A preview until commit, then read back."""
        level = floor or risk(method, path, body)
        shown = (BASE_URLS["map"] if base == "map" else "") + path
        plan = {"commit": False, "risk": level, "method": method, "path": shown, "body": body, **context}
        if not commit:
            return plan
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
        if method == "DELETE" or not target or not find_operation("GET", target):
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
        }
        if kind not in self._cache:
            self._cache[kind] = self._all(API + paths[kind])
        return self._cache[kind]

    def resolve(self, kind: str, name: str) -> str:
        """A uuid for a title. Refuses to guess between two.

        Lists also search system lists (Absentee Owners, Free & Clear, …).
        A unique title substring counts (Absentee → Absentee Owners).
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

        exact = [r for r in rows if r.get("title") == name] or [r for r in rows if _fold(r.get("title")) == needle]
        got = _pick(exact)
        if got:
            return got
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

    def _ids_for_titles(self, must: dict) -> dict:
        """Tag and list titles become ids, including inside must_not. DataSift only takes ids."""
        out = {}
        for key, value in must.items():
            if key in TITLE_FILTERS:
                out[key] = [self.resolve(TITLE_FILTERS[key], v) for v in (value if isinstance(value, list) else _many(value))]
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

    @action("statuses", "Records", "Property statuses in the account")
    def statuses(self) -> list[dict]:
        return _rows(self._get(f"{API}/global-status/"))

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
        detail = self.record(uuid)
        prop_id = detail.get("id") or detail.get("pk") or detail.get("prop")
        if prop_id is None:
            raise CRMError(f"Record {uuid} has no numeric id for the Documents tab.")
        presign = self._get(f"{base}/presigned-url/")
        if not isinstance(presign, dict):
            raise CRMError("Presign did not return an object.")
        storage_key = presign.get("storage_key")
        presigned_post = presign.get("presigned_post") or {}
        if not storage_key or not presigned_post:
            raise CRMError(f"Bad presign response keys={list(presign.keys())}")
        self._post_presigned_file(presigned_post, path, name)
        body = {"filename": name, "extension": extension, "storage_key": storage_key,
                "prop": int(prop_id), "size": size}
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
        return [{**t, "type": r.get("type")} for t, r in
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
        return self._write("POST", f"{API}/filter-preset-folder/", {"title": title, "type": "properties"}, commit=commit)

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

    def _board_columns(self, board: dict) -> list:
        uuid = board.get("uuid")
        columns = board.get("columns")
        if columns:
            return columns
        try:
            detail = self._get(f"{API}/siftline/board/{_seg(uuid)}/", pace=False)
            columns = (detail or {}).get("columns") if isinstance(detail, dict) else None
        except CRMError:
            columns = None
        if columns:
            return columns
        try:  # not in the published spec, but older accounts answer here
            return _rows(self._get(
                f"{API}/siftline/board/{_seg(uuid)}/column/", {"limit": 100}, pace=False,
            ))
        except CRMError:
            return []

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

    @action("siftline", "SiftLine", "Boards and their columns. Only when they ask what boards exist.")
    def siftline(self) -> list[dict]:
        return self.column_catalog()

    @action(
        "column-cards",
        "SiftLine",
        "Cards in one column or phase. Pass their words (cold, new leads, hot). One call. Do not call siftline first.",
    )
    def column_cards(self, column_uuid: str, limit: int = 50, offset: int = 0) -> dict:
        column_uuid = self.resolve_column(column_uuid)
        got = self._get(
            f"{API}/siftline/board/column/{_seg(column_uuid)}/card/",
            {"limit": min(int(limit), 100), "offset": int(offset)},
        )
        rows = [_card_brief(r) for r in _rows(got)]
        return {
            "count": got.get("count") if isinstance(got, dict) else len(rows),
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
                 "completed": bool(r.get("completed") or r.get("completed_at"))} for r in _rows(got)]
        return {"count": got.get("count") if isinstance(got, dict) else len(rows), "shown": len(rows), "tasks": rows}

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
                out.append({"uuid": preset.get("uuid"), "title": preset.get("title"), "group": group.get("title")})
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

    # ── Custom fields ────────────────────────────────────────────────────────

    @action("custom-fields", "Custom fields", "Custom fields and their options")
    def custom_fields(self) -> list[dict]:
        out = []
        for row in self._all(f"{API}/custom-fields/"):
            group = row.get("group") or {}
            out.append({
                "id": row.get("id"), "label": row.get("label"), "field_type": row.get("field_type"),
                "group": group.get("label") if isinstance(group, dict) else None,
                "options": [opt.get("label") for opt in (row.get("options") or []) if opt.get("label")],
            })
        return out

    @action("custom-field-groups", "Custom fields", "Custom field groups")
    def custom_field_groups(self) -> list[dict]:
        return [{"id": r.get("id"), "label": r.get("label")} for r in self._all(f"{API}/custom-fields/group/")]

    @action("create-custom-field-group", "Custom fields", "Make a field group")
    def create_custom_field_group(self, title: str, *, commit: bool = False) -> dict:
        body = {"entity_type": "property", "label": title, "is_active": True}
        return self._write("POST", f"{API}/custom-fields/group/", body, commit=commit)

    @action("create-custom-field", "Custom fields", "Make a field. Types: text, text_input, url, boolean, number, phone, money, date, select, multiselect")
    def create_custom_field(self, label: str, field_type: str = "text", group_id: Any = None, options: Any = None, *, commit: bool = False) -> dict:
        body = custom_field_body(label=label, field_type=field_type, group_id=group_id, options=_many(options))
        return self._write("POST", f"{API}/custom-fields/", body, commit=commit)

    @action("update-custom-field", "Custom fields", "Change a field")
    def update_custom_field(self, field_id: Any, fields: Any, *, commit: bool = False) -> dict:
        return self._write("PATCH", f"{API}/custom-fields/{_seg(field_id)}/", _obj(fields, "fields"), commit=commit)

    @action("add-field-option", "Custom fields", "Add a choice to a select field")
    def add_field_option(self, field_id: Any, label: str, *, commit: bool = False) -> dict:
        return self._write("POST", f"{API}/custom-fields/{_seg(field_id)}/option/", {"label": label}, commit=commit)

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

    # SiftMap needs a world polygon when searching by property ids (same as the map UI).
    _MAP_WORLD = (
        {"lat": -90, "lon": -180}, {"lat": -90, "lon": 180},
        {"lat": 90, "lon": 180}, {"lat": 90, "lon": -180}, {"lat": -90, "lon": -180},
    )

    def _map_rows(self, query: dict, limit: Any, offset: Any) -> dict:
        body = {k: v for k, v in query.items() if k in ("addresses", "polygon", "filters") and v}
        if not body:
            raise CRMError("query needs addresses, polygon, or filters.")
        # Fuzzy type=address without a polygon returns unrelated rows — prefer ids / zip / county.
        addrs = body.get("addresses") or []
        if addrs and all(isinstance(a, dict) and a.get("type") == "ids" for a in addrs):
            body.setdefault("polygon", list(self._MAP_WORLD))
            body.setdefault("filters", {})
            body.setdefault("with_boundaries", False)
        body.update(size=max(1, min(_int(limit) or 10, 25)), result_index=max(1, (_int(offset) or 0) + 1))
        got = self._call("POST", "/properties/search/", body=body, base="map")
        keep = (
            "id", "address", "county", "bedrooms", "bathrooms", "squareFeet", "estimatedValue",
            "equityPercent", "absenteeOwner", "mlsActive", "mlsListed", "mlsPending", "mlsSold",
            "mlsListingPrice", "latitude", "longitude", "saved", "saved_uuid", "fetched_this_period",
        )
        rows = [{k: r.get(k) for k in keep if r.get(k) is not None} for r in _rows(got)]
        return {"total": got.get("total_results"), "shown": len(rows), "properties": rows, **_filter_warning(query.get("filters"))}

    @action("map-search", "SiftMap", "Nationwide count/search. Pass zip/county/state plus filters, or plain keys: absentee, senior, vacant, probate, flip, sold_within_months, property_type. Returns total. Free. Do not use map-detail to count.")
    def map_search(self, query: Any, limit: int = 10, offset: int = 0) -> dict:
        normalized = normalize_map_query(_obj(query, "query"))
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

    @action("map-detail", "SiftMap", "Open a SiftMap property's full details. COSTS ONE PROPERTY USAGE, or credits, unless already owned or opened this period")
    def map_detail(self, property_id: Any, *, commit: bool = False) -> dict:
        number = _int(property_id)
        if not number or number < 1:
            raise CRMError("property_id is the id from map-find or map-search.")
        try:
            usage = self.usage_left()
        except (CRMError, DataSiftAuthError):
            # Some Open API keys reject account/details; detail can still load.
            usage = {"note": "Usage balance unavailable for this key; detail may still be free if already in the account."}
        path, body = f"{API}/property-usage/view/", {"dataflik_id": number}
        if not commit:
            return {"commit": False, "risk": "confirm", "method": "POST", "path": path, "body": body, "usage": usage,
                    "cost": "One property usage, or credits if the allowance is gone. Free if it is already in the account "
                            "or was opened this month: look for saved or fetched_this_period on the search result. A record added "
                            "before January 2026 may be charged again, because it may not carry DataSift's property id."}
        try:
            meter = self._call("POST", path, body=body)
        except (CRMError, DataSiftAuthError) as e:
            # Fall through to detail when the meter endpoint rejects the key; owned rows are often free.
            meter = {"out_of_usage": False, "note": f"usage meter skipped: {e}"}
        if isinstance(meter, dict) and meter.get("out_of_usage") is True:
            raise CRMError(OUT_OF_USAGE)
        try:
            detail = self._call("GET", f"/properties/detail/{number}/", base="map")
        except CRMError as e:
            raise CRMError(f"The usage was counted, but the details did not load. Opening it again this period is free. {e}") from e
        return {"commit": True, "charged": {k: meter.get(k) for k in ("usage_consumed", "usage_used", "usage_limit", "credits_consumed", "credits_remaining", "usage_state", "note") if isinstance(meter, dict) and k in meter},
                "detail": detail}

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

    def run(self, name: str, args: dict | None = None, *, commit: bool = False, confirm: str = "") -> Any:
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
        plan = method(**args, commit=False)
        if not isinstance(plan, dict) or "risk" not in plan:
            return plan  # api-call on a read
        if plan["risk"] == "confirm":
            plan["confirm_code"] = _confirm_code(plan)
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
