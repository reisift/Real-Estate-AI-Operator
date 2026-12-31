"""Deterministic operations over this assignment's private, projected data only.

Any dataset, any column: filter, group, aggregate, rank and join. The model
chooses the operation; Python does every count and every number.
"""
from __future__ import annotations

import csv
import io
import itertools
import json
import math
import re
import statistics
from collections import Counter
from datetime import date

from . import datasets, evidence
from .scope import STATE_CODES

OPS = {"eq", "ne", "in", "not_in", "gt", "gte", "lt", "lte", "between", "contains", "exists"}
METRICS = {"count", "count_distinct", "sum", "avg", "median", "min", "max", "share"}
BUCKETS = {"year": 4, "month": 7, "day": 10}


NO_UNION = datasets.ZIP_SETS | {"market-neighborhoods"}
_ROW_IDS = {
    "siftmap": ("property_id",), "siftmap-filter": ("property_id",),
    "sold-properties": ("sale",),
    "records": ("record",), "preset-records": ("record",), "board": ("record",),
    "column-cards": ("card", "record"),
    "tasks": ("uuid",), "deals": ("deal",), "usage-history": ("event",),
    "lists": ("uuid",), "system-lists": ("uuid",), "tags": ("uuid",), "phone-tags": ("uuid",),
    "filter-presets": ("uuid",), "custom-fields": ("field",),
    "sold-zips": ("zip",), "market-zips": ("zip",), "market-neighborhoods": ("neighborhood",),
}
_GEO_KEYS = {
    "zip", "zips", "zip_codes", "zip_codes_mode", "any_zip5", "city", "cities", "county", "counties",
    "state", "states", "neighborhood", "neighborhoods", "addresses",
}
_COMPARE = re.compile(
    r"\b(?:vs\.?|versus|compared (?:to|with)|difference between)\b"
    r"|\bcompare\b[^.!?\n]{0,50}\b(?:count(?:y|ies)|cit(?:y|ies)|zips?|zip codes?|neighbou?rhoods?|states?)\b",
    re.I,
)


def compare_ask(text):
    """True when the ask is a side-by-side of places, not a combine of slices."""
    return bool(_COMPARE.search(text or ""))


def _freeze(value):
    if isinstance(value, dict):
        return tuple(sorted((str(k), _freeze(v)) for k, v in value.items()))
    if isinstance(value, (list, tuple)):
        return tuple(_freeze(v) for v in value)
    return value


def _filters(table):
    scope = table.get("scope") or {}
    applied = scope.get("applied") if isinstance(scope.get("applied"), dict) else {}
    raw = applied.get("filters") if isinstance(applied.get("filters"), dict) else scope.get("filters")
    if not isinstance(raw, dict):
        return {}
    return {k: v for k, v in raw.items() if str(k).casefold() not in _GEO_KEYS}


def _compat_key(table):
    """Same question: source, window, and non-geography filters. Place can still differ."""
    scope = table.get("scope") or {}
    return (
        table.get("source"),
        scope.get("last_months"),
        _freeze(scope.get("months")),
        _freeze(_filters(table)),
        str(scope.get("preset") or "").casefold(),
        str(scope.get("board") or "").casefold(),
        str(scope.get("filter") or "").casefold(),
    )


def compatible(left, right):
    return _compat_key(left) == _compat_key(right)


def compatible_group(tables, table):
    return [t for t in tables if compatible(t, table)]


def _row_key(row, source=""):
    fields = list(_ROW_IDS.get(source, ()))
    if source in NO_UNION:
        fields += ["zip", "neighborhood"]
    else:
        fields += ["property_id", "record", "uuid", "sale", "deal", "event", "card", "field"]
    seen = set()
    for field in fields:
        if field in seen:
            continue
        seen.add(field)
        value = row.get(field)
        if value not in (None, "", []):
            return (field, str(value).casefold())
    address = row.get("address")
    if source not in NO_UNION and address not in (None, "", []):
        return ("address", str(address).casefold())
    return None


def union(tables):
    """One table from compatible slices of the same source. Duplicate IDs keep the first row."""
    if not tables:
        raise ValueError("No datasets to combine.")
    source = tables[0]["source"]
    if source in NO_UNION:
        raise ValueError(f"{source} is a county universe. Rank or join one county at a time.")
    if any(t["source"] != source for t in tables):
        raise ValueError("Combine datasets from one source.")
    if any(not compatible(tables[0], t) for t in tables[1:]):
        raise ValueError(
            f"Those {source} datasets are different questions. Use one dataset ID, or pull one search. "
            f"Available: {[t['id'] for t in tables]}."
        )
    if any(t.get("issues") for t in tables):
        raise ValueError("A collection is incomplete. Resolve its coverage gaps before calculating.")
    rows, seen = [], set()
    for table in tables:
        for row in table.get("rows") or []:
            key = _row_key(row, source)
            if key is not None and key in seen:
                continue
            if key is not None:
                seen.add(key)
            rows.append(row)
    if len(rows) > datasets.MAX_ROWS:
        raise ValueError(
            f"Combined {source} has {len(rows):,} rows, over the {datasets.MAX_ROWS:,}-row limit. Narrow the search."
        )
    ids = sorted(t["id"] for t in tables)
    scopes = [t.get("scope") or {} for t in tables]
    scope = {"combined": scopes}
    for field in ("county", "state", "last_months", "months"):
        values = [s.get(field) for s in scopes]
        if values and all(v == values[0] and v not in (None, "", []) for v in values):
            scope[field] = values[0]
    return {
        "id": f"{source}+" + "+".join(ids),
        "source": source,
        "rows": rows,
        "issues": [],
        "scope": scope,
        "coverage": {"fetched": len(rows), "combined": len(tables), "datasets": ids},
        "as_of": max((t.get("as_of") or "") for t in tables),
        "complete": True,
    }


def select(tables, name, *, objective=""):
    by_id = [t for t in tables if t["id"] == name]
    if len(by_id) == 1:
        return by_id[0]
    matches = [t for t in tables if t["source"] == name]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        if name in NO_UNION:
            raise ValueError(f"{name} is a county universe. Use one dataset ID for one county.")
        if compare_ask(objective):
            raise ValueError(
                f"Compare those {name} datasets separately. Use one dataset ID for each side. "
                f"Available: {[t['id'] for t in matches]}."
            )
        groups = []
        for table in matches:
            if not any(compatible(table, group[0]) for group in groups):
                groups.append([table])
            else:
                next(group for group in groups if compatible(table, group[0])).append(table)
        if len(groups) > 1:
            raise ValueError(
                f"Those {name} datasets are different questions. Use one dataset ID, or pull one search. "
                f"Available: {[t['id'] for t in matches]}."
            )
        return union(matches)
    raise ValueError(f"Use one returned dataset ID for {name}. Available: {[t['id'] for t in tables]}.")


def source_rows(tables, source):
    """Every complete row for a source, unioning compatible slices when that is safe."""
    matches = [t for t in tables or [] if t.get("source") == source and not t.get("issues")]
    if not matches:
        return None
    if len(matches) == 1 or source in NO_UNION:
        rows, seen = [], set()
        for table in matches:
            for row in table.get("rows") or []:
                key = _row_key(row, source)
                if key is not None and key in seen:
                    continue
                if key is not None:
                    seen.add(key)
                rows.append(row)
        return rows
    groups = []
    for table in matches:
        hit = next((group for group in groups if compatible(table, group[0])), None)
        if hit is None:
            groups.append([table])
        else:
            hit.append(table)
    rows, seen = [], set()
    for group in groups:
        chunk = union(group)["rows"] if len(group) > 1 else group[0]["rows"]
        for row in chunk:
            key = _row_key(row, source)
            if key is not None and key in seen:
                continue
            if key is not None:
                seen.add(key)
            rows.append(row)
    return rows


def _values(value):
    if not isinstance(value, list):
        value = [value]
    if any(isinstance(v, (list, dict)) for v in value):
        raise ValueError("Use a single value or a flat list of values.")
    return {str(v).strip().casefold() for v in value if v is not None and str(v).strip()}


def matches_filters(where, required):
    """A single-value list and its scalar are equivalent; a wider selection is not."""
    def same(a, b):
        if isinstance(a, dict) or isinstance(b, dict):
            return a == b
        return _values(a) == _values(b)
    return all(same(where.get(k), v) for k, v in required.items())


def _comparable(value):
    """A number, or an ISO date string, so 'after 2026-06-01' and '> 50' both work."""
    parsed = datasets.number(value)
    if parsed is not None:
        return parsed
    if isinstance(value, str) and datasets._DATE.fullmatch(value.strip()):
        return value.strip()[:19]
    return None


def _check(actual, op, target):
    """True, False, or None when the row's value is unknown for this test."""
    if op == "exists":
        return (actual not in (None, "", [])) == bool(target)
    if actual in (None, "", []):
        return None
    if op in ("eq", "in", "ne", "not_in"):
        hit = bool(_values(actual) & _values(target))
        return hit if op in ("eq", "in") else not hit
    if op == "contains":
        needle = str(target).strip().casefold()
        items = actual if isinstance(actual, list) else [actual]
        return any(needle in str(v).casefold() for v in items)
    if isinstance(actual, list):
        actual = len(actual)
    value = _comparable(actual)
    bounds = target if op == "between" else [target]
    limits = [_comparable(b) for b in bounds]
    if value is None or any(b is None or type(b) is str and type(value) is not str
                            or type(value) is str and type(b) is not str for b in limits):
        return None
    if op == "between":
        return limits[0] <= value <= limits[1]
    return {"gt": value > limits[0], "gte": value >= limits[0], "lt": value < limits[0], "lte": value <= limits[0]}[op]


def _tests(where):
    """[(field, op, target)] from {field: value | [values] | {op: value}}."""
    tests = []
    for field, condition in where.items():
        if isinstance(condition, dict):
            if not condition or set(condition) - OPS:
                raise ValueError(f"Use only these comparisons on {field}: {sorted(OPS)}.")
            for op, target in condition.items():
                if op == "between" and not (isinstance(target, list) and len(target) == 2):
                    raise ValueError("between takes [low, high].")
                if op in ("gt", "gte", "lt", "lte") and _comparable(target) is None:
                    raise ValueError(f"{op} on {field} needs a number or a date like 2026-06-01.")
                if op in ("eq", "ne", "in", "not_in") and not _values(target):
                    raise ValueError(f"{op} on {field} needs a value.")
                tests.append((field, op, target))
        else:
            if not _values(condition):
                raise ValueError("Use exact, nonempty values in where.")
            tests.append((field, "eq", condition))
    return tests


def _filter(rows, where):
    """A missing filter field is unknown, not a verified exclusion."""
    tests = _tests(where)
    selected, unknown, excluded = [], [], 0
    for row in rows:
        missing = []
        for field, op, target in tests:
            verdict = _check(row.get(field), op, target)
            if verdict is None:
                missing.append(field)
            elif not verdict:
                excluded += 1
                break
        else:
            if missing:
                unknown.append({**row, "reason": "Unverified " + ", ".join(dict.fromkeys(missing))})
            else:
                selected.append(row)
    return selected, unknown, excluded


def _field(key):
    name, _, bucket = key.partition(":")
    if bucket and bucket not in BUCKETS:
        raise ValueError(f"Group a date by {sorted(BUCKETS)}, like sale_date:month.")
    return name, bucket


def _group_values(row, key):
    name, bucket = _field(key)
    value = row.get(name)
    values = value if isinstance(value, list) else [value]
    out = []
    for v in dict.fromkeys(values):
        if v in ("", None):
            out.append("(missing)")
        elif bucket:
            text = str(v).strip()
            out.append(text[:BUCKETS[bucket]] if datasets._DATE.fullmatch(text) else "(not a date)")
        else:
            out.append(v)
    return out or ["(missing)"]


def _flag(value):
    if isinstance(value, bool):
        return value
    text = str(value).strip().casefold()
    return True if text in ("true", "yes", "y", "1") else False if text in ("false", "no", "n", "0") else None


def _metric(rows, op, field):
    """{value, used, missing, invalid}. Missing and non-numeric values are reported, never guessed."""
    if op == "count" and not field:
        return {"value": len(rows), "used": len(rows), "missing": 0, "invalid": 0}
    raw = [row.get(field) for row in rows]
    present = [v for v in raw if v not in (None, "", [])]
    missing = len(raw) - len(present)
    if op == "count":
        return {"value": len(present), "used": len(present), "missing": missing, "invalid": 0}
    if op == "count_distinct":
        seen = set()
        for v in present:
            seen.update(str(x).casefold() for x in (v if isinstance(v, list) else [v]))
        return {"value": len(seen), "used": len(present), "missing": missing, "invalid": 0}
    if op == "share":
        flags = [_flag(v) for v in present]
        usable = [f for f in flags if f is not None]
        value = round(100 * sum(usable) / len(usable), 1) if usable else None
        return {"value": value, "used": len(usable), "missing": missing, "invalid": len(flags) - len(usable),
                "unit": "percent"}
    if any(isinstance(v, list) for v in present):
        raise ValueError(f"{field} holds lists. Use {field}_count for a number per row.")
    numbers = [datasets.number(v) for v in present]
    usable = [n for n in numbers if n is not None]
    invalid = len(numbers) - len(usable)
    if op in ("min", "max") and not usable:
        dates = sorted(v.strip() for v in present if isinstance(v, str) and datasets._DATE.fullmatch(v.strip()))
        if dates:
            return {"value": dates[0] if op == "min" else dates[-1], "used": len(dates), "missing": missing,
                    "invalid": len(present) - len(dates)}
    if not usable:
        return {"value": None, "used": 0, "missing": missing, "invalid": invalid}
    value = {"sum": lambda: sum(usable), "avg": lambda: sum(usable) / len(usable),
             "median": lambda: statistics.median(usable), "min": lambda: min(usable),
             "max": lambda: max(usable)}[op]()
    if isinstance(value, float):
        value = round(value, 2) if abs(value) >= 1 else round(value, 4)
        if value.is_integer():
            value = int(value)
    return {"value": value, "used": len(usable), "missing": missing, "invalid": invalid}


def _metric_specs(metrics):
    if metrics is None:
        return []
    if not isinstance(metrics, list) or not metrics or len(metrics) > 8:
        raise ValueError("metrics is a list of up to 8 {op, field} objects.")
    specs = []
    for item in metrics:
        if not isinstance(item, dict) or set(item) - {"op", "field"} or item.get("op") not in METRICS:
            raise ValueError(f"Each metric is {{op, field}} with op in {sorted(METRICS)}.")
        field = item.get("field") or ""
        if not isinstance(field, str) or (item["op"] != "count" and not field):
            raise ValueError(f"{item['op']} needs a field.")
        specs.append((item["op"], field, f"{item['op']}_{field}" if field else "count"))
    return specs


def _group(rows, keys, specs):
    buckets: dict[tuple, list] = {}
    for row in rows:
        for combo in itertools.product(*(_group_values(row, k) for k in keys)):
            buckets.setdefault(combo, []).append(row)
    out = []
    for combo, members in buckets.items():
        item = {key: value for key, value in zip(keys, combo, strict=True)}
        item["count"] = len(members)
        for op, field, name in specs:
            if name != "count":
                item[name] = _metric(members, op, field)["value"]
        out.append(item)
    out.sort(key=lambda r: (-r["count"], [str(r[k]) for k in keys]))
    return out


def _rank(rows, key, descending, *, strict, tiebreak=()):
    ranked, unranked = [], []
    for row in rows:
        value = datasets.number(row.get(key))
        if value is None:
            if strict:
                raise ValueError(f"Cannot rank an incomplete or non-numeric {key} column.")
            unranked.append({**row, "reason": "; ".join(filter(None, (row.get("reason"), f"No {key} to rank")))})
        else:
            ranked.append((value, row))
    ranked.sort(key=lambda p: ((-1 if descending else 1) * p[0], [str(p[1].get(k, "")) for k in tiebreak]))
    rank, previous, out = 0, None, []
    for index, (value, row) in enumerate(ranked, 1):
        if previous != value:
            rank, previous = index, value
        out.append({**row, "rank": rank})
    return out, unranked


def _join(rows, reference, key):
    lookup = {}
    for row in reference:
        keys = _values(row.get(key))
        if len(keys) != 1 or keys.intersection(lookup):
            raise ValueError(f"The comparison needs exactly one reference row per {key}.")
        lookup[keys.pop()] = row
    joined = []
    for row in rows:
        keys = _values(row.get(key))
        match = lookup.get(keys.pop()) if len(keys) == 1 else None
        if not match:
            reason = f"No verified {key} match" if row.get(key) else f"Missing {key}"
            joined.append({**row, "reason": reason})
            continue
        additions = {(f"reference_{k}" if k in row else k): v for k, v in match.items() if k != key}
        joined.append({**row, **additions})
    return joined


def analyze(tables: list[dict], spec: dict, *, objective="") -> tuple[dict, list[dict]]:
    """Filter a base set; then group and aggregate it, rank it, or left-join a *full* ranked comparison."""
    allowed = {"dataset", "where", "group_by", "metrics", "rank_by", "descending", "limit", "join", "on",
               "include_rows"}
    if not isinstance(spec, dict) or set(spec) - allowed:
        raise ValueError("Use only the listed calculation inputs.")
    if any(type(spec[k]) is not bool for k in ("descending", "include_rows") if k in spec):
        raise ValueError("Use true or false for descending and include_rows.")
    if "limit" in spec and (type(spec["limit"]) is not int or not 1 <= spec["limit"] <= datasets.MAX_ROWS):
        raise ValueError("limit is a positive whole number of output rows.")
    left = select(tables, spec.get("dataset"), objective=objective)
    right = select(tables, spec["join"], objective=objective) if spec.get("join") else None
    if left["issues"] or right and right["issues"]:
        raise ValueError("A collection is incomplete. Resolve its coverage gaps before calculating.")
    where = spec.get("where", {})
    if not isinstance(where, dict):
        raise ValueError("where is an object of column: value, [values] or {comparison: value}.")
    where = dict(where)
    group, rank, on = (spec.get(k) for k in ("group_by", "rank_by", "on"))
    keys = [group] if isinstance(group, str) else group
    if group is not None and (not isinstance(keys, list) or not 1 <= len(keys) <= 3
                              or not all(isinstance(k, str) and k for k in keys)):
        raise ValueError("group_by is a column name or a list of up to three.")
    if any(not isinstance(v, str) for v in (rank, on) if v is not None):
        raise ValueError("Use column names for ranking and joins.")
    specs = _metric_specs(spec.get("metrics"))
    if bool(on) != bool(right) or (right and (group or left is right)):
        raise ValueError("Join two different datasets on one key, or group a single dataset.")
    if group and left["source"] in datasets.ZIP_SETS:
        raise ValueError("Rank county ZIPs directly. They are already one row per ZIP.")
    for field in ("county", "state"):
        if field in where and not isinstance(where[field], dict):
            values = _values(where[field])
            where[field] = sorted(v.removesuffix(" county") for v in values) if field == "county" else \
                sorted(STATE_CODES.get(v, v.upper()) for v in values)
    if right and right["source"] in datasets.ZIP_SETS:
        if on != "zip" or left["source"] not in datasets.PROPERTY_ROWS:
            raise ValueError("Join properties to a county comparison on zip.")
        # County is a property attribute, not something a ZIP or city can establish.
        for field in ("county", "state"):
            exact = str(right["scope"][field])
            if field == "county":
                exact = exact.casefold().removesuffix(" county")
            if field in where and (isinstance(where[field], dict) or _values(where[field]) != _values(exact)):
                raise ValueError(f"The {field} filter conflicts with the comparison market.")
            where[field] = exact
    if left["source"] in datasets.ZIP_SETS and (right or rank and where):
        raise ValueError("Rank the full county first. Do not filter the ZIP universe.")
    columns = {k for row in left["rows"] for k in row}
    named = set(where) | {_field(k)[0] for k in keys or []} | ({on} if on else set())
    if not right:
        named |= {field for _, field, _ in specs if field}
    if left["rows"] and named - columns:
        raise ValueError(f"Not a column in {left['source']}: {sorted(named - columns)}. "
                         f"Columns: {sorted(columns)[:120]}.")
    rows, unknown, excluded = _filter(left["rows"], where)
    selected = len(rows)
    operations = ["filter"] if where else []
    facts = {
        "base": left["source"], "dataset": left["id"], "where": where, "group_by": group, "rank_by": rank,
        "descending": spec.get("descending", True), "selected": selected, "excluded": excluded,
        "unknown": len(unknown),
    }
    comparison, unranked = rows, []
    if right:
        comparison, reference = right["rows"], right["rows"]
        if rank:
            # The whole right side is ranked first. Its unrankable rows still match, with their reason.
            comparison, missing = _rank(comparison, rank, spec.get("descending", True),
                                        strict=right["source"] in datasets.ZIP_SETS, tiebreak=(on,))
            reference = [*comparison, *missing]
            operations.append("rank")
            if missing:
                facts["unranked"] = len(missing)
        rows = _join(rows, reference, on)
        operations.append("join")
        if rank:
            rows.sort(key=lambda r: (r.get("rank", math.inf), str(r.get(on, ""))))
        joined = {k for row in rows for k in row}
        if {field for _, field, _ in specs if field} - joined:
            raise ValueError(f"Not a column after the join: {sorted({f for _, f, _ in specs if f} - joined)}.")
    elif keys:
        rows = _group(rows, keys, specs)
        operations.append("group")
        if specs:
            operations.append("aggregate")
        facts["group_count"] = len(rows)
    if specs and not keys:
        matched = [r for r in rows if not r.get("reason")]
        facts["metrics"] = {name: _metric(matched, op, field) for op, field, name in specs}
        operations.append("aggregate")
    if rank and not right:
        if rank not in {k for row in rows for k in row}:
            raise ValueError(f"rank_by must be a column of the result: {sorted({k for r in rows for k in r})[:60]}.")
        rows, unranked = _rank(rows, rank, spec.get("descending", True),
                               strict=left["source"] in datasets.ZIP_SETS, tiebreak=keys or ("zip", "address"))
        operations.append("rank")
        comparison = rows
    if keys:
        facts["groups"] = rows[:10]
    rows = [*rows, *unranked, *unknown]
    gaps = Counter(r["reason"] for r in rows if r.get("reason"))
    # Counts describe the full match. A top-N limit only trims the returned rows.
    matched_rows = rows
    if right:
        facts.update(join=right["source"], comparison=right["id"], on=on,
                     matched=sum(1 for r in matched_rows if not r.get("reason")))
    if rank:
        facts.update(ranked_against=len(comparison), ties="competition: 1, 2, 2, 4")
        if unranked:
            facts["unranked"] = len(unranked)
    basis = right or left
    if basis["source"] in datasets.ZIP_SETS:
        facts["market"] = basis["scope"]
        if rank:
            facts["top"] = [{k: r[k] for k in ("zip", rank, "rank")} for r in comparison[:3]]
            if right:
                hits = Counter(r["zip"] for r in matched_rows if "rank" in r)
                matches = [{"zip": r["zip"], "rank": r["rank"], rank: r[rank], "leads": hits[r["zip"]]}
                           for r in comparison if r["zip"] in hits]
                facts.update(matching_zips=len(matches), first_matches=matches[:10])
                if matches:
                    facts["last_match"] = matches[-1]
    if left["source"] in datasets.PROPERTY_ROWS and not keys:
        facts["missing_addresses"] = sum(not r.get("address") for r in matched_rows)
    if spec.get("limit"):
        rows = rows[:spec["limit"]]
        facts["limit"] = spec["limit"]
    facts.update(operations=operations, output_rows=len(rows), reasons=dict(gaps),
                 coverage_gaps=left["issues"][:6], preview_only=rows[:5])
    if specs:
        facts["metric_names"] = [name for _, _, name in specs]
    return facts, rows


def window(market):
    months = market.get("months", [])
    if not months:
        return market.get("window", "").removeprefix("Market Finder: ")
    labels = [date.fromisoformat(month).strftime("%b %Y") for month in months]
    if market.get("last_months") and len(labels) > 1:
        return f"{labels[0]} through {labels[-1]}"
    return ", ".join(labels)


# Sold Properties labels → DataSift system list titles.
_LIST_FOR = {
    "absentee": "Absentee Owners",
    "free and clear": "Free & Clear",
    "high equity": "High Equity",
    "senior": "Senior Homeowners",
    "tired landlord": "Tired Landlord",
    "vacant": "Vacant",
    "tax delinquent": "Tax Delinquent",
    "heirs": "Estate and Heirs",
    "probate": "Probate",
    "lis pendens": "Pre-Foreclosures - Lis Pendens",
    "low income": "Low Income",
    "bad credit": "Low Credit Score",
    "hoa lien": "HOA Liens",
    "obituary property": "Obituary",
    "divorce property": "Divorce",
}


def _norm(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).strip()


def _rank_phrase(row, metric):
    unit = metric.replace("_", " ")
    if row[metric] == 1 and unit.endswith("transactions"):
        unit = unit.removesuffix("s")
    return f"ZIP {row['zip']} ranks {row['rank']} with {row[metric]:,} {unit}"


def distressor_overlap(sales, records):
    """Top sold-property distressors, and how many of our records carry the matching system list."""
    sold = Counter(flag for row in sales for flag in row.get("distressors") or [])
    listed = Counter(_norm(name) for row in records for name in row.get("system_lists") or [])
    rows = []
    for flag, count in sold.most_common(5):
        system = _LIST_FOR.get(_norm(flag))
        rows.append({
            "distressor": flag, "sales": count, "system_list": system,
            "records": listed.get(_norm(system), 0) if system else None,
        })
    return rows


def rank_summary(facts, *, tables=None, objective=""):
    """The operator gets the same verified numbers as the attachment, even after a terse model reply."""
    market = facts["market"]
    source = "Sold Properties" if "sold-zips" in (facts["base"], facts.get("join")) else "Market Finder"
    county = market["county"]
    if not county.casefold().endswith(" county"):
        county += " County"
    metric = facts["rank_by"]
    tables = tables or []
    lines = []
    if facts.get("join"):
        noun = "records" if facts["base"] in {"records", "preset-records"} else "properties"
        total = facts["selected"] + facts["excluded"] + facts.get("unknown", 0)
        lines.append(f"You have {total:,} {noun}.")
        if facts["excluded"]:
            lines.append(f"{facts['excluded']:,} are outside {county}.")
        lines.append(f"{facts['selected']:,} are in {county}.")
        matches = facts.get("first_matches") or []
        if facts.get("matching_zips") == 1 and matches:
            lines.append(f"All {matches[0]['leads']:,} of those are in ZIP {matches[0]['zip']}.")
        elif facts.get("matching_zips"):
            lines.append(f"Those {noun} sit in {facts['matching_zips']:,} ZIPs.")
        lines.append(f"{county} has {facts['ranked_against']:,} ZIPs with investor sales.")
        if facts.get("top"):
            lines.append("; ".join(_rank_phrase(row, metric) for row in facts["top"]) + ".")
        shown = matches if facts.get("matching_zips", 0) <= 5 else [matches[0], facts["last_match"]]
        if facts.get("matching_zips", 0) > 5:
            lines.append(f"Your leads span {facts['matching_zips']} ZIPs. Here are the highest and lowest ranks.")
        named = {row["zip"] for row in facts.get("top") or []}
        for row in shown:
            if facts.get("matching_zips") != 1:
                lines.append(f"{row['leads']:,} of your {noun} are in ZIP {row['zip']}, which ranks {row['rank']}.")
            if row["zip"] not in named:
                lines.append(_rank_phrase(row, metric) + ".")
    else:
        lines.append(f"I ranked {facts['ranked_against']} ZIPs in {county}.")
        if facts.get("top"):
            lines.append("; ".join(_rank_phrase(row, metric) for row in facts["top"]) + ".")
    lines.append(f"{source}, {market['state']}, {window(market)}.")
    if market.get("filters"):
        lines.append("Filtered by " + ", ".join(k.replace("_", " ") for k in market["filters"]) + ".")
    sales = source_rows(tables, "sold-properties")
    records = source_rows(tables, facts.get("base"))
    if sales is not None:
        held = sum(1 for row in sales if row.get("is_in_my_records") in (True, "true", "True", 1))
        lines.append(f"{held:,} of {len(sales):,} sold properties are already in your records.")
    asked = objective.casefold()
    profile = sold_profile(tables, objective)
    if profile:
        lines.append(profile)
    if sales is not None and records is not None and ("distress" in asked or "system list" in asked):
        county_records = [r for r in records if _norm(r.get("county", "")).removesuffix(" county")
                          == _norm(market["county"]).removesuffix(" county")]
        if county_records and not any("system_lists" in row for row in county_records):
            lines.append("The records were read without system lists, so I can't compare those.")
        else:
            bits = []
            for row in distressor_overlap(sales, county_records or records):
                sales_word = "sale" if row["sales"] == 1 else "sales"
                if row["system_list"] is None:
                    bits.append(f"{row['distressor']} ({row['sales']:,} {sales_word}; no matching system list)")
                else:
                    bits.append(f"{row['distressor']} ({row['sales']:,} {sales_word}; "
                                f"{row['records']:,} of your records on {row['system_list']})")
            if bits:
                lines.append("Most common sold distressors: " + "; ".join(bits) + ".")
    return " ".join(lines)


_NAMES = {"avg": "average", "median": "median", "sum": "total", "min": "lowest", "max": "highest",
          "count": "count of", "count_distinct": "distinct", "share": "share with"}


def _number_text(value):
    if isinstance(value, float):
        return f"{value:,.2f}".rstrip("0").rstrip(".")
    if isinstance(value, int):
        return f"{value:,}"
    return str(value)


def metric_text(name, result):
    op, _, field = name.partition("_")
    if name.startswith("count_distinct_"):
        op, field = "count_distinct", name.removeprefix("count_distinct_")
    label = field.replace("custom.", "").replace("_", " ")
    value = "no usable values" if result["value"] is None else _number_text(result["value"])
    if result.get("unit") == "percent" and result["value"] is not None:
        value += "%"
    text = f"{_NAMES.get(op, op)} {label}: {value}" if field else f"count: {value}"
    notes = []
    if result.get("missing"):
        notes.append(f"{result['missing']} missing")
    if result.get("invalid"):
        notes.append(f"{result['invalid']} not usable")
    if notes and field:
        text += f" (from {result['used']}; " + ", ".join(notes) + ")"
    return text


def _share(rows, field):
    values = [row.get(field) for row in rows if row.get(field) not in (None, "", [])]
    if not values:
        return None
    counts = Counter(str(v) for v in values)
    label, n = counts.most_common(1)[0]
    return label, n, len(values), round(100 * n / len(values), 1)


def _spread(rows, field):
    numbers = sorted(n for n in (datasets.number(row.get(field)) for row in rows) if n is not None)
    if not numbers:
        return None
    mid = numbers[len(numbers) // 2]
    lo, hi = numbers[len(numbers) // 4], numbers[(3 * len(numbers)) // 4]
    return lo, mid, hi, len(numbers)


def sold_profile(tables, objective=""):
    """Buy box and list mix from Sold Properties rows. Empty when the ask did not request them."""
    asked = (objective or "").casefold()
    wants_box = bool(re.search(r"\b(?:buy box|buy block|bands?)\b", asked))
    wants_lists = bool(re.search(
        r"\b(?:list combination|prominent list|most (?:common|prominent) list|distress\w*|system lists?)\b", asked
    ))
    if not wants_box and not wants_lists:
        return ""
    # The sales already in the account are a slice of the market and can't describe it.
    sales = source_rows([t for t in tables or [] if not in_account_only(t.get("scope"))], "sold-properties")
    if not sales:
        return ""
    bits = []
    if wants_box:
        if mode := _share(sales, "property_type_group"):
            bits.append(f"{mode[0].replace('_', ' ')} {mode[3]}%")
        if mode := _share(sales, "beds"):
            bits.append(f"{mode[0]} bed {mode[3]}%")
        if spread := _spread(sales, "sale_amount"):
            bits.append(f"sale price {_number_text(spread[0])} to {_number_text(spread[2])} "
                        f"(median {_number_text(spread[1])})")
        year_field = "year_built" if any(row.get("year_built") not in (None, "") for row in sales) else "year"
        if spread := _spread(sales, year_field):
            bits.append(f"year built {_number_text(spread[0])} to {_number_text(spread[2])} "
                        f"(median {_number_text(spread[1])})")
    if wants_lists:
        flags = Counter(flag for row in sales for flag in row.get("distressors") or [])
        top = flags.most_common(3)
        if top:
            bits.append("top lists: " + "; ".join(
                f"{name} {round(100 * count / len(sales), 1)}%" for name, count in top
            ))
    if not bits:
        return ""
    lead = "Buy box: " if wants_box else "Sold Properties: "
    return lead + "; ".join(bits) + "."


def summary(facts, label):
    """A plain-language result from the verified facts, for any dataset and any calculation."""
    noun = label or facts["base"].replace("-", " ")
    parts = [f"{facts['selected']:,} matching {noun}"]
    if facts.get("excluded"):
        parts[0] += f" ({facts['excluded']:,} excluded by the filters)"
    text = parts[0] + "."
    if facts.get("metrics"):
        text += " " + "; ".join(metric_text(n, r) for n, r in facts["metrics"].items()) + "."
    if facts.get("group_count") is not None:
        keys = facts["group_by"] if isinstance(facts["group_by"], list) else [facts["group_by"]]
        shown = []
        for row in facts["groups"]:
            name = " / ".join(str(row[k]) for k in keys)
            extras = [f"{n.replace('_', ' ')} {_number_text(row[n])}" for n in facts.get("metric_names", [])
                      if n != "count" and row.get(n) is not None]
            shown.append(f"{name}: {row['count']:,}" + (f" ({', '.join(extras)})" if extras else ""))
        by = " and ".join(k.replace("_", " ") for k in keys)
        text += f" {facts['group_count']:,} groups by {by}."
        if shown:
            lead = f" Top {len(shown)}: " if len(shown) < facts["group_count"] else " "
            text += lead + "; ".join(shown) + "."
    elif facts.get("rank_by") and not facts.get("join") and facts.get("preview_only"):
        top = [r for r in facts["preview_only"] if "rank" in r][:3]
        if top:
            name = next((k for k in ("address", "title", "name", "zip", "neighborhood", "label") if k in top[0]), "")
            text += " Top: " + "; ".join(f"{r['rank']}. {r.get(name, '')} ({_number_text(r[facts['rank_by']])})"
                                         for r in top) + "."
    if facts.get("unranked"):
        text += f" {facts['unranked']} had no {facts['rank_by'].replace('_', ' ')} to rank."
    return text


def report(rows: list[dict], name: str) -> dict:
    """A deterministic attachment, not a model transcription. Keep spreadsheet formulas inert."""
    def cell(value):
        if isinstance(value, list):
            value = "; ".join(map(str, value))
        if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
            value = "'" + value
        return value

    fields = list(dict.fromkeys(k for row in rows for k in row))
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader()
    for row in rows:
        writer.writerow({k: cell(v) for k, v in row.items()})
    return {"name": f"{name}.csv", "content": stream.getvalue()}


# ── Outcomes computed straight from the stored rows ─────────────────────────

LIST_COLUMNS = {"lists": "list_count", "system_lists": "system_list_count"}
_ID_LIKE = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}|\d+", re.I)
_PLACE_FILTERS = {"any_county", "any_property_state"}
_STACK_FILTERS = {"list_count", "system_list_count"}
PROPERTY_TYPES = {
    "sfr": ("sfr", "single family", "single family residence", "single family residential", "single family home",
            "single family homes"),
    "condo": ("condo", "condos", "condominium", "condominiums"),
    "townhouse": ("townhouse", "townhouses", "townhome", "townhomes"),
    "mobile": ("mobile", "mobile home", "mobile homes", "manufactured"),
    "multi": ("multi", "multi family", "multifamily", "multi family residential"),
    "land": ("land", "vacant land", "land residential"),
}


def county_key(value):
    text = re.sub(r"^saint ", "st ", _norm(value or ""))
    return text.removesuffix(" county").strip()


def state_key(value):
    return datasets._state(value)


def place_text(county="", state=""):
    name = re.sub(r"\s+county$", "", " ".join(str(county or "").split()), flags=re.I)
    if name and name == name.casefold():
        name = name.title()
    return ", ".join(p for p in (f"{name} County" if name else "", state) if p)


def property_type(value):
    key = _norm(value or "")
    return next((kind for kind, names in PROPERTY_TYPES.items() if key in names), key)


def property_types(value):
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,|]", str(value or ""))
    return sorted({property_type(v) for v in items if str(v).strip()})


def day(stamp):
    """The calendar day of a timestamp, or '' when there isn't a usable one."""
    match = re.match(r"\d{4}-\d{2}-\d{2}", str(stamp or ""))
    if not match:
        return ""
    try:
        date.fromisoformat(match[0])
    except ValueError:
        return ""
    return match[0]


def _shown(value):
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, dict):
        return "(" + filters_text(value) + ")"
    if isinstance(value, (list, tuple)):
        return ", ".join("any" if v is None else _shown(v) for v in value)
    return str(value)


def filters_text(filters):
    """Every filter that was applied, with its value."""
    if not isinstance(filters, dict) or not filters:
        return "none"
    return "; ".join(f"{str(k).replace('_', ' ')}: {_shown(v)}" for k, v in filters.items())


def _record_filters(scope):
    filters = (scope or {}).get("filters") or {}
    if not isinstance(filters, dict):
        return {}
    inner = filters.get("must")
    if isinstance(inner, dict):
        return {**inner, **{k: v for k, v in filters.items() if k not in ("must", "account") and v}}
    return {k: v for k, v in filters.items() if k != "account"}


def _place_filter(filters, key):
    value = filters.get(key)
    items = value if isinstance(value, (list, tuple)) else [value] if value else []
    return {(county_key if key == "any_county" else state_key)(v) for v in items}


def narrowing(scope, county="", state=""):
    """Record filters that leave part of the county or account out."""
    out = {}
    filters = _record_filters(scope)
    wanted = {"any_county": county_key(county), "any_property_state": state_key(state)}
    for key, value in filters.items():
        if key in _PLACE_FILTERS and wanted[key] and wanted[key] in _place_filter(filters, key):
            continue
        if key in _STACK_FILTERS and isinstance(value, (list, tuple)) and len(value) == 2 \
                and value[0] in (None, 0, "0") and value[1] in (None, ""):
            continue
        out[key] = value
    return out


def _distinct(rows, source):
    kept, seen = [], set()
    for row in rows:
        key = _row_key(row, source)
        if key is not None:
            if key in seen:
                continue
            seen.add(key)
        kept.append(row)
    return kept


def in_place(row, county="", state=""):
    """True inside, False outside, None when the row doesn't say."""
    verdicts = []
    if county:
        have = county_key(row.get("county"))
        verdicts.append(have == county_key(county) if have else None)
    if state:
        have = state_key(row.get("state"))
        verdicts.append(have == state_key(state) if have else None)
    if False in verdicts:
        return False
    return None if None in verdicts else True


def _memberships(row, columns, names):
    """{list key: display name}, or None when the row's lists are unknown."""
    members = {}
    for column in columns:
        value = row.get(column)
        stated = datasets.number(row.get(LIST_COLUMNS[column]))
        kept = datasets.number(row.get(f"{column}_count"))
        if value is None:
            if stated or kept:
                return None
            continue
        if not isinstance(value, list):
            return None
        for item in value:
            label = " ".join(str(item).split())
            if not label:
                continue
            if _ID_LIKE.fullmatch(label):
                title = names.get(label.casefold())
                if title:
                    label = title
                elif not label.isdigit():
                    members.setdefault(f"\0{label.casefold()}", "an unnamed list")
                    continue
            members.setdefault(label.casefold(), label)
    return members


def list_names(tables):
    """List ID → title, from any list catalog read for this assignment."""
    return {str(row["uuid"]).casefold(): " ".join(str(row["title"]).split())
            for t in tables or [] if t.get("source") in ("lists", "system-lists") and not t.get("issues")
            for row in t.get("rows") or [] if row.get("uuid") and row.get("title")}


def list_combinations(table, *, county="", state="", columns=tuple(LIST_COLUMNS), names=None):
    """Distinct records per exact set of lists. Order and repeats inside one record don't matter."""
    source = table.get("source", "records")
    scope = table.get("scope") or {}
    rows = _distinct(table.get("rows") or [], source)
    present = [c for c in columns if any(isinstance(r.get(c), list) for r in rows)]
    facts = {
        "dataset": table.get("id"), "source": source, "as_of": table.get("as_of") or "",
        "county": county, "state": state, "filters": _record_filters(scope),
        "narrowed_by": narrowing(scope, county, state),
        "columns": present, "read": len(rows), "duplicates": len(table.get("rows") or []) - len(rows),
        "complete": not table.get("issues") and table.get("complete") is not False,
    }
    if scope.get("preset"):
        facts["preset"] = scope["preset"]
    if elsewhere := {k: v for k, v in facts["narrowed_by"].items()
                     if k in _PLACE_FILTERS and (county if k == "any_county" else state)}:
        facts["elsewhere"] = elsewhere
    # A read the source already limited to exactly this county places the rows that don't repeat it.
    only_here = bool(county) and _place_filter(facts["filters"], "any_county") == {county_key(county)}
    inside, outside, unplaced = [], 0, 0
    for row in rows:
        verdict = in_place(row, "" if only_here and not county_key(row.get("county")) else county, state)
        if verdict:
            inside.append(row)
        elif verdict is None:
            unplaced += 1
        else:
            outside += 1
    facts.update(in_scope=len(inside), outside=outside, unplaced=unplaced)
    whole = source == "records" and not facts["narrowed_by"] and not _PLACE_FILTERS & set(facts["filters"])
    if whole:
        facts["account_total"] = len(rows)
    if rows and not present:
        facts["no_lists"] = True
        return facts, []
    counts, labels, unlisted, unknown, unnamed = Counter(), {}, 0, 0, set()
    for row in inside:
        members = _memberships(row, list(columns), names or {})
        if members is None:
            unknown += 1
            continue
        unnamed.update(k for k in members if k.startswith("\0"))
        if not members:
            unlisted += 1
            continue
        key = frozenset(members)
        counts[key] += 1
        for k, label in members.items():
            labels.setdefault(k, label)
    combos = []
    for key, n in counts.items():
        ordered = sorted(key)
        combos.append({"lists": [labels[k] for k in ordered], "combination": " + ".join(labels[k] for k in ordered),
                       "records": n})
    combos.sort(key=lambda c: (-c["records"], c["combination"].casefold()))
    facts.update(combination_count=len(combos), combinations=combos[:10], unlisted=unlisted,
                 unknown_lists=unknown, unnamed_lists=len(unnamed))
    return facts, combos


def in_account_only(scope):
    filters = (scope or {}).get("filters") or {}
    return isinstance(filters, dict) and _flag(filters.get("in_my_records")) is True


def other_sale_filters(scope):
    filters = (scope or {}).get("filters") or {}
    return {k: v for k, v in filters.items() if k != "in_my_records"} if isinstance(filters, dict) else {}


def sale_coverage(table):
    """(rows read, rows the source reported, complete)."""
    rows = table.get("rows") or []
    stats, scope = table.get("coverage") or {}, table.get("scope") or {}
    total = next((n for n in (stats.get("total"), scope.get("sales"), stats.get("fetched")) if type(n) is int), None)
    fetched = stats.get("fetched", len(rows))
    complete = (not table.get("issues") and table.get("complete") is not False and total is not None
                and total == len(rows) and fetched == len(rows)
                and scope.get("sales", total) == total)
    return len(rows), total, complete


def sale_window(scope):
    months = sorted(str(m) for m in (scope or {}).get("months") or [])
    try:
        labels = [date.fromisoformat(m[:10] if len(m) > 7 else m + "-01").strftime("%b %Y") for m in months]
    except ValueError:
        return ""
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    index = [int(m[:4]) * 12 + int(m[5:7]) for m in months]
    if index[-1] - index[0] + 1 == len(labels):
        return f"{labels[0]} through {labels[-1]} ({len(labels)} months)"
    return ", ".join(labels)


# Sold Properties filters: the words for each distressor, and the columns that can show a bound on a row.
SALE_FLAGS = {
    "is_vacant_property": ("vacant", "vacancy", "vacancies"),
    "is_absentee_owners": ("absentee", "absentee owner", "absentee owners", "absentee owned"),
    "is_oos_owners": ("out of state", "out of state owner", "out of state owners", "oos owners"),
    "is_high_equity": ("high equity",),
    "is_free_and_clear": ("free and clear",),
    "is_pre_probate": ("pre probate",),
    "is_probate_properties": ("probate", "probates"),
    "is_recent_deliquent": ("tax delinquent", "tax delinquency", "tax delinquencies", "delinquent taxes"),
    "is_state_tax": ("tax lien", "tax liens"),
    "is_tired_landlord": ("tired landlord", "tired landlords"),
    "is_senior_homeowners": ("senior", "seniors", "senior owner", "senior owners", "senior homeowner"),
    "is_heirs_property": ("heirs", "heir"),
    "is_divorce_property": ("divorce", "divorced", "divorces"),
    "is_bankruptcy_property": ("bankruptcy", "bankruptcies", "bankrupt"),
    "is_lis_pendens": ("lis pendens",),
    "is_notice_of_foreclosure": ("foreclosure", "foreclosures", "notice of foreclosure"),
    "is_notice_of_default": ("notice of default",),
    "is_hoa_lien": ("hoa lien", "hoa liens"),
    "is_federal_lien": ("federal lien", "federal liens"),
    "is_zombie_property": ("zombie",),
    "is_eviction": ("eviction", "evictions"),
    "is_inheritance_property": ("inheritance", "inherited"),
    "is_bad_credit": ("bad credit",),
    "is_court_order": ("court order", "court orders"),
    "is_criminal_felony": ("criminal felony",),
    "is_estate_sales": ("estate sale", "estate sales"),
    "is_final_judgment": ("final judgment", "foreclosure final judgment"),
    "is_judgment_liens": ("judgment lien", "judgment liens"),
    "is_low_income": ("low income",),
    "is_obituary_property": ("obituary", "obituaries"),
    "is_other_lien": ("other lien", "other liens"),
    "is_short_term_loan": ("short term loan", "short term loans"),
}
SALE_BOUNDS = {
    "equity": ("equity_percentage_est", "equity_percent", "equity"),
    "beds": ("bedroom_count", "beds", "bedrooms"),
    "baths": ("bath_count", "baths", "bathrooms"),
    "value": ("property_value",),
    "year_built": ("year_built",),
    "lot_sqft": ("area_lot_sf", "lot_sqft"),
}
_FLAG_NAMES = {name: code for code, names in SALE_FLAGS.items()
               for name in (_norm(code), _norm(code.removeprefix("is_")), *names)}


def sale_flag(value):
    return _FLAG_NAMES.get(_norm(value), str(value).strip().casefold())


def _items(value):
    items = value if isinstance(value, (list, tuple)) else re.split(r"[,|]", "" if value is None else str(value))
    return [str(v).strip() for v in items if str(v).strip()]


def sale_filters(filters):
    """Sold Properties filters in one comparable form. Empty values and the in-records flag drop out."""
    out = {}
    for key, value in (filters or {}).items() if isinstance(filters, dict) else ():
        if key == "in_my_records" or value in (None, "", []):
            continue
        if key in ("property_types", "exclude_property_types"):
            out[key] = property_types(value)
        elif key in ("zips", "exclude_zips"):
            out[key] = sorted({datasets._zip(v) or v for v in _items(value)})
        elif key in ("neighborhoods", "exclude_neighborhoods"):
            out[key] = sorted({_norm(v) for v in _items(value)})
        elif key == "distressors":
            out[key] = sorted({sale_flag(v) for v in _items(value)})
        elif key.rpartition("_")[0] in SALE_BOUNDS and datasets.number(value) is not None:
            out[key] = int(datasets.number(value))
        else:
            out[key] = value
    return out


def sale_months(scope):
    return sorted({str(m)[:7] for m in (scope or {}).get("months") or []})


def _sale_month(row):
    text = str(row.get("sale_date") or "").strip()
    if re.fullmatch(r"(?:19|20)\d{6}", text):
        text = f"{text[:4]}-{text[4:6]}-{text[6:]}"
    if us := re.fullmatch(r"(\d{1,2})/\d{1,2}/(\d{4})", text):
        text = f"{us[2]}-{int(us[1]):02d}"
    return text[:7] if re.match(r"\d{4}-(?:0[1-9]|1[0-2])", text) else ""


def _one_of(value, allowed):
    return (value in allowed) if value else None


def sale_checks(filters, months=()):
    """What a returned sale has to show for these filters and months, for evidence.check_rows."""
    checks = {}
    if months:
        checks["months"] = lambda r: _one_of(_sale_month(r), months)
    for key, want in filters.items():
        name, _, side = key.rpartition("_")
        if key == "zips":
            checks[key] = lambda r, w=want: _one_of(datasets._zip(r.get("zip")), w)
        elif key == "neighborhoods":
            checks[key] = lambda r, w=want: _one_of(_norm(r.get("neighborhood") or ""), w)
        elif key == "property_types":
            checks[key] = lambda r, w=want: _one_of(property_type(r.get("property_type_group")), w)
        elif key == "exclude_property_types":
            def kept(r, w=want):
                inside = _one_of(property_type(r.get("property_type_group")), w)
                return None if inside is None else not inside
            checks[key] = kept
        elif key == "distressors":
            checks[key] = lambda r, w=want: (bool({sale_flag(f) for f in r["distressors"]} & set(w))
                                             if isinstance(r.get("distressors"), list) else None)
        elif name in SALE_BOUNDS and side in ("min", "max"):
            def bound(r, cols=SALE_BOUNDS[name], limit=want, low=side == "min"):
                have = next((n for c in cols if (n := datasets.number(r.get(c))) is not None), None)
                return None if have is None else have >= limit if low else have <= limit
            checks[key] = bound
    return checks


def left_out(rows, excluded):
    """(rows kept, per-condition counts of rows that can't be judged) for exclusions the source can't apply.

    `excluded` is {exclude_<filter>: values}. A row missing that column is never kept or dropped silently.
    """
    inside = sale_checks({k.removeprefix("exclude_"): v for k, v in excluded.items()})
    if len(inside) != len(excluded):
        return [], {k: len(rows) or 1 for k in excluded}
    kept, unknown = [], Counter()
    for row in rows:
        verdicts = {name: check(row) for name, check in inside.items()}
        if any(v is True for v in verdicts.values()):
            continue
        missing = [name for name, v in verdicts.items() if v is None]
        unknown.update(missing)
        if not missing:
            kept.append(row)
    return kept, dict(unknown)


def sale_id(row):
    key = _row_key(row, "sold-properties")
    return ":".join(key) if key else ""


def _sale_rows(table):
    """(matched rows, rows without a flag, rows that contradict the read, contradictions per filter)."""
    scope = table.get("scope") or {}
    sliced = in_account_only(scope)
    checks = sale_checks(sale_filters(scope.get("filters")), sale_months(scope))
    matched, unknown, conflict, outside = [], 0, 0, Counter()
    for row in _distinct(table.get("rows") or [], "sold-properties"):
        flag = _flag(row.get("is_in_my_records")) if row.get("is_in_my_records") is not None else None
        # The source applied these itself, so only a value that contradicts them counts here.
        wrong = [name for name, check in checks.items() if check(row) is False]
        if in_place(row, scope.get("county", ""), scope.get("state", "")) is False:
            conflict += 1
        elif wrong:
            conflict += 1
            outside.update(wrong)
        elif sliced:
            if flag is False:
                conflict += 1
            else:
                matched.append(row)
        elif flag is None:
            unknown += 1
        elif flag:
            matched.append(row)
    return matched, unknown, conflict, dict(outside)


def sold_overlap(table):
    """Sold Properties sales that are in the account. Only that source and its own in-records flag count."""
    if table.get("source") != "sold-properties":
        raise ValueError("Only Sold Properties rows can show which sales are in the account.")
    scope = table.get("scope") or {}
    read, total, complete = sale_coverage(table)
    sliced = in_account_only(scope)
    matched, unknown, conflict, outside = _sale_rows(table)
    window = sale_window(scope)
    facts = {
        "dataset": table.get("id"), "source": "sold-properties", "as_of": table.get("as_of") or "",
        "county": scope.get("county", ""), "state": scope.get("state", ""), "window": window,
        "months": list(scope.get("months") or []), "filters": dict(scope.get("filters") or {}),
        "coverage": {"fetched": read, "total": total, "complete": complete},
        "in_account_only": sliced, "unknown": unknown, "conflicting": conflict,
    }
    if outside:
        facts["outside"] = outside
    if not sliced:
        facts["market_sales"] = read
    known = complete and not unknown and not conflict and bool(window)
    facts["overlap"] = len(matched) if known else None
    facts["seen"] = len(matched)
    if known:
        facts["properties"] = len({str(r.get("property_id") or r.get("address") or i) for i, r in enumerate(matched)})
    return facts, matched if known else []


def sale_group(scope):
    """Reads that share this key describe the same sales."""
    scope = scope or {}
    return json.dumps([county_key(scope.get("county")), state_key(scope.get("state")), sale_months(scope),
                       sale_filters(scope.get("filters"))], sort_keys=True, default=str)


def sale_disagreements(tables):
    """Where Sold Properties reads of the same place, months and filters contradict each other."""
    groups = {}
    for t in tables:
        scope = t.get("scope") or {}
        if not sale_window(scope):
            continue
        facts, _ = sold_overlap(t)
        matched = _sale_rows(t)[0]
        rows = _distinct(t.get("rows") or [], "sold-properties")
        groups.setdefault(sale_group(scope), []).append({
            "id": t.get("id"), "found": {sale_id(r) for r in matched}, "complete": facts["overlap"] is not None,
            "whole": facts["coverage"]["complete"],
            "population": None if facts["in_account_only"] else {sale_id(r) for r in rows},
            "counts": (len(matched), len(rows)), "named": all(sale_id(r) for r in rows)})
    problems = []
    for reads in groups.values():
        if all(r["named"] for r in reads):
            problems += evidence.reconcile(reads)
            continue
        for i, read in enumerate(reads):  # Without IDs only the totals can be compared.
            for other in reads[i + 1:]:
                (a, whole_a), (b, whole_b) = read["counts"], other["counts"]
                if (read["complete"] and other["complete"] and a != b
                        or other["whole"] and other["population"] is not None and a > whole_b
                        or read["whole"] and read["population"] is not None and b > whole_a):
                    problems.append({"reads": [read["id"], other["id"]], "kind": "missing_matches",
                                     "count": abs(a - b) or 1})
    return problems


def countywide_sales(table):
    """A complete, dated Sold Properties pull for a whole county. A property type is the only filter allowed."""
    scope = table.get("scope") or {}
    filters = scope.get("filters") or {}
    return (table.get("source") == "sold-properties" and bool(table.get("rows")) and sale_coverage(table)[2]
            and isinstance(filters, dict) and not set(filters) - {"property_types"}
            and bool(county_key(scope.get("county")) and state_key(scope.get("state")))
            and bool(sale_window(scope)) and bool(day(table.get("as_of"))) and not _sale_rows(table)[2])


def _span(value, money=False):
    if not isinstance(value, dict) or value.get("low") is None or value.get("high") is None:
        return ""
    if money:
        return f"${_number_text(value['low'])} to ${_number_text(value['high'])}"
    return f"{value['low']} to {value['high']}"


def _zips(value):
    return sorted({z for v in _items(value) if (z := datasets._zip(v))})


def _box_criteria(box, avatar, search, types):
    """The search a buy box stands for, or None when it has none or contradicts its own description."""
    zips, searched = _zips(avatar.get("zips")), _zips(search.get("zips"))
    if property_types(search.get("property_types")) != types or zips and searched != zips:
        return None
    base = {}
    if _span(avatar.get("year_built")):
        base.update(extra_year_built_min=avatar["year_built"]["low"], extra_year_built_max=avatar["year_built"]["high"])
    if _span(avatar.get("value_band")):
        base.update(value_min=avatar["value_band"]["low"], value_max=avatar["value_band"]["high"])
    rungs = [box.get("base"), *(r for k in ("buckets", "combinations", "stack", "ai_score_breakdown")
                                for r in box.get(k) or [])]
    options = [r["siftmap_filters"] for r in rungs
               if isinstance(r, dict) and isinstance(r.get("siftmap_filters"), dict) and r["siftmap_filters"]]
    if any(_map_value(o.get(k)) != _map_value(v) for o in options for k, v in base.items()):
        return None
    options = options or ([base] if base else [])
    if not searched and not options:
        return None
    return {"zips": searched, "property_types": types, "options": options}


def _map_value(value):
    if isinstance(value, bool) or value is None:
        return value
    number = datasets.number(value)
    if number is not None:
        return number
    return sorted(_items(value)) if isinstance(value, (list, tuple)) or "," in str(value) else str(value).strip()


_MAP_FRAME = {"zip_codes", "zip_codes_mode", "value_type", "distressors_method"}


def map_filter(data):
    """A saved SiftMap filter's place, ZIPs, property types and remaining criteria."""
    if isinstance(data, str):
        try:
            data = json.loads(data)
        except ValueError:
            data = {}
    data = data if isinstance(data, dict) else {}
    if data and not {"filters", "addresses"} & set(data):
        data = {"filters": data}
    filters = data.get("filters") if isinstance(data.get("filters"), dict) else {}
    counties, states, zips, other = set(), set(), set(), []
    for a in data.get("addresses") if isinstance(data.get("addresses"), list) else []:
        a = a if isinstance(a, dict) else {}
        kind, name = str(a.get("type") or "").casefold(), str(a.get("search") or a.get("name") or "")
        if a.get("state"):
            states.add(state_key(a["state"]) or str(a["state"]))
        if kind == "county":
            counties.add(county_key(name.split(",")[0]))
        elif kind in ("zip", "zipcode", "zip_code") and (code := re.match(r"\d{5}", name)):
            zips.add(code[0])
        else:
            other.append(name or kind)
    if data.get("polygon"):
        other.append("a drawn area")
    if filters.get("zip_codes"):
        listed = set(re.findall(r"(?<!\d)\d{5}(?!\d)", str(filters["zip_codes"])))
        if str(filters.get("zip_codes_mode") or "include") != "include" or zips:
            other.append("zip_codes")
        zips |= listed
    types = sorted({property_type(k.removeprefix("type_")) for k, v in filters.items()
                    if k.startswith("type_") and _flag(v)})
    rest = {k: _map_value(v) for k, v in filters.items()
            if k not in _MAP_FRAME and not k.startswith("type_") and v not in (None, "", [])}
    return {"counties": sorted(counties), "states": sorted(states), "zips": sorted(zips), "property_types": types,
            "other": other, "filters": rest}


def map_filter_mismatch(saved, *, county="", state="", criteria=None, exact=None):
    """Why a saved SiftMap filter isn't the one a verified result describes, or ''."""
    if saved["other"]:
        return f"it covers {saved['other'][0]}, which the result doesn't"
    if state and set(saved["states"]) - {state_key(state)}:
        return "it is for another state"
    if saved["counties"] and saved["counties"] != [county_key(county)]:
        return "it is for another county"
    if not saved["counties"] and not saved["zips"]:
        return "it has no county or ZIP"
    if exact is not None:
        same = all(saved[k] == exact[k] for k in ("counties", "zips", "property_types", "filters"))
        return "" if same else "its filters differ from the search"
    if criteria is None:
        return ""
    if saved["zips"] != criteria["zips"]:
        return "its ZIPs differ from the buy box"
    if saved["property_types"] != criteria["property_types"]:
        return "its property type differs from the buy box"
    options = [{k: _map_value(v) for k, v in o.items() if k not in _MAP_FRAME} for o in criteria["options"]] or [{}]
    return "" if saved["filters"] in options else "its filters match none of the buy box's options"


def buy_box_result(facts, *, as_of="", tool=""):
    """The scope, date and headline of a buy box skill result, alone or inside a market analysis."""
    if not isinstance(facts, dict) or facts.get("ok") is False:
        return None
    box = facts.get("buy_box") if isinstance(facts.get("buy_box"), dict) else facts
    avatar = box.get("avatar")
    search = box.get("siftmap_search") if isinstance(box.get("siftmap_search"), dict) else {}
    if not isinstance(avatar, dict) or not avatar or not search:
        return None
    place = box.get("county") if isinstance(box.get("county"), dict) else facts.get("county")
    place = place if isinstance(place, dict) else {}
    county, state = search.get("county") or place.get("name"), search.get("state") or place.get("state")
    if place.get("name") and county_key(place["name"]) != county_key(county):
        return None
    window = str(box.get("window") or "")
    sales = box.get("investor_sales")
    types = property_types(box.get("property_types") or facts.get("property_types") or search.get("property_types"))
    if not (county_key(county) and state_key(state) and types and day(as_of)
            and re.search(r"\d{4}-\d{2}", window) and type(sales) is int and sales > 0):
        return None
    bits = [b for b in (
        f"built {_span(avatar.get('year_built'))}" if _span(avatar.get("year_built")) else "",
        f"value {_span(avatar.get('value_band'), True)}" if _span(avatar.get("value_band"), True) else "",
        "ZIPs " + ", ".join(map(str, avatar["zips"])) if avatar.get("zips") else "",
    ) if b]
    tiers = [" + ".join(map(str, r.get("layers") or [])) for r in box.get("buckets") or box.get("stack") or []
             if isinstance(r, dict) and r.get("layers")]
    criteria = _box_criteria(box, avatar, search, types)
    if criteria is None:
        return None
    return {
        "criteria": criteria,
        "source": tool or "buy_box", "county": county, "state": state_key(state), "property_types": types,
        "window": window, "as_of": str(as_of), "investor_sales": sales,
        "one_zip": str((avatar.get("zips") or [""])[0]) if avatar.get("zip_source") == "asked" else "",
        "summary": "; ".join(bits + (["tiers: " + ", ".join(tiers[:5])] if tiers else [])),
    }
