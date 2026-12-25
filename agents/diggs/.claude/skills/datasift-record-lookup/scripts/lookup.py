"""
lookup.py — read-only DataSift CRM record lookup (Diggs).

Finds a property record in the operator's DataSift account by address (or CRM
UUID) and prints one JSON dossier: record, owner + phones, tags, lists,
pipeline cards, open tasks, message board, custom fields, and recent activity.

Never writes to DataSift. Diggs calls build_dossier() as a tool from Discord;
the CLI below is for local testing.

Usage:
  python3 lookup.py "123 Main St, Tampa, FL 33601"
  python3 lookup.py --uuid 8fdb0ed6-...
  python3 lookup.py "123 Main St" --messages 50 --activity 50 --raw

Exit codes:
  0 record found
  1 unexpected error
  2 auth problem (missing/invalid API key)
  3 no matching record in the CRM
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

PORTAL_URL = "https://developers.datasift.ai/"


def _find_repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "clients" / "datasift_account.py").is_file():
            return parent
    raise SystemExit("Could not find the repo's clients/ folder (datasift_account.py).")


def _load_env(repo_root: Path) -> None:
    """Pick up DATASIFT_API_KEY from the repo .env for local runs.

    Real env vars (Fly secrets) always win — override=False.
    """
    env_file = repo_root / ".env"
    if not env_file.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(env_file, override=False)


_REPO_ROOT = _find_repo_root()
_load_env(_REPO_ROOT)
if str(_REPO_ROOT / "clients") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "clients"))

import address_match  # noqa: E402
from datasift_account import Account, CRMError, DataSiftAuthError  # noqa: E402
from insights import extract_insights_from_messages  # noqa: E402


# ── small helpers ─────────────────────────────────────────────────────────────

def _label(item: Any) -> Any:
    """Tags/lists/users come back as strings or objects depending on endpoint."""
    if isinstance(item, dict):
        return item.get("title") or item.get("name") or item.get("label") or item.get("uuid")
    return item


def _person(user: Any) -> Any:
    if isinstance(user, dict):
        name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
        return name or user.get("email") or user.get("uuid")
    return user


def _format_address(addr: Any) -> str:
    if not isinstance(addr, dict):
        return str(addr or "")
    parts = [addr.get("street"), addr.get("city"), addr.get("state"), addr.get("postal_code")]
    return ", ".join(str(p) for p in parts if p)


def _safe(errors: dict, key: str, fn: Callable[[], Any], default: Any) -> Any:
    """Run a secondary pull; record the failure instead of killing the lookup."""
    try:
        return fn()
    except DataSiftAuthError:
        raise
    except CRMError as e:
        errors[key] = f"{e} — verify this endpoint at {PORTAL_URL}"
        return default


# ── search ────────────────────────────────────────────────────────────────────

# Autocomplete is a literal prefix match on the stored address ("110 Hawkins Rd Fort Walton Beach FL 32547"),
# so "Hawkins Road" or "Florida" won't match. Street words and state names get USPS abbreviations.
_STATES = {
    "alabama": "AL", "alaska": "AK", "arizona": "AZ", "arkansas": "AR", "california": "CA",
    "colorado": "CO", "connecticut": "CT", "delaware": "DE", "florida": "FL", "georgia": "GA",
    "hawaii": "HI", "idaho": "ID", "illinois": "IL", "indiana": "IN", "iowa": "IA", "kansas": "KS",
    "kentucky": "KY", "louisiana": "LA", "maine": "ME", "maryland": "MD", "massachusetts": "MA",
    "michigan": "MI", "minnesota": "MN", "mississippi": "MS", "missouri": "MO", "montana": "MT",
    "nebraska": "NE", "nevada": "NV", "new hampshire": "NH", "new jersey": "NJ", "new mexico": "NM",
    "new york": "NY", "north carolina": "NC", "north dakota": "ND", "ohio": "OH", "oklahoma": "OK",
    "oregon": "OR", "pennsylvania": "PA", "rhode island": "RI", "south carolina": "SC",
    "south dakota": "SD", "tennessee": "TN", "texas": "TX", "utah": "UT", "vermont": "VT",
    "virginia": "VA", "washington": "WA", "west virginia": "WV", "wisconsin": "WI", "wyoming": "WY",
    "district of columbia": "DC",
}
_ABBREVIATIONS = {
    "road": "rd", "street": "st", "avenue": "ave", "drive": "dr", "lane": "ln",
    "court": "ct", "circle": "cir", "boulevard": "blvd", "place": "pl", "terrace": "ter",
    "parkway": "pkwy", "highway": "hwy", "trail": "trl", "square": "sq", "loop": "loop",
    "way": "way", "cove": "cv", "point": "pt", "north": "n", "south": "s", "east": "e",
    "west": "w", "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw",
}
_SUFFIXES = {v for v in _ABBREVIATIONS.values() if len(v) > 1} | {
    k for k in _ABBREVIATIONS if k not in {"north", "south", "east", "west"}
}


def _abbreviate_street(street: str) -> str:
    return " ".join(_ABBREVIATIONS.get(w.lower().rstrip("."), w) for w in street.split())


def _normalize_rest(rest: list[str]) -> str:
    """City / state / zip parts → 'Fort Walton Beach FL 32547'."""
    out = []
    for part in rest:
        part = part.strip()
        state = _STATES.get(part.lower())
        if state:
            out.append(state)
            continue
        words = part.split()
        if len(words) >= 2 and " ".join(words[:-1]).lower() in _STATES and words[-1][:5].isdigit():
            out.extend([_STATES[" ".join(words[:-1]).lower()], words[-1]])
        else:
            out.append(part)
    return " ".join(p for p in out if p)


def _address_attempts(address: str) -> list[str]:
    """Most specific first: full address (as typed, then abbreviated) → street line → number + name."""
    parts = [p.strip() for p in address.split(",") if p.strip()]
    if not parts:
        return []
    street, rest = parts[0], _normalize_rest(parts[1:])
    abbreviated = _abbreviate_street(street)
    words = abbreviated.split()
    no_suffix = " ".join(words[:-1]) if len(words) > 2 and words[-1].lower() in _SUFFIXES else ""
    candidates = [
        f"{street} {rest}".strip(),
        f"{abbreviated} {rest}".strip(),
        street,
        abbreviated,
        no_suffix,
    ]
    attempts: list[str] = []
    for a in candidates:
        if a and a.lower() not in {x.lower() for x in attempts}:
            attempts.append(a)
    return attempts


def _search(account: Account, address: str) -> dict:
    """Resolve the address to one record already in the account.

    Tries the typed address, then shorter forms of it. A shorter form can return the same street
    in another city, so every hit is checked against the city, state, ZIP and unit that were typed.
    """
    seen: dict[str, dict] = {}
    resolution = {"status": "none", "candidates": [], "conflicts": []}
    for attempt in _address_attempts(address):
        for row in account.find_record(attempt) or []:
            seen.setdefault(str(row.get("uuid") or row.get("id") or len(seen)), row)
        if seen:
            resolution = address_match.resolve(address, list(seen.values()))
            if resolution["status"] == "match":
                return resolution
    return resolution


def _match_summary(row: dict) -> dict:
    """Enough to tell candidates apart. No owner, messages or tasks before the property is confirmed."""
    fields = address_match.record_fields(row)
    return {
        "uuid": row.get("uuid"),
        "address": _format_address(row.get("address")) if isinstance(row.get("address"), dict)
        else ", ".join(p for p in (fields.get("street"), fields.get("city"),
                                   f"{fields.get('state') or ''} {fields.get('zip') or ''}".strip()) if p)
        or str(row.get("address") or ""),
        "status": row.get("status"),
    }


# ── shaping ───────────────────────────────────────────────────────────────────

_PROPERTY_FIELDS = [
    "bedrooms", "bathrooms", "sqft", "building_sqft", "year", "lot_sqft",
    "structure_type", "units", "apn", "parcel_id",
    "estimate_value", "equity_percent", "last_sale_price", "last_sold",
    "owned_since", "open_mortgages", "loan_to_value", "mortgage_type",
]

_DISTRESS_FIELDS = [
    "tax_delinquent_value", "tax_delinquent_year", "year_behind_on_taxes",
    "tax_auction_date", "total_taxes", "foreclosure_date", "lien_type",
    "lien_recording_date", "probate_open_date", "personal_representative",
    "personal_representative_phone", "attorney_on_file",
    "bankruptcy_recording_date", "divorce_file_date",
]

_OUTREACH_FIELDS = [
    "predictivecall_attempts", "sms_attempts", "rvm_attempts",
    "directmail_attempts", "last_direct_mailed", "do_not_mail_ever",
]

_SCORE_FIELDS = ["investor_score", "on_market_score", "realtor_score", "hotness"]


def _pick(src: dict, keys: list[str]) -> dict:
    return {k: src.get(k) for k in keys if src.get(k) not in (None, "", [])}


def _owner(detail: dict) -> dict:
    owner = detail.get("owner") or {}
    phones = [
        {
            "number": p.get("number"),
            "type": p.get("type"),
            "status": p.get("status"),
            "is_connected": p.get("is_connected"),
            "tags": [_label(t) for t in (p.get("tags") or [])],
        }
        for p in (owner.get("phones") or [])
    ]
    return {
        "uuid": owner.get("uuid"),
        "type": owner.get("type"),
        "name": _person(owner) if owner.get("type") != "company" else owner.get("company"),
        "company": owner.get("company"),
        "age": owner.get("age"),
        "deceased": owner.get("deceased"),
        "mailing_address": _format_address(owner.get("address")),
        "primary_phone": owner.get("primary_phone"),
        "phones": phones,
        "emails": owner.get("emails") or [],
        "contact_made": owner.get("contact"),
        "skiptraced": owner.get("skiptraced"),
        "dnc": owner.get("dnc"),
        "opt_out": owner.get("opt_out"),
    }


def _messages(raw: list[dict], limit: int) -> list[dict]:
    return [
        {
            "created": m.get("created"),
            "author": _person(m.get("author")),
            "pinned": m.get("pinned"),
            "message": m.get("message"),
        }
        for m in raw[:limit]
    ]


def _custom_fields(account: Account, raw: list[dict], errors: dict) -> list[dict]:
    out = []
    for item in raw:
        field = item.get("custom_field") or {}
        value = _safe(
            errors, "custom_field_labels",
            lambda item=item: account.label_field(item),
            item.get("value"),
        )
        if value in (None, ""):
            continue
        out.append({"label": field.get("label"), "type": field.get("field_type"), "value": value})
    return out


def _cards(raw: list[dict]) -> list[dict]:
    return [
        {
            "board": _label(c.get("board")),
            "column": _label(c.get("column")),
            "card_uuid": c.get("uuid"),
        }
        for c in raw
    ]


def _tasks(raw: list[dict]) -> list[dict]:
    return [
        {
            "title": t.get("title"),
            "due_date": t.get("due_date"),
            "assigned_to": _person(t.get("assigned_to_user")),
            "event_type": t.get("event_type"),
        }
        for t in raw
    ]


def _activity(raw: list[dict], limit: int) -> list[dict]:
    return [
        {
            "timestamp": e.get("timestamp"),
            "event_type": e.get("event_type"),
            "author": _person(e.get("author_extra_info")) or e.get("author"),
            "source": e.get("source"),
        }
        for e in raw[:limit]
    ]


def _last_contact(activity: list[dict]) -> dict | None:
    contact_events = {"owner.call.answered", "owner.sms.received", "owner.call.received"}
    for e in activity:
        if e.get("event_type") in contact_events:
            return e
    return None


# ── main ──────────────────────────────────────────────────────────────────────

def build_dossier(
    address: str | None,
    uuid: str | None,
    *,
    message_limit: int,
    activity_limit: int,
    include_raw: bool,
) -> tuple[dict, int]:
    account = Account()
    errors: dict[str, str] = {}
    other_matches: list[dict] = []

    if uuid:
        chosen_uuid = uuid
    else:
        found = _search(account, address or "")
        if found["status"] == "ambiguous":
            return {
                "found": False,
                "ambiguous": True,
                "query": address,
                "candidates": [_match_summary(r) for r in found["candidates"][:5]],
                "note": f"{found['reason']} Nothing else was read. Ask the operator which one, "
                        "or for the full address with unit, city, state and ZIP.",
            }, 4
        if found["status"] != "match":
            return {
                "found": False,
                "query": address,
                "different_properties": [_match_summary(r) for r in found.get("conflicts", [])[:5]],
                "note": "No CRM record matched. Ask the operator for the exact street address "
                        "as it appears in DataSift, or the record UUID.",
            }, 3
        chosen_uuid = found["record"]["uuid"]

    detail = account.record(chosen_uuid)
    # The full record's own location is the proof; the address that was asked for is not.
    if address and address_match.compare_record(address, detail) == "conflict":
        return {
            "found": False,
            "query": address,
            "different_properties": [_match_summary(detail)],
            "note": "That record is a different property from the address asked for. Nothing else was read.",
        }, 3

    raw_messages = _safe(errors, "messages", lambda: account.record_notes(chosen_uuid, limit=999), [])
    raw_fields = _safe(errors, "custom_fields", lambda: account.record_fields(chosen_uuid), [])
    raw_cards = _safe(errors, "pipeline_cards", lambda: account.record_cards(chosen_uuid), [])
    raw_tasks = _safe(errors, "open_tasks", lambda: account.record_tasks(chosen_uuid, completed=False), [])
    raw_activity = _safe(
        errors, "activity",
        lambda: account.record_log(chosen_uuid, limit=max(activity_limit, 20)),
        [],
    )

    activity = _activity(raw_activity, activity_limit)

    dossier = {
        "found": True,
        "query": address or uuid,
        "retrieved_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "uuid": chosen_uuid,
        "dataflik_id": detail.get("dataflik_id"),
        "address": _format_address(detail.get("address")),
        "status": detail.get("status"),
        "assigned_to": _person(detail.get("assigned_to")),
        "tags": [_label(t) for t in (detail.get("tags") or [])],
        "lists": [_label(lst) for lst in (detail.get("lists") or [])],
        "owner": _owner(detail),
        "property": _pick(detail, _PROPERTY_FIELDS),
        "distress": _pick(detail, _DISTRESS_FIELDS),
        "outreach": _pick(detail, _OUTREACH_FIELDS),
        "scores": _pick(detail, _SCORE_FIELDS),
        "pipeline_cards": _cards(raw_cards),
        "open_tasks": _tasks(raw_tasks),
        "last_contact": _last_contact(activity),
        "insights": extract_insights_from_messages(raw_messages),
        "message_count": len(raw_messages),
        "messages": _messages(raw_messages, message_limit),
        "custom_fields": _custom_fields(account, raw_fields, errors),
        "recent_activity": activity,
        "other_matches": other_matches,
        "errors": errors,
    }
    if include_raw:
        dossier["raw_detail"] = detail
    return dossier, 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="Read-only DataSift CRM record lookup.")
    parser.add_argument("address", nargs="?", help="Property address (street line is enough)")
    parser.add_argument("--uuid", help="CRM property UUID — skips the address search")
    parser.add_argument("--messages", type=int, default=20, help="Max message-board entries (default 20)")
    parser.add_argument("--activity", type=int, default=25, help="Max activity events (default 25)")
    parser.add_argument("--raw", action="store_true", help="Include the full raw CRM record")
    args = parser.parse_args()

    if not args.address and not args.uuid:
        parser.error("Pass an address or --uuid.")

    try:
        dossier, code = build_dossier(
            args.address,
            args.uuid,
            message_limit=args.messages,
            activity_limit=args.activity,
            include_raw=args.raw,
        )
    except DataSiftAuthError as e:
        print(json.dumps({
            "found": False,
            "error": "auth",
            "detail": str(e),
            "fix": "Set DATASIFT_API_KEY (Fly secret or local .env). See guides/API_KEYS_AND_SECRETS.md.",
        }, indent=2))
        return 2
    except CRMError as e:
        print(json.dumps({
            "found": False,
            "error": "crm",
            "detail": str(e),
            "fix": f"Check the endpoint and request shape at {PORTAL_URL}",
        }, indent=2))
        return 1

    print(json.dumps(dossier, indent=2, ensure_ascii=False, default=str))
    return code


if __name__ == "__main__":
    sys.exit(main())
