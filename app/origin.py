"""Where a read came from: the operator, the account, the connection and the record it really opened.

The runtime stamps this on a read when it runs. A model never writes it. The connection is named by
a one-way fingerprint of the configured credential, so a changed or removed key is noticed without
another request. One deployment has one connection today; see reference/evidence-scope.md.
"""
from __future__ import annotations

import json
import os
import re
import threading
from contextlib import contextmanager
from contextvars import ContextVar

from . import evidence, lesson_access, privacy

# Fields in which DataSift rows, or rows handed to this runtime, name their owner.
FIELDS = {"account": ("account_id", "account_uuid", "account"), "operator": ("operator_id",)}
# Nested objects that can name the owner of the row they sit in.
_NESTED = ("prop", "property", "record", "assigned_to_property", "owner", "payload", "meta", "scope")
_LISTS = ("results", "data", "items", "records", "candidates", "open_tasks", "messages", "recent_activity")
_WATCH = ContextVar("origin_watch", default=None)
_LOCK = threading.Lock()
_UUID = r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
_PATH = re.compile(rf"/property/({_UUID})/([a-z-]*)/?$", re.I)
# Endpoints whose rows belong to the connected account. Catalogs and market data are left out.
_OWNED = re.compile(r"/(?:property|task|owner|deal|card)/")
_PLACE = ("uuid", "address", "full_address", "street", "unit", "city", "state", "zip", "zip5", "postal_code",
          "county", "status", "dataflik_id")
# What is kept of a row when the result shown to the model was clipped.
_KEEP = ("uuid", "id", "title", "name", "label", "filename", "file_name", "original_name", "completed",
         "completed_at", "is_completed", "due_date", "message", "text", "note", "body", "content", "event_type",
         "event", "action", "timestamp", "created", "resource", "value", "custom_field", "board", "column",
         "prop", "property", "record", "prop_uuid", "property_uuid", "record_uuid", "record_id",
         "assigned_to_property")
_KEEP_PAYLOAD = {"call": ("direction",), "task": ("title", "assigned_to_property"), "card": ("prop",),
                 "property": ("status", "offer_amount", "predictivecall_attempts", "sms_attempts",
                              "rvm_attempts", "directmail_attempts")}
_MAX_KEPT = 400_000
READERS = ("datasift_account", "datasift_record_lookup")


def connection():
    return evidence.fingerprint(os.environ.get("DATASIFT_API_KEY"))


def account(payload):
    return evidence._owner_id((payload or {}).get("account_id"))


def scope(payload, via=None):
    """Whose evidence this is."""
    payload = payload or {}
    return evidence.scope_of(payload.get("operator_id"), account(payload), connection() if via is None else via)


def owners(payload):
    return evidence.Owners(FIELDS, account=account(payload), operator=(payload or {}).get("operator_id"))


def carry(payload):
    """The ownership a child job inherits from its parent."""
    return {"account_id": account(payload)} if account(payload) else {}


def _bound(payload):
    bound = (payload or {}).get("bound")
    return bound if isinstance(bound, dict) else {}


def seal(payload):
    """What a child of tracked or bound work carries so its reads are stamped and checked."""
    return {"seal": _bound(payload).get("scope") or payload.get("seal") or scope(payload), **carry(payload)}


def foreign(held, payload):
    """True when something stamped for one owner is about to be used for another."""
    return bool(held) and held != scope(payload)


def held(payload):
    """The owner this work was sealed for, or ''."""
    return _bound(payload).get("scope") or (payload or {}).get("seal") or ""


def stale(payload):
    """True when this work was bound for an owner other than the one it would now run for."""
    payload = payload or {}
    return foreign(_bound(payload).get("scope"), payload) or foreign(payload.get("seal"), payload)


def held_by(result):
    """The owner a stored result was produced for, or ''."""
    proof = result.get("evidence") if isinstance(result, dict) else None
    came = proof.get("origin") if isinstance(proof, dict) else None
    return came.get("scope", "") if isinstance(came, dict) else ""


def inherited(rows):
    """The owner of earlier sealed work that a new answer draws on, or ''."""
    for row in rows:
        data = row.get("payload") or {}
        if owner := held_by(row.get("result")) or held(data) or data.get("drew_on"):
            return owner
    return ""


def drawn(row):
    """The owner an answer inherits when it is given this stored task. A withheld notice has none."""
    return "" if stopped(row) else inherited([row])


def stopped(row):
    """True when the stored result is only the notice that something was withheld."""
    result = row.get("result") or {}
    proof = result.get("evidence") if isinstance(result, dict) else None
    return isinstance(proof, dict) and bool(proof.get("withheld"))


def adrift(payload):
    """True when this work was given protected information whose owner it can no longer verify."""
    return foreign((payload or {}).get("drew_on"), payload) or lesson_access.lost(payload)


def derive(payload):
    """What work written from this turn carries, so it stays tied to the same owner."""
    return lesson_access.keep({"drew_on": payload["drew_on"]} if (payload or {}).get("drew_on") else {}, payload)


def elsewhere(row, payload):
    """True when a stored task, or its result, belongs to an owner other than `payload`'s."""
    data = row.get("payload") or {}
    return lesson_access.lost(data, payload or {}) or any(
        foreign(owner, payload) for owner in (held_by(row.get("result")), held(data), data.get("drew_on")))


def withheld():
    return {"ok": False, "withheld": True, "source": "account", "facts": {"withheld": True},
            "error": evidence.WITHHELD + "."}


def stop(payload):
    """The stored result that replaces one whose owner is in doubt."""
    return {**withheld(), "origin": {"scope": scope(payload)}}


def stopped_lesson(payload):
    return {**stop(payload), "error": lesson_access.WITHHELD}


def _named(row):
    if not isinstance(row, dict):
        return {}
    return {k: v for keys in FIELDS.values() for k in keys if (v := evidence._owner_id(row.get(k)))}


def _names(value, depth=0):
    """Every owner named in a result: on it, on its rows and on what those rows are nested with."""
    if depth > 4:
        return
    if isinstance(value, list):
        for row in value:
            yield from _names(row, depth + 1)
        return
    if not isinstance(value, dict):
        return
    if n := _named(value):
        yield n
    if isinstance(value.get("result"), (dict, list)):
        yield from _names(value["result"], depth + 1)
    for key in _LISTS:
        if isinstance(value.get(key), list):
            yield from _names(value[key], depth + 1)
    for key in _NESTED:
        inner = value.get(key)
        if isinstance(inner, dict):
            if n := _named(inner):
                yield n
            if key == "payload":
                yield from (n for n in map(_named, inner.values()) if n)


def check(who, value):
    for n in _names(value):
        who.check(n)
    return not who.conflict


def trusted(payload, *values):
    who = owners(payload)
    return all([check(who, v) for v in values])


def _rows(got):
    if isinstance(got, list):
        return got
    if isinstance(got, dict):
        lists = [got[k] for k in ("results", "data", "items") if isinstance(got.get(k), list)]
        return next((r for r in lists if r), lists[0] if lists else None)
    return None


def _place(row):
    out = {k: row[k] for k in _PLACE if row.get(k) not in (None, "")}
    if isinstance(out.get("address"), dict):
        out["address"] = {k: v for k, v in out["address"].items() if k in (*_PLACE, "address_2") and v}
    return out


def _slim(row):
    if not isinstance(row, dict):
        return row
    out = {k: row[k] for k in _KEEP if k in row}
    for k in ("prop", "property", "record", "assigned_to_property"):
        if isinstance(out.get(k), dict):
            out[k] = _place(out[k])
    for k in ("custom_field", "board", "column"):
        if isinstance(out.get(k), dict):
            out[k] = {f: out[k][f] for f in ("title", "label", "name") if out[k].get(f)}
    if isinstance(row.get("payload"), dict):
        out["payload"] = {part: {f: row["payload"][part][f] for f in fields if f in row["payload"][part]}
                          for part, fields in _KEEP_PAYLOAD.items() if isinstance(row["payload"].get(part), dict)}
    return out


def _observe(seen, path, params, got):
    path, params = str(path), params if isinstance(params, dict) else {}
    rows = _rows(got)
    if _OWNED.search(path):
        for n in _names(got):
            if n not in seen["owners"]:
                seen["owners"].append(n)
    if path.endswith("/property/autocomplete/"):
        seen["matches"] = [_place(r) for r in rows or [] if isinstance(r, dict) and r.get("uuid")]
        return
    m = _PATH.search(path)
    record = m[1] if m else str(params.get("property") or "") if path.endswith("/task/") else ""
    if not record:
        return
    page = {"record": record.lower(), "part": (m[2] if m else "task") or "record",
            "offset": int(params.get("offset") or 0)}
    if params.get("limit"):
        page["limit"] = int(params["limit"])
    if page["part"] == "record":
        page["body"] = got
    elif rows is None:
        page["unreadable"] = True
    else:
        page["rows"] = rows
        if isinstance(got, dict):
            total = got.get("count", got.get("total"))
            if type(total) is int:
                page["total"] = total
            if got.get("next") or got.get("next_cursor") or got.get("has_more"):
                page["more"] = True
    seen["pages"].append(page)


def _hook(cls):
    with _LOCK:
        inner = cls.request
        if getattr(inner, "_observed", False) is True:
            return

        def request(self, path, *args, **kwargs):
            got = inner(self, path, *args, **kwargs)
            seen = _WATCH.get()
            if seen is not None:
                try:
                    _observe(seen, path, kwargs.get("params"), got)
                except Exception:  # noqa: BLE001 — an unreadable page is recorded as such
                    seen["pages"].append({"record": "", "part": "", "unreadable": True})
            return got
        request._observed = True
        cls.request = request


def client():
    try:
        from datasift_account import Account
    except ImportError:
        return None
    return Account


@contextmanager
def watch(cls=None):
    """Note which record and which pages the client really read inside this block. Sends nothing."""
    seen = {"pages": [], "owners": [], "matches": []}
    if cls is not None and callable(getattr(cls, "request", None)):
        _hook(cls)
    token = _WATCH.set(seen)
    try:
        yield seen
    finally:
        _WATCH.reset(token)


def _keep(out, key, value):
    value = privacy.mask_phones(value)
    if len(json.dumps(value, default=str)) <= _MAX_KEPT:
        out[key] = value


def stamp(payload, seen=None, *, rows=None, keep=False):
    """The origin of one finished read. `keep` retains the rows seen when the result itself was clipped."""
    out = {"scope": scope(payload)}
    seen = seen or {"pages": [], "owners": [], "matches": []}
    if seen["owners"]:
        out["owners"] = seen["owners"]
    pages = seen["pages"]
    records = {p["record"] for p in pages if p.get("record")}
    if len(records) == 1:
        out["record"] = next(iter(records))
        hit = next((m for m in seen["matches"] if str(m["uuid"]).lower() == out["record"]), None)
        if hit:
            out["place"] = privacy.mask_phones(hit)
    elif records:
        out["why"] = "the read touched more than one record"
        out["mixed"] = True
    elif len(seen["matches"]) > 1:
        out["matches"] = privacy.mask_phones(seen["matches"][:10])
    listed = [p for p in pages if p.get("part") != "record"]
    if any(p.get("unreadable") for p in listed):
        out["unreadable"] = True
    elif len(listed) > 1:
        got, cover = evidence.assemble(listed)
        out.update(offset=0, **({"total": cover["total"]} if "total" in cover else {}))
        if not cover["complete"]:
            out["why"] = cover["why"]
        elif rows is not None and rows != len(got):
            out["why"] = "rows were lost between the read and the result"
        if keep:
            _keep(out, "rows", [_slim(r) for r in got])
    elif listed:
        page = listed[0]
        out.update({k: page[k] for k in ("offset", "limit", "total", "more") if k in page})
        if rows is not None and rows != len(page["rows"]):
            out["why"] = "rows were lost between the read and the result"
        if keep:
            _keep(out, "rows", [_slim(r) for r in page["rows"]])
    elif keep and pages and isinstance(pages[0].get("body"), dict):
        _keep(out, "body", pages[0]["body"])
    return out


def kept(came):
    """The rows or record retained for a clipped result, or None."""
    came = came if isinstance(came, dict) else {}
    return came["rows"] if "rows" in came else came.get("body")


def shown(finding):
    """A finding as a model sees it. Retained rows stay with the runtime."""
    came = finding.get("origin") if isinstance(finding, dict) else None
    if not isinstance(came, dict):
        return finding
    return {**finding, "origin": {k: v for k, v in came.items() if k in ("record", "total", "more", "why",
                                                                          "matches")}}


def _stray(page):
    """Whether a row fetched for one record names another."""
    for row in page.get("rows") or []:
        if not isinstance(row, dict):
            continue
        refs = [row.get(k) for k in ("prop", "property", "prop_uuid", "property_uuid", "assigned_to_property")]
        if row.get("event_type") in ("property.status.updated", "property.updated"):
            refs.append(row.get("resource"))
        for ref in refs:
            ref = ref.get("uuid") if isinstance(ref, dict) else ref
            if isinstance(ref, str) and re.fullmatch(_UUID, ref, re.I) and ref.lower() != page["record"]:
                return True
    return False


def read(payload, run):
    """Run one sealed read and stamp its result. Content from another owner never leaves here."""
    if stale(payload):
        return stop(payload)
    before = scope(payload)
    tool = payload.get("tool")
    with watch(client() if tool in READERS else None) as seen:
        summary = run()
    if scope(payload) != before:
        return stop(payload)
    facts = summary.get("facts")
    body = facts.get("result", facts) if isinstance(facts, dict) else facts
    if tool in READERS and not trusted(payload, seen["owners"], facts):
        return stop(payload)
    if tool == "datasift_account":
        clipped = isinstance(facts, str) and summary.get("ok")
        came = stamp(payload, seen, rows=len(body) if isinstance(body, list) else None, keep=bool(clipped))
    elif tool == "datasift_record_lookup":
        came = stamp(payload, {**seen, "matches": []})
        came = {k: v for k, v in came.items() if k in ("scope", "owners", "record", "mixed")}
        came["parts"] = {p["part"]: {**{k: p[k] for k in ("total", "more", "unreadable") if k in p},
                                     **({"stray": True} if _stray(p) else {})}
                         for p in seen["pages"] if p.get("part") and p["part"] != "record"}
        for p in seen["pages"]:
            if p.get("part") == "logs" and "rows" in p:
                # The lookup drops each event's details, which can show outreach or direction.
                _keep(came["parts"]["logs"], "rows", [_slim(r) for r in p["rows"]])
    else:
        came = stamp(payload)
    return {**summary, "origin": came}


def table(payload, run, *, owned=True):
    """The same for one dataset read. `owned` says its rows are the account's own records."""
    if stale(payload):
        return stop(payload), None
    before = scope(payload)
    with watch(client() if owned else None) as seen:
        proof, got = run()
    came = stamp(payload, {"pages": [], "owners": seen["owners"], "matches": []})
    if scope(payload) != before or owned and not trusted(payload, seen["owners"], (got or {}).get("rows") or []):
        return stop(payload), None
    return {**proof, "origin": came}, ({**got, "origin": came} if got else got)


def release(row):
    """Replace a stored answer whose owner changed before it was delivered. True when it did."""
    result, data = row.get("result") or {}, row.get("payload") or {}
    nxt = (result.get("handoff") or {}).get("payload") or {}
    moved = (foreign(held_by(result), data) or stale(data) or foreign(data.get("drew_on"), data)
             or stale({**nxt, "operator_id": data.get("operator_id"), **carry(data)}))
    if not (moved or lesson_access.lost(data)):
        return False
    notice = stop(data) if moved else stopped_lesson(data)
    said = notice["error"]
    row["result"] = {**{k: v for k, v in result.items() if k in ("turns", "calls")},
                     "text": said, "reply": said, "evidence": notice, "text_only": True}
    if data.pop(lesson_access.FIELD, None):
        data.pop("brief", None)
    goal = data.get("objective")
    if isinstance(goal, dict):
        data["objective"] = {**{k: v for k, v in goal.items() if k not in ("awaiting", "offer", "errors")},
                             "status": "blocked", "gaps": ["a verified account connection"]}
        if goal.get("outcomes"):
            data["objective"]["outcomes"] = [{k: v for k, v in i.items() if k != "chosen"}
                                             for i in goal["outcomes"]]
    data.pop("checkpoint", None)
    data.pop("carried", None)
    data.pop("drew_on", None)
    return True
