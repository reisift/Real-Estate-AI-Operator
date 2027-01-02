"""Private worker helpers. Read one exact list-scoped Records preset. Never send a CRM row wholesale."""
from __future__ import annotations

import hashlib
import json
import os
from uuid import UUID

import datasift_account as ds
from throttle import account_id
from trace_tags import PROPERTY_TAGS, _tags, _uuid


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def connection(source):
    key = {"SmartSkip": "SMARTSKIP_KEY", "DirectSkip": "DIRECTSKIP_API_KEY"}[source]
    secret = os.environ.get(key, "").strip()
    return _digest([source, secret]) if secret else None


def _address(address):
    if not isinstance(address, dict):
        raise ValueError("Missing structured address. Review the preset.")
    fields = (address.get("street"), address.get("city"), address.get("state"),
              address.get("zip5") or address.get("postal_code"))
    if any(not isinstance(s, str) or not s.strip() for s in fields):
        raise ValueError("Incomplete structured address. Review the preset.")
    street, city, state, postal = (v.strip() for v in fields)
    if address.get("unit"):
        street += " " + str(address["unit"]).strip()
    return street, city, state.upper(), postal


def _request(source, row, owner, reference):
    prop = _address(row.get("address"))
    common = {"first_name": owner.get("first_name"), "last_name": owner.get("last_name"),
              "client_reference": reference}
    if any(not isinstance(s, str) or not s.strip() for s in common.values()) or owner.get("company"):
        raise ValueError("One named individual required. Review entities or missing names separately.")
    if source == "SmartSkip":
        return {**common, **dict(zip(("address", "city", "state", "zip"), prop, strict=True))}
    if source != "DirectSkip":
        raise ValueError("Unrecognized provider.")
    for prefix, address in (("mailing", _address(owner.get("address"))), ("property", prop)):
        common.update({prefix + "_" + k: v for k, v in zip(("address", "city", "state", "zip"), address, strict=True)})
    return common


def _subject(api, source, uid):
    row = api._get(f"{ds.API}/property/{uid}/")
    owner = row.get("owner")
    if (_uuid(row.get("uuid")) != uid or not isinstance(owner, dict) or row.get("status", "missing") not in ("", None)
            or row.get("has_pending_owner_update") or row.get("secondary_owners")
            or owner.get("dnc") or owner.get("opt_out")
            or _tags(row) & {"do not market", "recently sold", "deep dived",
                             *(tag.casefold() for tag in PROPERTY_TAGS[source])}):
        raise ds.CRMError("Prior work, suppression or ambiguous owner. Review the selected records.")
    return row, owner, _uuid(owner.get("uuid"))


def external_plan(api, source, prepare, preset, limit, unit_cents, run_id, pilot_property=None):
    """Rebuild on every approval. Only the summary may be shown to chat."""
    if unit_cents is not None and (type(unit_cents) is not int or unit_cents <= 0):
        raise ValueError("Provide the verified upper rate in positive cents per search or leave it unknown.")
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError("Choose a preset of at most 100 records. Never slice a larger selection.")
    account = account_id()
    if not account:
        raise ds.CRMError("Missing DataSift connection.")
    provider_account = connection(source)
    job = str(UUID(str(run_id)))
    saved, must, ids = selection(api, preset, limit, pilot_property)
    items = []
    for uid in ids:
        row, owner, oid = _subject(api, source, uid)
        ref = _digest([account, job, source, uid, oid])[:32]
        scope = {"account": account, "provider": source, "property": uid, "owner": oid,
                 "subjects": 1, "activity": ref}
        request = _request(source, row, owner, ref)
        items.append((scope, request, prepare(request)))
    if account != account_id() or members(api, must, limit) != ids:
        raise ds.CRMError("The account or preset changed. Preview again.")
    ceiling = None if unit_cents is None else unit_cents * len(items)
    if provider_account != connection(source):
        raise ds.CRMError("Provider changed. Preview again.")
    digest = _digest([job, source, account, provider_account, saved["uuid"], must, items, ceiling])
    summary = {"state": "preview", "source": source, "preset": saved["title"], "run_id": job,
               "searches": len(items), "max_cents": ceiling, "plan_id": digest}
    return summary, items


def authorize(plan, approved_plan, claim_once):
    """The runtime passes a reserved plan_id, reviewed price and an atomic, persistent claim function."""
    if ds._READ_ONLY.get():
        raise ds.ReadOnly("External searches are disabled on a read-only turn.")
    if (not connection(plan["source"]) or plan["max_cents"] is None or approved_plan != plan["plan_id"]
            or approved_plan not in (ds._APPROVED_PLANS.get() or ())):
        raise ds.CRMError("Missing price or exact approval. Nothing submitted.")
    key = f"trace:{account_id()}:{plan['source']}:{plan['run_id']}"
    if not callable(claim_once) or claim_once(key, approved_plan) is not True:
        raise ds.CRMError("Missing reservation or run already claimed. Reconcile before resubmitting.")


def members(account, must, limit):
    """Never shrink a blocked batch locally and submit the wider query."""
    records = []
    total = None
    while total is None or len(records) < total:
        count, page = account._search(must, limit=min(100, limit - len(records)), offset=len(records))
        if type(count) is not int or not 0 < count <= limit or (total is not None and count != total):
            raise ds.CRMError("Empty, changing or oversized selection. Refine the preset.")
        total = count
        if not page or len(records) + len(page) > total:
            raise ds.CRMError("Incomplete Records selection.")
        for row in page:
            records.append(_uuid(row.get("uuid")))
    if len(set(records)) != total or total >= account.total_records():
        raise ds.CRMError("Duplicate rows or whole-account selection. Refine the preset.")
    return sorted(records)


def selection(api, preset, limit, pilot_property=None, *, exact_ids=None):
    if not isinstance(preset, str) or not preset.strip():
        raise ValueError("Provide the exact preset name or UUID.")
    uid = _uuid(api.resolve("filter preset", preset.strip(), exact=True))
    saved = api.filter_preset(uid)
    if _uuid(saved.get("uuid")) != uid or saved.get("type") != "properties":
        raise ds.CRMError("Expected a saved Records preset.")
    filters = saved.get("filters")
    if isinstance(filters, dict) and "must" in filters and any(
            filters[k] for k in filters.keys() - {"must", "account"}):
        raise ds.CRMError("Unsupported criteria outside must. Verify the exact preset.")
    raw = ds._must(filters)
    if not any(raw.get(k) for k in ("all_lists", "any_lists")):
        raise ds.CRMError("Use a Records preset restricted to a source list.")
    must, warning = api._filtered(raw)
    if warning or not must or must != raw:
        raise ds.CRMError("The compiled filter differs from the saved selection. Verify the preset.")
    if exact_ids is not None:
        if (pilot_property is not None or "properties" in must or not isinstance(exact_ids, list)
                or not 1 <= len(exact_ids) == limit <= 25):
            raise ds.CRMError("Specify one exact list of up to 25 IDs and the matching limit.")
        target_ids = sorted(_uuid(v) for v in exact_ids)
        narrowed = {**must, "properties": target_ids}
        if members(api, narrowed, limit) != target_ids:
            raise ds.CRMError("The exact selection no longer matches the preset.")
        return saved, narrowed, target_ids
    if pilot_property is None:
        return saved, must, members(api, must, limit)
    # Keep every condition. Never submit a top-level ID array or choose the first page as a sample.
    target = _uuid(pilot_property)
    if limit != 1 or "properties" in must:
        raise ds.CRMError("A pilot needs a limit of one and no conflicting property selector.")
    narrowed = {**must, "properties": [target]}
    ids = members(api, narrowed, 1)
    if ids != [target]:
        raise ds.CRMError("Records did not return the exact pilot property.")
    return saved, narrowed, ids
