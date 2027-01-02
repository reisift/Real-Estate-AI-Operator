"""Private, per-record trace review. Nothing in a provider payload grants a write."""
from collections import defaultdict
from datetime import date
from functools import lru_cache
import re

import datasift_account as ds
import trestle_iq
from throttle import account_id
from trace_tags import TraceAccount, _number, _tags, _uuid

GROUPS = {
    "Sons": ("Son",), "Daughters": ("Daughter",), "Children": ("Child",),
    "Parents": ("Mother", "Father", "Parent"), "Siblings": ("Brother", "Sister", "Sibling"),
    "Spouse": ("Husband", "Wife", "Spouse"), "In-Laws": ("In-Law",),
    "Other Relatives": ("Relative", "Cousin", "Grandchild", "Grandson", "Granddaughter",
                        "Aunt", "Uncle", "Niece", "Nephew"),
}
PAIRS = {"Child": ("Son", "Daughter"), "Parent": ("Father", "Mother"),
         "Sibling": ("Brother", "Sister"), "Spouse": ("Husband", "Wife")}
ROLES = {label.lower(): label for group in GROUPS.values() for label in group}
TIERS = ("Dial First", "Dial Second", "Dial Third", "Dial Fourth", "Drop")
SOURCES = ("SmartSkip", "DirectSkip")


@lru_cache(maxsize=1)
def _lookup():
    try:
        from gender_guesser.detector import Detector
        return Detector(case_sensitive=False)
    except (ImportError, OSError):
        return None


def relationship(raw, first):
    key = re.sub(r"[_ -]+", "-", (raw or "").strip().lower())
    role = ROLES.get("in-law" if key == "inlaw" else key, "Relative")
    if role not in PAIRS or not first or len(first) < 2:
        return role
    detector = _lookup()
    guess = detector.get_gender(first) if detector else "unknown"
    if guess in ("male", "mostly_male"):
        return PAIRS[role][0]
    if guess in ("female", "mostly_female"):
        return PAIRS[role][1]
    return role


def _text(value):
    text = " ".join(str(value or "").split()).upper()
    if re.search(r"(?:\d[\s().+-]*){10}|[<>@]", text):
        raise ds.CRMError("Review unexpected contact text privately.")
    return text


def _name(value):
    if isinstance(value, dict):
        return " ".join(filter(None, (_text(value.get(k) or value.get(k+"name") or value.get(k+"_name")) for k in ("first", "last"))))
    return _text(value)


def _key(name):
    parts = name.split()
    return (parts[0], parts[-1]) if len(parts) > 1 else None


def _phones(person):
    return {_number(p.get("number") or p.get("phonenumber")) for p in person.get("phones") or []}


def _suffixes(numbers):
    for length in (4, 5):
        values = [n[-length:] for n in sorted(numbers)]
        if len(set(values)) == len(values):
            return ", ".join(values)
    return ", ".join(n[-4:] for n in sorted(numbers))


def rank(numbers, existing, tiers, own, sources):
    """Protect saved records. Report substitutions separately. Never evict through an upsert."""
    if len(existing) > 30:
        raise ds.CRMError("Review inventory above the owner cap.")

    def order(n):
        tier = tiers.get(n)
        return (TIERS.index(tier) if tier in TIERS else len(TIERS), n not in own,
                not set(SOURCES).issubset(sources.get(n, ())), n not in existing, n)

    ranked = sorted(numbers | existing, key=order)
    if len(ranked) > 30 and any(tiers.get(n) not in TIERS for n in numbers - existing):
        raise ds.CRMError("Score the complete candidate set before ranking an over-cap owner.")
    additions = [n for n in ranked if n not in existing][:30-len(existing)]
    keep = existing | set(additions)
    return keep, sorted(numbers - keep, key=order), sorted(set(ranked[:30]) - keep, key=order)


def _render(title, day, subject, own, relatives, keep, has_results):
    if not has_results:
        return f"{title} attempted {day} — no numbers returned."
    lines = [f"{title} — {day}"]
    if own & keep:
        lines.extend(["", f"{subject}: {_suffixes(own & keep)}"])
    for group, labels in GROUPS.items():
        members = [r for r in relatives if r["role"] in labels]
        if not members:
            continue
        lines.extend(["", group + ("" if group == "Other Relatives" else " of " + subject) + ":"])
        for person in members:
            suffix = _suffixes(person["phones"] & keep)
            missing = "no retained phones" if person["phones"] else "no phones"
            lines.append(f"  {person['name'] or 'UNNAMED RELATIVE'} — {suffix or missing}")
            if person["address"]:
                lines.append("  " + person["address"])
    return "\n".join(lines)


def assemble(items, row, day, scores=None, held=(), *, candidates_only=False):
    """Build a private, non-executable preview from reconciled search items and a fresh Records row."""
    stamp = date.fromisoformat(day).strftime("%m/%d/%Y")
    owner = row["owner"]
    subject = _name(owner)
    if (not _key(subject) or row.get("secondary_owners") or row.get("has_pending_owner_update")
            or owner.get("dnc") or owner.get("opt_out") or row.get("status", "?") not in ("", None)
            or _tags(row) & {"recently sold", "do not market", "deep dived"}):
        raise ds.CRMError("Hold for an eligible, unambiguous owner.")
    inventory = {_number(p["number"]): p for p in owner["phones"]}
    if len(inventory) != len(owner["phones"]) or len(inventory) != owner.get("total_phones"):
        raise ds.CRMError("Verify complete phone inventory.")
    by_source = {}
    for item in items:
        scope, result = item["scope"], item["result"]
        source = scope["provider"]
        if (not account_id() or scope["account"] != account_id() or scope["subjects"] != 1
                or _uuid(scope["property"]) != _uuid(row["uuid"]) or _uuid(scope["owner"]) != _uuid(owner["uuid"])
                or source not in SOURCES or source in by_source or not scope.get("activity")
                or result.get("reference") != scope["activity"] or result.get("provider") != source
                or result.get("complete") is not True or result.get("state") not in ("match", "no_match")):
            raise ds.CRMError("Unverified result or wrong owner, property or account.")
        by_source[source] = result
    if not by_source:
        raise ds.CRMError("No matched provider receipts.")
    smart = by_source.get("SmartSkip", {})
    excluded = {_key(_name(v)) for v in smart.get("excluded", [])} - {None}
    own, relatives = set(), []
    sources, roles = defaultdict(set), defaultdict(set)
    blocked = {_number(n) for n in held}
    for source in SOURCES:
        res = by_source.get(source)
        if not res or res["state"] == "no_match":
            continue
        if source == "SmartSkip":
            primary, *others = res["people"]
            names = [primary["name"]]
        else:
            primary, others, names = res, res["relatives"], res["names"]
        if _key(subject) not in {_key(_name(v)) for v in names}:
            raise ds.CRMError("Provider subject differs from the traced owner.")
        own.update(_phones(primary))
        for person in [primary, *others]:
            name = _name(person.get("name"))
            key = _key(name)
            if person is not primary and key in excluded:
                continue
            numbers = _phones(person)
            blocked.update(_number(p["number"]) for p in person.get("phones") or [] if p.get("disconnected") is True)
            for num in numbers:
                sources[num].add(source)
            if person is primary:
                continue
            if source == "DirectSkip" and key:
                matches = [r for r in relatives if _key(r["name"]) == key and r["phones"] & numbers]
                if len(matches) > 1:
                    raise ds.CRMError("Several same-name relatives share this number. Review before merging.")
                if matches:
                    matches[0]["phones"].update(numbers)
                    continue
            address = (person.get("address") or {}) if source == "SmartSkip" else {}
            mailing = ", ".join(_text(address[k]) for k in ("street", "city", "state") if address.get(k))
            role = relationship(person.get("relationship"), name.split()[0] if name else "")
            relatives.append(dict(name=name, role=role, address=mailing, phones=numbers))
    for person in relatives:
        for num in person["phones"]:
            roles[num].add(person["role"])
    tiers, kinds = {}, {}
    for num, phone in inventory.items():
        prior = [t for t in TIERS if t.lower() in _tags(phone)]
        if prior:
            tiers[num] = prior[0]
        if phone.get("dnc") or phone.get("opt_out") or phone.get("status") not in ("UNKNOWN", "", None):
            blocked.add(num)
    for n, result in (scores or {}).items():
        num = _number(n)
        tier = trestle_iq.tier(result.get("score"))
        kind = trestle_iq.record_type(result.get("line_type"))
        if (num not in blocked and result.get("complete") is True and kind and tier in TIERS
                and tier == result.get("tier")):
            tiers.setdefault(num, tier)
            kinds[num] = kind
    if candidates_only:
        return {"phone_tags": sorted(sources), "held": sorted(blocked)}
    keep, overflow, replacements = rank(set(sources) - blocked, set(inventory), tiers, own, sources)
    tags = {}
    for n in sorted(keep.intersection(sources)):
        labels = sources[n] | roles[n]
        if n not in blocked and n in kinds:
            labels.add(tiers[n])
        tags[n] = sorted(labels)
    title = " + ".join(src for src in SOURCES if src in by_source)
    note = _render(title, stamp, subject, own, relatives, keep, bool(sources or relatives))
    return dict(message=note, phone_tags=tags, phone_types=kinds, held=sorted(blocked & set(sources)),
                omitted=overflow, replacement_candidates=replacements, people=len(relatives),
                sources=list(by_source), stamp=stamp)

def _prior(api, path, plan):
    for offset in range(0, 1000, 100):
        page = api._get(path, {"limit": 100, "offset": offset, "ordering": "-created"})
        messages = page.get("results")
        if not isinstance(messages, list):
            raise ds.CRMError("Message history unavailable.")
        for entry in messages:
            text = entry["message"].strip()
            if text == plan["message"]:
                return True
            if (plan["stamp"] in text.split("\n", 1)[0]
                    and any(text.startswith(src) for src in SOURCES)):
                raise ds.CRMError("A different trace note already exists for this day. Review first.")
        if not page.get("next") and len(messages) < 100:
            return False
    raise ds.CRMError("Verify message history before appending.")


def finish(items, day, *, scores=None, held=(), account=None, commit=False, claim_once=None):
    """Private worker. One provider or one combined call. Reserve the exact preview before committing."""
    if not items or type(commit) is not bool:
        raise ValueError("Supply reconciled results and a boolean commit flag.")
    api = account or TraceAccount()
    scope = items[0]["scope"]
    if not account_id() or any(item["scope"]["account"] != account_id() for item in items):
        raise ds.CRMError("Account changed.")
    path = ds.API + "/property/" + _uuid(scope["property"]) + "/"
    row = api._get(path)
    plan = assemble(items, row, day, scores, held)
    prior = _prior(api, path+"message/", plan)
    saved = {_number(p["number"]): p for p in row["owner"]["phones"]}
    new, tag = [], []
    for number, labels in plan["phone_tags"].items():
        if number in saved:
            absent = [v for v in labels if v.lower() not in _tags(saved[number])]
            if absent:
                tag.append({"number": number, "tags": absent})
        else:
            phone = {"number": number, "tags": labels}
            if number in plan["phone_types"]:
                phone["type"] = plan["phone_types"][number]
            new.append(phone)
    changes = []
    if new:
        changes.append((ds.API + "/owner/" + scope["owner"] + "/upsert-phones/", {"phones": new}))
    if tag:
        changes.append((path+"add-phone-tag/", tag))
    if not prior:
        changes.append((path+"message/", {"message": plan["message"]}))
    marks = [src+" Skipped" for src in plan["sources"] if src.lower()+" skipped" not in _tags(row)]
    for label in marks:
        changes.append((path+"add-tags/", {"tags": label}))
    context = {"acts_on": {"jobs": [i["scope"] for i in items], "day": day, "message": plan["message"],
                           "labels": plan["phone_tags"], "held": plan["held"], "omitted": plan["omitted"]}}
    digests = [ds.plan_digest(api._write("POST", url, body, commit=False, **context)) for url, body in changes]
    if not commit or not changes:
        return {**plan, "plan_ids": digests, "state": "preview" if changes else "verified"}
    if ds._READ_ONLY.get() or not set(digests).issubset(ds._APPROVED_PLANS.get() or ()):
        raise ds.CRMError("Approve the exact note and phone diff first.")
    key = f"trace-note:{account_id()}:{scope['property']}:{day}"
    if not callable(claim_once) or claim_once(key, digests) is not True:
        raise ds.CRMError("Review the previous attempt. Do not replay the trace.")
    for url, body in changes:
        if scope["account"] != account_id():
            raise ds.CRMError("Account changed.")
        fresh = api._get(path)
        if (fresh["uuid"] != row["uuid"] or fresh["owner"]["uuid"] != row["owner"]["uuid"]
                or fresh["owner"]["phones"] != row["owner"]["phones"] or fresh["status"] != row["status"]
                or fresh.get("has_pending_owner_update") or fresh["owner"].get("dnc")
                or fresh["owner"].get("opt_out") or _tags(fresh) != _tags(row)):
            raise ds.CRMError("Record changed. Reconcile before proceeding.")
        if url.endswith("/message/") and _prior(api, url, plan):
            continue
        out = api._write("POST", url, body, commit=True, **context)
        result = out.get("result")
        if isinstance(result, dict) and (result.get("error") or result.get("success") is False):
            raise ds.CRMError("Uncertain write. Reconcile the record.")
        if url.endswith("/message/"):
            if not _prior(api, url, plan):
                raise ds.CRMError("Note not verified. Check history before retrying.")
            continue
        updated = out.get("_private_row") or api._get(path)
        if updated["uuid"] != row["uuid"] or updated["owner"]["uuid"] != scope["owner"]:
            raise ds.CRMError("Record changed during write.")
        found = {_number(p["number"]): p for p in updated["owner"]["phones"]}
        for p in row["owner"]["phones"]:
            after = found.get(_number(p["number"]))
            if (not after or not _tags(p) <= _tags(after)
                    or any(p.get(k) != after.get(k) for k in ("status", "type", "is_connected", "dnc"))):
                raise ds.CRMError("Phone history changed. Reconcile.")
        if url.endswith("/add-tags/"):
            if body["tags"].lower() not in _tags(updated):
                raise ds.CRMError("Property tag not verified.")
        else:
            for p in body if isinstance(body, list) else body["phones"]:
                if p["number"] not in found or not {v.lower() for v in p["tags"]} <= _tags(found[p["number"]]):
                    raise ds.CRMError("Phone tags not verified.")
        row = updated
    return {"state": "verified", "omitted_count": len(plan["omitted"]), "held_count": len(plan["held"])}
