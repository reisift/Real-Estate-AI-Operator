"""Private tagging for verified, retained numbers. Never expose to the model as a generic write."""
from __future__ import annotations

import csv
import re
from uuid import UUID

import datasift_account as ds
from throttle import account_id

# First label is the app's default. Other labels are accepted as equivalent on read.
PROPERTY_TAGS = {
    "DataSift": ("REISift Skipped", "DataSift Skipped"),
    "SmartSkip": ("SmartSkip Skipped",),
    "DirectSkip": ("DirectSkip Skipped",),
}


def _uuid(value):
    try:
        return str(UUID(str(value)))
    except ValueError:
        raise ds.CRMError("Missing or invalid Records ID. Nothing sent.") from None


def _tags(row):
    tags = row.get("tags")
    if not isinstance(tags, list):
        raise ds.CRMError("Tag history unavailable. Check the record before tracing.")
    names = set()
    for tag in tags:
        title = tag.get("title") if isinstance(tag, dict) else tag
        if not isinstance(title, str) or not title.strip() or ds.UUID.fullmatch(title):
            raise ds.CRMError("Unresolved tag. Verify prior work and suppression.")
        names.add(title.strip().casefold())
    return names


def _number(value):
    if not isinstance(value, str) or not re.fullmatch(r"\+?[0-9 ().-]+", value):
        raise ds.CRMError("Invalid result phone. Check the trace privately.")
    digits = re.sub(r"\D", "", value)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if not re.fullmatch("[2-9][0-9]{2}[2-9][0-9]{6}", digits):
        raise ds.CRMError("Invalid result phone. Check the trace privately.")
    return digits


class TraceAccount(ds.Account):
    """Keep the client's standard verification GET private and reuse it for both tag checks."""

    def _read_back(self, method, path, result, base):
        if method == "POST" and path.endswith(("/add-phone-tag/", "/add-tags/")):
            # The default condensed record omits owner. Never return this raw row to chat.
            return {"_private_row": self._get(path.rsplit("/", 2)[0] + "/")}
        return super()._read_back(method, path, result, base)


def _check_result(row, scope, numbers, source, *, allow_new=False):
    owner = row.get("owner") or {}
    tags = _tags(row)
    if (_uuid(row.get("uuid")) != scope["property"] or _uuid(owner.get("uuid")) != scope["owner"]
            or row.get("has_pending_owner_update")
            or row.get("status", "unknown") not in (None, "")
            or (source == "DataSift" and owner.get("skiptraced") is not True)
            or tags & {"do not market", "recently sold"} or owner.get("dnc") or owner.get("opt_out")):
        raise ds.CRMError("Trace, owner or eligibility changed. Reconcile the property.")
    phones = owner.get("phones")
    if not isinstance(phones, list):
        raise ds.CRMError("No verified phone list. Reconcile the property.")
    found = {}
    for phone in phones:
        if not isinstance(phone, dict):
            raise ds.CRMError("Missing phone metadata. Reconcile the property.")
        number = _number(phone.get("number"))
        if number not in numbers:
            continue
        if number in found:
            raise ds.CRMError("Ambiguous duplicate on the owner. Reconcile first.")
        found[number] = _tags(phone)
    new = sorted(numbers.difference(found))
    if new and not allow_new:
        raise ds.CRMError("A trace result is missing from this owner. Reconcile first.")
    missing = sorted(n for n, labels in found.items() if source.casefold() not in labels)
    if new and (source == "DataSift" or owner.get("total_phones") != len(phones)
                or len(phones) + len(new) > 30):
        raise ds.CRMError("Cannot safely add phones. Check owner, complete inventory and remaining capacity.")
    return missing, new, not tags.intersection(label.casefold() for label in PROPERTY_TAGS[source])


def apply_verified(source, scope, verified, *, commit=False, account=None, csv_stream=None):
    """Private worker only, after the provider-specific receipt check. Never infer results from the CRM."""
    if type(commit) is not bool or (commit and csv_stream is not None):
        raise ValueError("Use a private export or an approved API write, never both.")
    if (source not in PROPERTY_TAGS or not scope or not account_id() or scope.get("account") != account_id()
            or scope.get("provider") != source or not scope.get("activity")):
        return {"state": "reconcile", "complete": False}
    _uuid(scope.get("property"))
    _uuid(scope.get("owner"))
    property_tag = PROPERTY_TAGS[source][0]
    api = account or TraceAccount()
    if not isinstance(verified, dict) or verified.get("trace_scope") != scope:
        return {"state": "needs_matched_results", "complete": False}
    returned = verified.get("numbers")
    if not isinstance(returned, list) or verified.get("outcome") != ("hit" if returned else "no_hit"):
        return {"state": "needs_matched_results", "complete": False}
    numbers = {_number(n) for n in returned}
    path = f"{ds.API}/property/{scope['property']}/"
    row = api._get(path)
    allow_new = verified.get("allow_new") is True and source != "DataSift" and csv_stream is None
    missing, new, mark_record = _check_result(row, scope, numbers, source, allow_new=allow_new)
    held = set(verified.get("existing_source_only", []))
    if not held <= numbers or held.intersection(new):
        return {"state": "needs_matched_results", "complete": False}
    summary = {"returned": len(numbers), "missing_phone_tags": len(missing), "new_phones": len(new),
               "missing_property_tag": mark_record}
    if csv_stream is not None:
        writer = csv.writer(csv_stream)
        writer.writerow(["Phone Number", "Phone Tag"])
        writer.writerows((number, source) for number in missing)
        return {**summary, "state": "exported", "complete": False}

    # Approve the exact diff as one set before the first write. No numbers in the public summary.
    context = {"acts_on": {**scope, "outcome": verified["outcome"], "returned": sorted(numbers)}}
    changes = []
    if new:
        # Only approved new numbers. Never send existing phones through an upsert.
        kinds = verified.get("phone_types", {})
        if not isinstance(kinds, dict) or any(k not in numbers or v not in ("MOBILE", "LANDLINE")
                                              for k, v in kinds.items()):
            raise ds.CRMError("Invalid line type or unmatched number.")
        changes.append((f"{ds.API}/owner/{scope['owner']}/upsert-phones/",
                        {"phones": [{"number": n, "tags": [source], **({"type": kinds[n]} if n in kinds else {})}
                                    for n in new]}))
    if missing:
        changes.append((path + "add-phone-tag/", [{"number": n, "tags": [source]} for n in missing]))
    if mark_record:
        changes.append((path + "add-tags/", {"tags": property_tag}))
    if not changes:
        return {**summary, "state": "verified", "complete": True}
    digests = [ds.plan_digest(api._write("POST", action, body, commit=False, **context))
               for action, body in changes]
    if not commit:
        return {**summary, "state": "preview", "complete": False, "plan_ids": digests,
                "phone_tag": source, "property_tag": property_tag}
    if not set(digests).issubset(ds._APPROVED_PLANS.get() or ()):
        raise ds.CRMError("Preview and approve the exact phone and property changes first.")
    for action, body in changes:
        if account_id() != scope["account"]:
            raise ds.CRMError("Connection changed. Reconcile the prior activity.")
        if action.endswith("/add-tags/") and not mark_record:
            continue
        try:
            write = api._write("POST", action, body, commit=True, **context)
            result = write.get("result") or {}
            if result.get("error") or result.get("success") is False:
                return {"state": "reconcile", "complete": False}
            row = write.get("_private_row") or api._get(path)
            remaining, _, mark_record = _check_result(row, scope, numbers, source)
            if remaining != (missing if action.endswith("/upsert-phones/") else []):
                return {"state": "reconcile", "complete": False}
        except (ds.CRMError, ds.DataSiftAuthError, OSError, ValueError, AttributeError):
            return {"state": "reconcile", "complete": False}
        if action.endswith("/add-tags/") and mark_record:
            return {"state": "reconcile", "complete": False}
    return {"state": "verified", "complete": True, "returned": len(numbers), "added": len(new),
            "missing_phone_tags": 0, "missing_property_tag": False}


def external(source, scope, result, verified, **options):
    """Use one matched provider search per property in this pilot. Scope comes from the private job."""
    if (source not in {"SmartSkip", "DirectSkip"} or not isinstance(scope, dict)
            or not isinstance(result, dict) or not isinstance(verified, dict)
            or result.get("complete") is not True or result.get("provider") != source
            or result.get("reference") != scope.get("activity") or scope.get("subjects") != 1):
        return {"state": "reconcile", "complete": False}
    outcome = {"no_match": "no_hit", "match": "hit"}.get(result.get("state"))
    if not outcome or verified.get("outcome") != outcome:
        return {"state": "reconcile", "complete": False}
    if outcome == "hit":
        # Restrict the reviewed subset to numbers in this provider's original result.
        people = result["people"] if source == "SmartSkip" else [result, *result["relatives"]]
        field = "number" if source == "SmartSkip" else "phonenumber"
        returned = {_number(p[field]) for person in people for p in person.get("phones") or []
                    if isinstance(p, dict) and p.get(field) and p.get("disconnected") is not True}
        # A disconnected result cannot create a new phone. Retain its provenance only
        # on an existing, independently verified number, with no dial recommendation.
        history = verified.get("existing_source_only", [])
        if history:
            if not isinstance(history, list) or source != "SmartSkip":
                return {"state": "needs_matched_results", "complete": False}
            flagged = {_number(p[field]) for person in people for p in person.get("phones") or []
                       if isinstance(p, dict) and p.get(field) and p.get("disconnected") is True}
            if not set(history) <= flagged:
                return {"state": "needs_matched_results", "complete": False}
            returned.update(history)
        selected = verified.get("numbers")
        if source == "SmartSkip":
            conflicts = {_number(p[field]) for person in people for p in person.get("phones") or []
                         if isinstance(p, dict) and p.get(field) and p.get("disconnected") is True}
            returned -= conflicts.difference(history)
        if not isinstance(selected, list) or not selected or not {_number(n) for n in selected} <= returned:
            return {"state": "needs_matched_results", "complete": False}
    return apply_verified(source, scope, verified, **options)
