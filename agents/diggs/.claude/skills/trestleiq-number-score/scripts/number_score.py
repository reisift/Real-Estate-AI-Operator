"""Score private, deduplicated candidates. Only aggregate counts belong in chat."""
from decimal import Decimal, InvalidOperation

import trestle_iq


tier = trestle_iq.tier


def unique(phones):
    return sorted({trestle_iq.normalize(p) for p in phones})


def preview(phones, *, unit_usd=None):
    """Supply the current account rate as a decimal string. Never round each call up to cents."""
    count = len(unique(phones))
    plan = {"state": "preview", "unique_numbers": count, "estimated_usd": None}
    if unit_usd is not None:
        try:
            rate = Decimal(str(unit_usd))
        except InvalidOperation:
            raise ValueError("Invalid phone score rate.") from None
        if not rate.is_finite() or rate <= 0:
            raise ValueError("Provide a positive verified phone score rate.")
        plan.update(unit_usd=str(rate), estimated_usd=str(rate * count))
    return plan


record_type = trestle_iq.record_type


def tag_preview(phones, results, *, held=()):
    """Private per-property plan. Results are keyed by normalized number. Never send the mapping to chat."""
    required = unique(phones)
    tags = {}
    excluded = set(unique(held))
    for number in required:
        if number in excluded:
            continue
        result = results.get(number)
        if not isinstance(result, dict) or result.get("complete") is not True:
            continue
        label = tier(result.get("score"))
        if label != "Unscored" and label == result.get("tier") and record_type(result.get("line_type")):
            tags[number] = label
    ready = bool(required) and len(tags) == len(required)
    return {"property_tag": "TrestleIQ Scored" if ready else None, "phone_tags": tags,
            "pending": len(required) - len(tags)}


def score_one(phone, *, approved_number, transport=None):
    number = trestle_iq.normalize(phone)
    if number != approved_number:
        raise ValueError("Number differs from the approved work item.")
    data = trestle_iq.score(number, transport=transport)
    score = data.get("activity_score")
    label = tier(score)
    line = str(data.get("line_type") or "").upper()
    return {"tier": label, "score": score if label != "Unscored" else None,
            "line_type": line, "complete": label != "Unscored" and record_type(line) is not None}
