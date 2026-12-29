"""Probate rules for one property. Not a client.

The client is clients/datasift_account.py. Whether the owner on file is still
current is clients/owner_current.py. This file does not rename an owner. A
county script calls account() and uses find_record, add_property, add_tag,
add_note, and set_record_fields. The personal representative is the owner on
a new record. The deceased stays on the message board.

    python clients/add_property.py facts.json
    python clients/add_property.py facts.json --commit
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from clients import account  # noqa: E402
from clients.owner_current import decide  # noqa: E402


LIST = "Probate"
TAGS = ("FTM", "First to Market")
FIELDS = {
    "probate case number": "text",
    "death certificate filed": "boolean",
}
SUFFIX = {
    "street": "ST", "st": "ST", "avenue": "AVE", "ave": "AVE",
    "road": "RD", "rd": "RD", "drive": "DR", "dr": "DR",
    "boulevard": "BLVD", "blvd": "BLVD", "lane": "LN", "ln": "LN",
    "court": "CT", "ct": "CT", "circle": "CIR", "cir": "CIR",
    "way": "WAY", "place": "PL", "pl": "PL", "terrace": "TER", "trail": "TRL",
}
JUNIOR = {"jr", "sr", "ii", "iii", "iv", "junior", "senior"}


def abbreviate(street: str) -> str:
    parts = street.split()
    if parts:
        key = parts[-1].rstrip(".").lower()
        if key in SUFFIX:
            parts[-1] = SUFFIX[key]
    return " ".join(parts)


def board(facts: dict) -> str:
    """One line per person. The PR is marked. No sentences."""
    lines = [f"Deceased: {facts['decedent']}"]
    for person in facts.get("people") or []:
        mark = " (PR)" if person.get("pr") else ""
        lines.append(f"{person['relation']}: {person['name']}{mark}")
        if person.get("address"):
            lines.append(person["address"])
    if facts.get("filed"):
        lines.append(f"Filed: {facts['filed']}")
    if facts.get("note"):
        lines.append(facts["note"])
    return "\n".join(lines)


def _split_name(full: str) -> tuple[str, str]:
    parts = [
        part for part in full.replace(",", " ").split()
        if part.rstrip(".").lower() not in JUNIOR
    ]
    if len(parts) < 2:
        return "", " ".join(parts)
    return parts[0], " ".join(parts[1:])


def _tags(facts: dict) -> list[str]:
    tags = list(TAGS)
    if facts.get("week"):
        tags.append(facts["week"])
    if facts.get("county"):
        tags.append(f"{facts['county']} County")
    return tags


def _field_values(facts: dict) -> dict:
    filed = facts.get("death_certificate_filed")
    return {
        "probate case number": str(facts.get("case_number") or ""),
        "death certificate filed": "true" if filed else "false",
    }


def _ensure_list(client, commit: bool) -> dict | None:
    titles = {str(row.get("title") or "").casefold() for row in client.lists()}
    if LIST.casefold() in titles:
        return None
    return client.create_list(LIST, commit=commit)


def _ensure_fields(client, commit: bool) -> list[dict]:
    plans = []
    groups = client.custom_field_groups()
    group = next((row for row in groups if str(row.get("label") or "").casefold() == "probate"), None)
    group_id = None if group is None else group.get("id")
    if group is None:
        made = client.create_custom_field_group("Probate", commit=commit)
        plans.append(made)
        if commit:
            group_id = (made.get("result") or {}).get("id")
    have = {str(row.get("label") or "").casefold() for row in client.custom_fields()}
    for label, kind in FIELDS.items():
        if label.casefold() in have:
            continue
        plans.append(client.create_custom_field(label, kind, group_id=group_id, commit=commit))
    return plans


def _mailing(facts: dict) -> dict:
    mail = facts.get("mailing") or {}
    if not mail.get("street"):
        return {}
    return {
        "street": abbreviate(mail["street"]),
        "city": mail.get("city", ""),
        "state": mail.get("state", ""),
        "postal_code": str(mail.get("zip", "")),
    }


def add_one(facts: dict, *, commit: bool) -> dict:
    """Preview unless commit is true. Does not skip trace."""
    street = abbreviate(facts["street"])
    city = facts["city"]
    state = facts["state"]
    postal = str(facts["zip"])
    owner_name = facts.get("owner") or ""
    first, last = _split_name(owner_name)
    note = board(facts)
    client = account()
    setup = {"list": _ensure_list(client, commit), "fields": _ensure_fields(client, commit)}
    found = client.find_record(street)
    same = [
        row for row in found
        if street.casefold() in str(row.get("address") or "").casefold()
    ]
    values = _field_values(facts)
    if same:
        record = same[0]
        target = record.get("uuid") or street
        mailing = _mailing(facts)
        if record.get("uuid"):
            owner = decide(client.record(str(record["uuid"])), owner_name, mailing or None)
        else:
            owner = {
                "action": "lookup",
                "write": False,
                "reason": "The address matched and the property id was missing, so the deed names were not read.",
                "matched": "",
                "owner_name": str(record.get("owner") or ""),
                "deed_names": [],
                "mailing_same": None,
            }
        listed = client.add_to_list(target, LIST, commit=commit)
        tagged = client.add_tag(target, _tags(facts), commit=commit)
        posted = client.add_note(target, note, commit=commit)
        fields = client.set_record_fields(target, values, commit=commit)
        return {
            "action": "updated", "record": record, "list": listed, "tags": tagged,
            "note": posted, "fields": fields, "owner": owner, "setup": setup,
        }
    created = client.add_property(
        street, city, state, postal,
        first_name=first, last_name=last, lists=LIST, tags=", ".join(_tags(facts)),
        notes=note, mailing=_mailing(facts) or None, commit=commit,
    )
    fields = None
    if commit:
        again = client.find_record(street)
        hit = next((row for row in again if row.get("uuid")), None)
        if hit:
            fields = client.set_record_fields(hit["uuid"], values, commit=True)
    else:
        fields = {"values": values}
    return {"action": "created", "result": created, "fields": fields, "setup": setup}


def main() -> None:
    parser = argparse.ArgumentParser(description="Add one probate property")
    parser.add_argument("facts")
    parser.add_argument("--commit", action="store_true")
    args = parser.parse_args()
    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    print(json.dumps(add_one(facts, commit=args.commit), indent=2, default=str))


if __name__ == "__main__":
    main()
