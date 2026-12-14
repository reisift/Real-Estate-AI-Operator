"""Is the owner already on this property still the person in the row?

Used by the account client (agents) and by SiftFTM (apps). The app keeps its own
copy at SiftStack/apps/SiftFTM/clients/owner_current.py and does not import this
file. Change both.

This does not write, and it does not look up a mailing. The catalog has no
owner-by-mailing route. A mailing change comes back as lookup until the caller
has checked and passes mailing_taken.

mailing_taken:
  None     not checked yet
  "free"   checked, no other owner has that mailing
  "<uuid>" that owner already has it
"""

from __future__ import annotations

import re

_SUFFIX = {"jr", "sr", "ii", "iii", "iv", "junior", "senior"}
_ABBR = {
    "street": "st", "st": "st", "avenue": "ave", "ave": "ave",
    "road": "rd", "rd": "rd", "drive": "dr", "dr": "dr",
    "boulevard": "blvd", "blvd": "blvd", "lane": "ln", "ln": "ln",
    "court": "ct", "ct": "ct", "circle": "cir", "cir": "cir",
    "place": "pl", "pl": "pl", "terrace": "ter", "ter": "ter",
    "trail": "trl", "trl": "trl", "way": "way",
}


def _tokens(name: str) -> list[str]:
    parts = re.findall(r"[a-z0-9]+", str(name or "").casefold())
    return [part for part in parts if part not in _SUFFIX]


def same_person(left: str, right: str) -> bool:
    """First and last match. A middle name or a Jr on one side still matches."""
    a, b = _tokens(left), _tokens(right)
    if not a or not b:
        return False
    if a == b:
        return True
    if len(a) >= 2 and len(b) >= 2 and a[0] == b[0] and a[-1] == b[-1]:
        return True
    return len(a) == 2 and len(b) == 2 and a[0] == b[-1] and a[-1] == b[0]


def _street_key(street: str) -> str:
    parts = re.findall(r"[a-z0-9]+", str(street or "").casefold())
    if parts and parts[-1] in _ABBR:
        parts[-1] = _ABBR[parts[-1]]
    return " ".join(parts)


def _zip(value: str) -> str:
    digits = re.sub(r"\D", "", str(value or ""))
    return digits[:5]


def same_mailing(left: dict | None, right: dict | None) -> bool:
    a, b = left or {}, right or {}
    street_a, street_b = _street_key(a.get("street")), _street_key(b.get("street"))
    if not street_a or not street_b or street_a != street_b:
        return False
    for key in ("city", "state"):
        one, two = str(a.get(key) or "").strip().casefold(), str(b.get(key) or "").strip().casefold()
        if one and two and one != two:
            return False
    zip_a, zip_b = _zip(a.get("postal_code") or a.get("zip")), _zip(b.get("postal_code") or b.get("zip"))
    return not zip_a or not zip_b or zip_a == zip_b


def _names(person: dict) -> list[str]:
    if not isinstance(person, dict):
        text = str(person or "").strip()
        return [text] if text else []
    found = []
    first = str(person.get("first_name") or "").strip()
    last = str(person.get("last_name") or "").strip()
    full = str(person.get("full_name") or "").strip()
    company = str(person.get("company") or "").strip()
    if first or last:
        found.append(f"{first} {last}".strip())
    if full:
        found.append(full)
    if company:
        found.append(company)
    return found


def _mailing_of(owner: dict) -> dict:
    address = owner.get("address") if isinstance(owner, dict) else None
    if isinstance(address, str):
        return {"street": address, "city": "", "state": "", "postal_code": ""}
    address = address or {}
    return {
        "street": address.get("street") or "",
        "city": address.get("city") or "",
        "state": address.get("state") or "",
        "postal_code": str(address.get("postal_code") or address.get("zip") or ""),
    }


def _deed(record: dict) -> list[tuple[str, str]]:
    """(slot, name) for each other person on the deed. Owner 1 is not in this list."""
    rows = []
    for index, person in enumerate(record.get("secondary_owners") or [], start=2):
        for name in _names(person):
            rows.append((f"owner_{index}", name))
            break
    return rows


def decide(record: dict, name: str, mailing: dict | None = None, mailing_taken: str | None = None) -> dict:
    """What an upload should do with the owner already on this property.

    action is current, update, modal, swap, or lookup. write is always false.
    """
    record = record or {}
    owner = record.get("owner") or {}
    if isinstance(owner, str):
        owner = {"full_name": owner}
    owner_names = _names(owner)
    owner_label = owner_names[0] if owner_names else ""
    deed = _deed(record)
    on_file = _mailing_of(owner)
    row_mail = mailing or {}
    has_row_mail = bool(_street_key(row_mail.get("street")))
    mailing_same = same_mailing(row_mail, on_file) if has_row_mail else None
    mailing_diff = has_row_mail and not mailing_same
    owner_id = str(owner.get("uuid") or owner.get("id") or "")
    taken = mailing_taken
    if taken and taken not in ("free",) and owner_id and taken == owner_id:
        taken = "free"

    base = {
        "write": False,
        "owner_name": owner_label,
        "deed_names": [label for _slot, label in deed],
        "mailing_same": mailing_same,
    }

    def out(action: str, reason: str, matched: str = "") -> dict:
        return {"action": action, "reason": reason, "matched": matched, **base}

    if not _tokens(name):
        return out("lookup", "The row has no owner name, so the owner on file was not compared.")

    if any(same_person(name, label) for label in owner_names):
        if not mailing_diff:
            return out("current", "The name matches Owner 1 and the mailing is not a new address.", "owner_1")
        if taken is None:
            return out(
                "lookup",
                "The name matches Owner 1 and the mailing is different. Look that mailing up before an update. "
                "There is no owner-by-mailing route in the catalog.",
                "owner_1",
            )
        if taken == "free":
            return out("update", "The name matches Owner 1 and the new mailing is not on another owner.", "owner_1")
        return out("modal", "That mailing is already on another owner. The screen asks swap or merge. Do not update.", "owner_1")

    for slot, label in deed:
        if not same_person(name, label):
            continue
        return out(
            "current",
            f"The name is {slot.replace('_', ' ')} on the deed. Owner 1 keeps the mailing and the phones.",
            slot,
        )

    if mailing_same:
        return out(
            "modal",
            "The mailing is already Owner 1's, and the name is not Owner 1 or anyone else on the deed. "
            "The screen asks swap or merge. Do not update.",
        )
    if not has_row_mail:
        return out("lookup", "The name is not on the deed and the row has no mailing, so it cannot be compared.")
    if taken is None:
        return out(
            "lookup",
            "The name is not on the deed and the mailing is different. Look that mailing up before a swap. "
            "There is no owner-by-mailing route in the catalog.",
        )
    if taken == "free":
        return out("swap", "The name is not on the deed and the mailing is not on another owner. Swap from the property page.")
    return out("modal", "That mailing is already on another owner. The screen asks swap or merge. Do not patch the owner.")
