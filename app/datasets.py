"""Bounded, read-only collections. One bus dependency per source, not per page.

Rows stay in the child result. Only the manifest is a model tool result. No
model-supplied URL, join data, Python expression or cross-assignment lookup.
Every source keeps every column DataSift returns, minus people's names and
contact details, so any question can be asked of it afterwards.
"""
from __future__ import annotations

import math
import re
from datetime import datetime, timezone

from . import jobs, privacy, skills
from .scope import STATE_CODES, STATE_NAMES

SOURCES = {
    # The account (CRM), paged with a count.
    "records": ("filters",),
    "preset-records": ("preset",),
    "board": ("board",),
    "column-cards": ("column_uuid",),
    "tasks": (),
    "deals": (),
    "usage-history": (),
    # Account catalogs: one row per list, tag, preset or field.
    "lists": (),
    "system-lists": (),
    "tags": (),
    "phone-tags": (),
    "filter-presets": (),
    "custom-fields": (),
    # SiftMap search results: free basic facts, never the metered detail.
    "siftmap": ("query",),
    "siftmap-filter": ("filter_id",),
    # Market Finder and Sold Properties.
    "market-zips": ("county", "state"),
    "market-neighborhoods": ("county", "state"),
    "sold-zips": ("county", "state"),
    "sold-properties": ("county", "state"),
}
GUIDE = {
    "records": "{filters} every record matching a records-page filter. Columns include list_count, tag_count, "
               "hotness, status, tasks_*, scores, skiptraced, directmail_attempts. details=true adds the full "
               "record (lists, tags, county, beds, sqft, year, equity, value, owner age...), "
               "custom_fields=true adds every custom field as custom.<label>. Both cap at 250 records",
    "preset-records": "{preset: title} the records in a saved filter preset (same columns and options as records)",
    "board": "{board: title} every card in every phase (same columns and options as records, plus phase)",
    "column-cards": "{column_uuid: title or UUID} one phase (same columns and options as records)",
    "tasks": "{} every task", "deals": "{} every deal",
    "usage-history": "{start_date?, end_date?} what used property usage, and who",
    "lists": "{} every list with its record count", "system-lists": "{} DataSift's built-in lists",
    "tags": "{} every tag with its record count", "phone-tags": "{} every phone tag",
    "filter-presets": "{} every saved records preset", "custom-fields": "{} the custom field definitions and types",
    "siftmap": "{query} every SiftMap search result: the same query as map-search (zip/county/state/city + filters). "
               "Several ZIPs go in query.zips on one search. Free basic facts: value, equity, beds, baths, sqft, "
               "use, absentee, MLS flags",
    "siftmap-filter": "{filter_id: id or name} every result of a saved SiftMap filter",
    "market-zips": "{county, state, property_types?} every Market Finder ZIP with every metric",
    "market-neighborhoods": "{county, state, property_types?} every Market Finder neighborhood with every metric",
    "sold-zips": "{county, state, last_months | months, filters?} verified investor_transactions per ZIP",
    "sold-properties": "{county, state, last_months | months (or \"all\"), filters?} every sale row of the Sold Properties "
                       "table: address, sale_amount, dates, investor/on/off-market scores, equity, beds, baths, "
                       "sqft, year_built, property_type_group, distressors, is_in_my_records. "
                       "Several ZIPs or neighborhoods in that county go in filters on one pull",
}
NOUNS = {
    "records": "properties", "preset-records": "properties", "board": "properties", "column-cards": "properties",
    "tasks": "tasks", "deals": "deals", "usage-history": "usage events", "lists": "lists",
    "system-lists": "system lists", "tags": "tags", "phone-tags": "phone tags", "filter-presets": "presets",
    "custom-fields": "custom fields", "siftmap": "SiftMap properties", "siftmap-filter": "SiftMap properties",
    "market-zips": "ZIPs", "market-neighborhoods": "neighborhoods", "sold-zips": "ZIPs", "sold-properties": "sales",
}
LOCATIONS = {"board", "column-cards", "records", "preset-records"}
ZIP_SETS = {"market-zips", "sold-zips"}
PLACE_SETS = ZIP_SETS | {"market-neighborhoods"}
COUNTY_SETS = PLACE_SETS | {"sold-properties"}
SOLD_SETS = {"sold-zips", "sold-properties"}
PROPERTY_ROWS = LOCATIONS | {"siftmap", "siftmap-filter", "sold-properties"}
CATALOGS = {
    "lists": ("/list/", {"count": 1, "ordering": "title"}),
    "system-lists": ("/system-list/", {"count": 1, "ordering": "title"}),
    "tags": ("/tag/", {"count": 1, "ordering": "title"}),
    "phone-tags": ("/phone/tag/", {}),
    "filter-presets": ("/filter-preset/", {"type": "properties"}),
    "custom-fields": ("/custom-fields/", {}),
}
_OPTIONAL = {
    **{source: {"details", "custom_fields"} for source in LOCATIONS},
    **{source: {"last_months", "months", "filters"} for source in SOLD_SETS},
    "market-zips": {"property_types"},
    "market-neighborhoods": {"property_types"},
    "usage-history": {"start_date", "end_date"},
}
MAX_PAGES = 200
MAX_ROWS = 5_000
DETAIL_ROWS = 250

# People's names and contact details never enter a dataset. Phone numbers are masked separately.
_PEOPLE = {
    "first_name", "last_name", "full_name", "company", "email", "emails", "primary_email", "emails_info",
    "number", "primary_phone", "phones", "secondary_owners", "personal_representative",
    "personal_representative_phone", "buyer_full_name", "buyer_2_full_name", "seller_full_name",
    "seller_2_full_name", "buyer_address", "buyer_city", "buyer_state", "buyer_zip", "buyer_id",
    "mailing_address", "updated_by", "password", "token",
}
_NOISE = {"parcel_boundary", "polygon", "location", "last_updated_fields", "legal_description", "filters",
          "query", "filter_data", "geometry"}
_STAFF_KEEP = {"first_name", "last_name", "full_name"}  # Teammates on tasks and usage are not owners.


def validate(request: dict) -> tuple[str, dict]:
    source, args = request.get("source"), request.get("args", {})
    if not isinstance(source, str) or source not in SOURCES or not isinstance(args, dict):
        raise ValueError(f"Choose a supported dataset ({', '.join(SOURCES)}) and pass its named arguments.")
    required = SOURCES[source]
    if set(request) - {"source", "args"} or set(args) - set(required) - _OPTIONAL.get(source, set()):
        raise ValueError("Only the dataset's listed inputs are allowed. Paging is automatic.")
    for field in required:
        value = args.get(field)
        if field in ("filters", "query"):
            ok = isinstance(value, dict) and bool(value)
        elif field == "filter_id":
            ok = type(value) is int or isinstance(value, str) and bool(value.strip())
        else:
            ok = isinstance(value, str) and bool(value.strip())
        if not ok:
            raise ValueError(f"{source} needs {field}.")
    if not isinstance(args.get("filters", {}), dict):
        raise ValueError("Pass filters as a JSON object.")
    if any(type(args[k]) is not bool for k in ("details", "custom_fields") if k in args):
        raise ValueError("Use true or false for details and custom_fields.")
    for key in ("start_date", "end_date"):
        if key in args and not (isinstance(args[key], str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", args[key])):
            raise ValueError(f"Use a date like 2026-12-01 for {key}.")
    if source in COUNTY_SETS:
        state = STATE_CODES.get(_label(args["state"]).casefold(), _label(args["state"]).upper())
        if state not in STATE_NAMES:
            raise ValueError("Use a US state with the county.")
        args = {**args, "state": state, "county": re.sub(r"\s+county$", "", _label(args["county"]), flags=re.I)}
        if "last_months" in args and ("months" in args or type(args["last_months"]) is not int
                                      or args["last_months"] < 1):
            raise ValueError("Use a positive number of last_months or explicit months, not both.")
        if "months" in args and (not isinstance(args["months"], (str, list)) or not args["months"]):
            raise ValueError("Give valid Sold Properties months.")
        if source == "sold-properties" and "months" not in args and "last_months" not in args:
            raise ValueError("sold-properties needs last_months or months.")
    return source, args


DETAIL_ONLY_COLUMNS = frozenset({
    "lists", "system_lists", "tags", "county", "latitude", "longitude",
    "beds", "baths", "sqft", "year", "year_built", "equity_percent", "estimate_value",
    "owner_age", "owner_deceased",
})
SOLD_FILTER_KEYS = frozenset({
    "zips", "neighborhoods", "property_types", "exclude_property_types", "distressors",
    "equity_min", "equity_max", "beds_min", "beds_max", "baths_min", "baths_max",
    "value_min", "value_max", "year_built_min", "year_built_max",
    "lot_sqft_min", "lot_sqft_max", "in_my_records",
})
SALE_ONLY_COLUMNS = frozenset({
    "distressors", "distressor_count", "sale_amount", "sale_date",
    "property_type_group", "is_in_my_records",
})


def validate_step(source: str, args: dict, *, needs_columns=None, needs_filters=None, deferred: bool = False) -> dict:
    """Validate a planned read step's source, filters and column requirements before execution."""
    if not isinstance(source, str) or source not in SOURCES or not isinstance(args, dict):
        raise ValueError(f"Choose a supported dataset ({', '.join(SOURCES)}) and pass its args as an object.")
    allowed = set(SOURCES[source]) | _OPTIONAL.get(source, set())
    extra = set(args) - allowed
    if extra:
        raise ValueError(f"{source} does not accept {', '.join(sorted(extra))}. Allowed: {', '.join(sorted(allowed))}.")
    if not deferred:
        _, args = validate({"source": source, "args": args})
    else:
        if "filters" in args and not isinstance(args["filters"], dict):
            raise ValueError("Pass filters as a JSON object.")
        if any(type(args[k]) is not bool for k in ("details", "custom_fields") if k in args):
            raise ValueError("Use true or false for details and custom_fields.")
    if source in SOLD_SETS and isinstance(args.get("filters"), dict):
        bad_filters = set(args["filters"]) - SOLD_FILTER_KEYS
        if bad_filters:
            raise ValueError(f"{source} does not support filter(s): {', '.join(sorted(bad_filters))}.")
    if needs_filters:
        if not isinstance(needs_filters, list) or not all(isinstance(f, str) and f.strip() for f in needs_filters):
            raise ValueError("needs_filters must be a list of filter names.")
        if source in SOLD_SETS:
            bad = {f.strip() for f in needs_filters} - SOLD_FILTER_KEYS
            if bad:
                raise ValueError(f"{source} does not support filter(s): {', '.join(sorted(bad))}.")
    if needs_columns:
        if not isinstance(needs_columns, list) or not all(isinstance(c, str) and c.strip() for c in needs_columns):
            raise ValueError("needs_columns must be a list of column names.")
        cols = {c.strip() for c in needs_columns}
        if source in LOCATIONS:
            if any(c.startswith("custom.") for c in cols) and not args.get("custom_fields"):
                raise ValueError(f"{source} needs args.custom_fields = true for custom field columns.")
            need_detail = sorted(cols & DETAIL_ONLY_COLUMNS)
            if need_detail and not args.get("details"):
                raise ValueError(f"{source} needs args.details = true for {', '.join(need_detail)}.")
        if source in ZIP_SETS:
            sale_cols = sorted(cols & SALE_ONLY_COLUMNS)
            if sale_cols:
                raise ValueError(f"{source} does not carry {', '.join(sale_cols)}; use sold-properties instead.")
    return args


def branch(agent, request, text) -> dict:
    source, args = validate(request)
    key = jobs._args_key(agent.name, "read_dataset", {"source": source, "args": args})
    return dict(target_agent=agent.name, task_type="dataset_read", retry_key=key,
                payload=dict(tool="read_dataset", skill="datasift-account", args={"source": source, "args": args},
                             text=text, safe_retry=True, dataset_id=f"{source}-{key[:8]}"))


# ── values ────────────────────────────────────────────────────────────────────

_NUMERIC = re.compile(r"\s*\(?-?\$?\s*-?[\d,]*\.?\d+\s*%?\)?\s*")


def number(value):
    """A finite number from a number or a numeric string ('$1,200', '45%'), else None. Never a yes/no."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return value if math.isfinite(value) else None
    if isinstance(value, str) and _NUMERIC.fullmatch(value) and re.search(r"\d", value):
        text = value.strip()
        negative = text.startswith("(") and text.endswith(")") or "-" in text
        digits = re.sub(r"[^\d.]", "", text)
        try:
            parsed = float(digits)
        except ValueError:
            return None
        parsed = -parsed if negative else parsed
        return int(parsed) if parsed.is_integer() and "." not in digits else parsed
    return None


_DATE = re.compile(r"\d{4}-\d{2}-\d{2}(?:[T ][\d:.]+(?:Z|[+-]\d{2}:?\d{2})?)?")


def kind(values) -> str:
    """The column type a person would expect: number, yes/no, date, list or text."""
    present = [v for v in values if v not in (None, "", [])]
    if not present:
        return "empty"
    if all(isinstance(v, list) for v in present):
        return "list"
    if all(isinstance(v, bool) for v in present):
        return "yes/no"
    if all(number(v) is not None for v in present):
        return "number"
    if all(isinstance(v, str) and _DATE.fullmatch(v.strip()) for v in present):
        return "date"
    return "text"


def _label(value) -> str:
    return " ".join(str(value or "").split())


def flatten(row, prefix="", *, keep=frozenset()) -> dict:
    """Nested objects become prefix_key columns. Lists of values stay lists with a _count beside them."""
    out = {}
    if not isinstance(row, dict):
        return out
    for key, value in row.items():
        name = f"{prefix}{key}"
        if (key in _PEOPLE and key not in keep) or key in _NOISE:
            if isinstance(value, list) and key in ("phones", "emails", "secondary_owners"):
                out[f"{name}_count"] = len(value)
            continue
        if isinstance(value, dict):
            out.update(flatten(value, name + "_", keep=keep))
        elif isinstance(value, list):
            if all(not isinstance(v, (dict, list)) for v in value):
                out[name] = [v for v in value if v not in (None, "")]
            out.setdefault(f"{name}_count", len(value))
        else:
            out[name] = value
    return out


def _county(value) -> str:
    return re.sub(r"\s+county$", "", _label(value), flags=re.I) if isinstance(value, str) else ""


def _state(value) -> str:
    state = _label(value).upper()
    return state if state in STATE_NAMES else STATE_CODES.get(state.casefold(), "")


def _zip(value) -> str:
    code = re.fullmatch(r"([0-9]{5})(?:-?[0-9]{4})?", _label(value))
    return code[1] if code else ""


def _property(row: dict) -> dict:
    """One account property: its location first, then every other column. No owner names or numbers."""
    row = row if isinstance(row, dict) else {}
    status = row.get("status")
    if isinstance(status, dict):
        status = status.get("title") or status.get("name")
    address, place = row.get("address"), {}
    if isinstance(address, dict):
        # The property's structured location, never the owner's mailing address.
        place = address
        parts = (address.get("street"), address.get("city"), address.get("state"),
                 address.get("postal_code") or address.get("zip5"))
        address = " ".join(str(v) for v in parts if v) if address.get("street") else ""
    out = {
        "record": _label(row.get("uuid")), "address": _label(address or row.get("full_address")),
        "city": _label(place.get("city")), "state": _state(place.get("state")),
        "county": _county(place.get("county")), "zip": _zip(place.get("zip5") or place.get("postal_code")),
        "status": _label(status),
    }
    for key in ("vacant", "latitude", "longitude"):
        if place.get(key) is not None:
            out[key] = place[key]
    owner = row.get("owner")
    if isinstance(owner, dict):
        out["owner_is_company"] = bool(owner.get("company"))
        mailing = owner.get("address") if isinstance(owner.get("address"), dict) else {}
        out.update(owner_mailing_city=_label(mailing.get("city")), owner_mailing_state=_state(mailing.get("state")),
                   owner_mailing_zip=_zip(mailing.get("zip5") or mailing.get("postal_code")))
        out.update(flatten({k: v for k, v in owner.items() if k not in ("address", "uuid")}, "owner_"))
    phone = row.get("phone")
    if isinstance(phone, dict):
        out.update(flatten({k: v for k, v in phone.items() if k != "number"}, "phone_"))
    rest = {k: v for k, v in row.items() if k not in ("uuid", "address", "owner", "phone", "status", "full_address")}
    for key, value in flatten(rest).items():
        out.setdefault(key, value)
    return out


def _card(row: dict) -> dict:
    prop = row.get("prop")
    item = _property(prop if isinstance(prop, dict) else {"uuid": row.get("prop_uuid") or prop})
    item.update(card=row.get("uuid"), entered_phase=row.get("created"), card_updated=row.get("updated"))
    return item


def _sale(lib, row: dict) -> dict:
    """One Sold Properties sale. Buyer and seller names, addresses and IDs stay out."""
    street, city = _label(row.get("property_address")), _label(row.get("property_city"))
    state, code = _label(row.get("state")).upper(), _zip(row.get("property_zip"))
    flags = row.get("distressor_data") if isinstance(row.get("distressor_data"), dict) else {}
    out = {
        "sale": row.get("transaction_id"), "property_id": row.get("dataflik_id"),
        "address": ", ".join(p for p in (street, city, " ".join(p for p in (state, code) if p)) if p),
        "street": street, "city": city, "state": _state(state), "zip": code, "county": _county(row.get("county")),
        "neighborhood": _label(row.get("neighborhood")),
        "distressors": [lib._SOLD_FLAG_LABEL.get(k) or k.removeprefix("is_").replace("_", " ").capitalize()
                        for k, on in flags.items()
                        if on is True or (isinstance(on, dict) and on.get("is_active") is True)],
    }
    out["distressor_count"] = len(out["distressors"])
    skip = {"transaction_id", "dataflik_id", "property_address", "property_city", "state", "property_zip",
            "county", "neighborhood", "distressor_data"}
    for key, value in flatten({k: v for k, v in row.items() if k not in skip}).items():
        out[key] = lib._sold_when(value) if key.endswith("_date") else value
    return out


def _map_row(row: dict) -> dict:
    address = _label(row.get("address"))
    code = re.search(r"\b(\d{5})(?:-\d{4})?\s*$", address)
    out = {"property_id": row.get("id"), "address": address, "zip": code[1] if code else "",
           "county": _county(row.get("county")), "state": _state(row.get("state"))}
    for key, value in flatten({k: v for k, v in row.items() if k not in ("id", "address", "county", "state")}).items():
        out.setdefault(key, value)
    return out


def _staff(row: dict, **rename) -> dict:
    out = flatten(row, keep=_STAFF_KEEP)
    for old, new in rename.items():
        if old in out:
            out[new] = out.pop(old)
    return out


def _task(row: dict) -> dict:
    out = _staff(row)
    if type(out.get("completed")) is not bool:
        out["completed"] = bool(row.get("completed_at")) if "completed_at" in row else None
    return out


# ── collection ────────────────────────────────────────────────────────────────

def _page_rows(fetch, key, size, stats, issues, label):
    """Offset advances by actual rows. A repeated/short/moving page is never proof of coverage."""
    offset, expected, seen = 0, None, set()
    while expected is None or offset < expected:
        if stats["pages"] >= MAX_PAGES or stats["fetched"] >= MAX_ROWS:
            issues.append(f"{label}: reached the collection limit before verifying all pages.")
            return
        limit = min(size, MAX_ROWS - stats["fetched"])
        # Only retry a missing page, at exactly the same offset. _call handles transport retries.
        for _ in range(2):
            stats["pages"] += 1
            count, rows = fetch(limit, offset)
            if (type(count) is not int or count < 0 or not isinstance(rows, list) or len(rows) > limit
                    or offset + len(rows) > count or expected is not None and count != expected):
                issues.append(f"{label}: incomplete page or changing count at row {offset}.")
                return
            if count > MAX_ROWS:
                issues.append(f"{label}: {count:,} rows is over the {MAX_ROWS:,}-row limit for one collection. "
                              "Narrow the search.")
                return
            expected = count
            if rows or offset == count or stats["pages"] >= MAX_PAGES:
                break
        if not rows and offset < count:
            issues.append(f"{label}: missing page at row {offset} of {count}.")
            return
        for row in rows:
            ident = key(row) if isinstance(row, dict) else None
            if type(ident) not in (int, str) or ident in ("", None) or ident in seen:
                issues.append(f"{label}: missing or repeated row ID at row {offset}.")
                return
            seen.add(ident)
            offset += 1
            stats["fetched"] += 1
            yield row


def _crm(account, lib, path, extra=None):
    def fetch(limit, offset):
        got = account._get(f"{lib.API}{path}", {**(extra or {}), "limit": limit, "offset": offset})
        return (got.get("count") if isinstance(got, dict) else None), lib._rows(got)
    return fetch


def _pager(lib, account, source, args, scope, issues):
    """(fetch(limit, offset) -> (count, raw rows), row key, page size, projection)."""
    def uuid(row):
        return row.get("uuid")

    if source in ("records", "preset-records"):
        if source == "records":
            ready, warning = account._filtered(args["filters"])
            if warning:
                issues.append("DataSift could not verify the page or its filters.")
        else:
            saved, ready = account._preset_filter(args["preset"])
            scope["preset"] = saved.get("title")
            if not ready:
                raise ValueError("That preset has no filter.")
            if saved.get("type") == "soldProperties":
                issues.append("That is a Sold Properties preset. Read sold-properties instead.")

        def fetch(limit, offset):
            count, rows = account._search(ready, limit=limit, offset=offset)
            return count, rows
        return fetch, uuid, 100, _property
    if source == "column-cards":
        column = account.resolve_column(args["column_uuid"])
        return _crm(account, lib, f"/siftline/board/column/{column}/card/"), uuid, 100, _card
    if source == "tasks":
        return _crm(account, lib, "/task/"), uuid, 200, _task
    if source == "deals":
        return _crm(account, lib, "/deal/"), uuid, 200, lambda r: _staff(r, uuid="deal", prop="record")
    if source == "usage-history":
        dates = {k: args[k] for k in ("start_date", "end_date") if k in args}
        return _crm(account, lib, "/property-usage/history/", dates), uuid, 100, lambda r: _staff(r, uuid="event")
    if source in ("siftmap", "siftmap-filter"):
        if source == "siftmap":
            prepared = account.map_query(args["query"])
            if "pending" in prepared:
                names = ", ".join(prepared["pending"].get("neighborhoods", [])[:12])
                raise ValueError(f"Several neighborhoods match: {names}. Which one?")
            query = prepared["query"]
        else:
            wanted = args["filter_id"]
            if not re.fullmatch(r"\d+", str(wanted)):
                matches = [f for f in account.map_filters() if _label(f.get("name")).casefold() == _label(wanted).casefold()]
                if len(matches) != 1:
                    raise ValueError("Which saved SiftMap filter? Use its exact name or id.")
                wanted = matches[0]["id"]
            saved = account.map_filter(wanted)
            scope["filter"] = saved.get("name")
            query = lib._obj(saved.get("filter_data") or {}, "filter_data")
        if lib._filter_warning(query.get("filters")):
            issues.append("SiftMap does not know one of these filters, so it may match too much.")
        scope["applied"] = {k: query.get(k) for k in ("addresses", "filters") if query.get(k)}

        def fetch(limit, offset):
            got = account.map_page(query, limit, offset)
            return got["total"], got["rows"]
        return fetch, lambda r: r.get("id"), 100, _map_row
    raise ValueError(f"{source} is not a paged source.")


def _details(lib, account, rows, custom, issues, stats):
    """Full records and custom fields. Free CRM reads, one or two per record, so bounded."""
    if len(rows) > DETAIL_ROWS:
        issues.append(f"Full record details are limited to {DETAIL_ROWS} records per read; this set has "
                      f"{len(rows)}. Narrow the filter, or use the columns every row already has.")
        return
    calls_needed = len(rows) * (2 if custom else 1) + (1 if custom else 0)
    budget_warning = lib.DEFAULT_RATE_BUDGET.estimate_check("api", calls_needed)
    if budget_warning:
        issues.append(budget_warning)
        return
    labels = {}
    if custom:
        schema = account.custom_fields()
        labels = {f["label"]: f.get("field_type") for f in schema if f.get("label")}
        stats["custom_fields"] = labels
    failed = 0
    for item in rows:
        if not lib.UUID.fullmatch(item["record"]):
            failed += 1
            continue
        try:
            detail = account.record(item["record"])
            values = account.record_fields(item["record"]) if custom else []
        except lib.CRMError as exc:
            if re.search(r"\b(?:401|402|403|429)\b", str(exc)):
                raise
            failed += 1
            continue
        if isinstance(detail, dict) and detail.get("uuid") == item["record"]:
            for key, value in _property(detail).items():
                if value not in (None, "", []) or key not in item:
                    item[key] = value
        for label in labels:
            item.setdefault(f"custom.{label}", None)
        for value in values if isinstance(values, list) else []:
            field = value.get("custom_field") if isinstance(value, dict) else None
            if not isinstance(field, dict) or not field.get("label"):
                continue
            item[f"custom.{field['label']}"] = _custom_value(account, field, value)
    stats["details"] = len(rows) - failed
    if failed:
        issues.append(f"Could not read full details for {failed} records.")


def _custom_value(account, field, item):
    raw, field_type = item.get("value"), field.get("field_type")
    if raw in (None, ""):
        return None
    if field_type == "select":
        return account.label_field(item)
    if field_type == "multiselect":
        options = account._option_labels()
        values = raw if isinstance(raw, list) else [v for v in str(raw).split(",") if v.strip()]
        return [options.get(str(v).strip(), str(v).strip()) for v in values]
    if field_type in ("number", "money"):
        parsed = number(raw)
        return raw if parsed is None else parsed
    if field_type == "boolean":
        return raw if isinstance(raw, bool) else str(raw).strip().casefold() in ("true", "1", "yes")
    return raw


def _listing(lib, account, source, args):
    issues, collected = [], {}
    cards = set()
    stats = {"pages": 0, "fetched": 0}
    scope = {k: v for k, v in args.items() if k not in ("details", "custom_fields")}
    if source == "board":
        scope["board"], phases = account.board_phases(args["board"])
        if _label(scope["board"]).casefold() != _label(args["board"]).casefold():
            scope["requested_board"] = args["board"]  # unique catalog resolution of a partial title or UUID
        scope["phases"] = len(phases)
        stats["phases_checked"] = 0
        stats["phase_counts"] = []
    else:
        phases = [None]
    for phase in phases:
        if phase:
            fetch, key, size, project = _pager(lib, account, "column-cards", {"column_uuid": phase["uuid"]}, scope, issues)
            label = phase["title"]
        else:
            fetch, key, size, project = _pager(lib, account, source, args, scope, issues)
            label = source
            if issues:
                break
        before, prior_errors = stats["fetched"], len(issues)
        try:
            for raw in _page_rows(fetch, key, size, stats, issues, label):
                item = project(raw)
                if source not in LOCATIONS:
                    collected[key(raw)] = item
                    continue
                if phase:
                    if item["card"] in cards:
                        issues.append(f"{label}: a card appeared in multiple phases while reading the board.")
                    cards.add(item["card"])
                if not item["record"]:
                    issues.append(f"{label}: a card was missing its property ID.")
                    continue
                ident = item["record"]
                if ident in collected:
                    old = collected[ident]
                    if any(old.get(k) and item.get(k) and str(old[k]).casefold() != str(item[k]).casefold()
                           for k in ("address", "state", "county", "zip")):
                        issues.append("The same property had conflicting locations.")
                    old.update({k: v for k, v in item.items() if v not in (None, "", []) and not old.get(k)})
                    item = old
                else:
                    collected[ident] = item
                if phase and label not in item.get("phase", []):
                    item.setdefault("phase", []).append(label)
        except lib.CRMError as exc:
            if re.search(r"\b(?:401|402|403|429)\b", str(exc)):
                raise
            issues.append(f"{label}: could not verify the next page after {stats['fetched'] - before} rows.")
        if phase:
            complete = len(issues) == prior_errors
            stats["phases_checked"] += int(complete)
            stats["phase_counts"].append({"phase": label, "rows": stats["fetched"] - before, "complete": complete})
        if stats["pages"] >= MAX_PAGES or stats["fetched"] >= MAX_ROWS:
            if phase and stats["phases_checked"] < len(phases):
                issues.append("Collection limit reached before every phase was checked.")
            break
    rows = list(collected.values())
    if source in LOCATIONS and not issues and (args.get("details") or args.get("custom_fields")):
        _details(lib, account, rows, bool(args.get("custom_fields")), issues, stats)
    elif source in LOCATIONS:
        # List rows carry no county. Never guess it from a city. Fill sparse records through the
        # free CRM read within the per-record ceiling; _zip_counties then looks up the rest by ZIP.
        reads = 0
        for item in rows:
            if all(item.get(k) for k in ("address", "county", "state", "zip")):
                continue
            if reads >= lib.MAX_PER_RECORD or not lib.UUID.fullmatch(item["record"]):
                continue
            reads += 1
            try:
                record = account.record(item["record"])
            except lib.CRMError as exc:
                if re.search(r"\b(?:401|402|403|429)\b", str(exc)):
                    raise
                continue
            if isinstance(record, dict) and record.get("uuid") == item["record"]:
                fresh = _property(record)
                item.update({k: v for k, v in fresh.items() if v not in (None, "", []) and not item.get(k)})
        stats["enrichments"] = reads
    if source in LOCATIONS:
        _zip_counties(lib, account, rows, issues, stats)
        stats["duplicates"] = stats["fetched"] - len(rows)
        stats["missing"] = {k: sum(not r.get(k) for r in rows) for k in ("address", "county", "state", "zip")}
    return {"scope": scope, "rows": rows, "coverage": stats, "issues": issues}


ZIP_LOOKUPS = 60


def _zip_counties(lib, account, rows, issues, stats):
    """County from SiftMap's ZIP lookup, only when the ZIP lies in one county of the row's own state.

    A city name is never used. A ZIP spanning counties leaves the county blank and says why.
    """
    wanted = sorted({r["zip"] for r in rows if not r.get("county") and r.get("zip") and r.get("state")})
    if not wanted:
        return
    found, split, failed = {}, [], 0
    for code in wanted[:ZIP_LOOKUPS]:
        try:
            got = lib.resolve_place(account, code)
        except lib.CRMError as exc:
            if re.search(r"\b(?:401|402|403|429)\b", str(exc)):
                raise
            failed += 1
            continue
        zips = [m for m in got["matches"] if m["type"] == "zip"]
        if len(zips) == 1 and len(zips[0]["counties"]) == 1:
            found[code] = (zips[0]["state"], zips[0]["counties"][0])
        elif zips:
            split.append(code)
    filled = 0
    for row in rows:
        hit = found.get(row.get("zip")) if not row.get("county") else None
        if hit and hit[0] == row.get("state"):
            row.update(county=_county(hit[1]["county"]), county_fips=hit[1]["fips"], county_source="zip lookup")
            filled += 1
    stats["county_from_zip"] = filled
    if split:
        stats["multi_county_zips"] = split[:20]
    if failed or len(wanted) > ZIP_LOOKUPS:
        stats["county_lookup_skipped"] = failed + max(0, len(wanted) - ZIP_LOOKUPS)


def _catalog(lib, account, source):
    path, params = CATALOGS[source]
    raw = account._all(f"{lib.API}{path}", params, strict=True)
    rows = []
    for row in raw:
        if source == "custom-fields":
            group = row.get("group")
            item = {"field": row.get("id"), "label": row.get("label"), "field_type": row.get("field_type"),
                    "group": group.get("label") if isinstance(group, dict) else group,
                    "options": [o.get("label") for o in row.get("options") or [] if isinstance(o, dict) and o.get("label")],
                    "required": row.get("required"), "is_active": row.get("is_active")}
            item["options_count"] = len(item["options"])
        else:
            item = _staff(row, properties_count="records")
        rows.append(item)
    return {"scope": {}, "rows": rows, "coverage": {"pages": None, "fetched": len(rows)}, "issues": []}


def columns(rows: list[dict], limit=160) -> dict:
    """Column name → 'type filled/total', so any question (including custom fields) can be planned."""
    names = list(dict.fromkeys(k for row in rows for k in row))
    out = {}
    for name in names[:limit]:
        values = [row.get(name) for row in rows]
        filled = sum(v not in (None, "", []) for v in values)
        out[name] = f"{kind(values)} {filled}/{len(rows)}"
    if len(names) > limit:
        out["(more columns)"] = len(names) - limit
    return out


def manifest(table: dict) -> dict:
    """Keep the full result out of signed messages, later history and the team brain."""
    rows = table["rows"]
    stats = dict(table.get("coverage", {}))
    if "phase_counts" in stats:
        stats["phase_counts"] = stats["phase_counts"][:30]
    return {
        "dataset": table["id"], "source": table["source"], "scope": table["scope"], "as_of": table["as_of"],
        "coverage": stats, "row_count": len(rows), "complete": not table["issues"], "gaps": table["issues"][:6],
        "columns": columns(rows),
        "preview_only": rows[:3] if not table["issues"] else [],
    }


def read(agent, payload) -> tuple[dict, dict | None]:
    """Re-check the installed account capability and the collection allowlist on the worker."""
    if not any(t.name == "datasift_account" and t.skill == "datasift-account" for t in skills.tools_for(agent)):
        return {"ok": False, "error": "Account reads are not installed and routed for this employee."}, None
    lib = skills._load_module(agent.skills_dir / "datasift-account" / "scripts" / "account_ops.py")._library()
    try:
        source, args = validate(payload["args"])
        account = lib.Account()
        with account.detail_budget(0):
            if source in ZIP_SETS:
                table = account.zip_activity(sold=source == "sold-zips", **args)
                table["issues"] = []
            elif source == "market-neighborhoods":
                table = account.neighborhood_activity(**args)
                table["issues"] = []
            elif source == "sold-properties":
                every = args.get("months") == "all"  # No months at all is the whole available history.
                found = account.sold_table(args["county"], args["state"], last_months=args.get("last_months"),
                                           months=None if every else args.get("months"),
                                           filters=args.get("filters"), cap=MAX_ROWS)
                if every:
                    found["scope"]["all_months"] = True
                table = {"scope": found["scope"], "rows": [_sale(lib, r) for r in found["rows"]], "issues": [],
                         "coverage": {"fetched": len(found["rows"]), "total": found["scope"]["sales"]}}
            elif source in CATALOGS:
                table = _catalog(lib, account, source)
            else:
                table = _listing(lib, account, source, args)
    except lib.DataSiftAuthError:
        return {"ok": False, "error": "DataSift rejected account access."}, None
    except (lib.CRMError, ValueError, TypeError, KeyError, AttributeError, OverflowError) as exc:
        # HTTP response bodies and header values cannot be part of a finding.
        message = str(exc)
        if re.search(r"HTTP \d+|Network error", message) or not isinstance(exc, (lib.CRMError, ValueError)):
            message = "DataSift did not return a usable page for that request."
        return {"ok": False, "error": privacy.mask_text(message[:250])}, None
    table.update(source=source, id=payload["dataset_id"], as_of=datetime.now(timezone.utc).isoformat(timespec="seconds"))
    table = privacy.mask_phones(table)
    facts = manifest(table)
    return {"ok": facts["complete"], "source": source, "facts": facts, "error": "; ".join(facts["gaps"])}, table
