"""Add a county's rows to the DataSift account.

A county script pulls its own site and hands back rows in the DataSift column
names (`columns.DATASIFT_COLUMNS`). This module does the rest, for
every county the same way. Look the street up. A hit gets the list, the tags,
the message board, and that county's custom fields. The owner on the record
is left as it is. A miss is created.

`lists.pack` reads `src/county_lists.md` and passes out that list's tags, message
board, and custom-field values. A list only names what it needs. Shared is on
every list. A county's `<county>_fields.md` only adds what is true of that
county. `niche_fields` creates a missing group, then any field the account
does not already have. A tag already on the row is not added twice.
Each board line is posted only when that column has a value. A note the
county already wrote is posted after those lines. Beds, baths, lot size, and
the other core details are not written. Adding the property fills those.

Writes stay previews until commit is true.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

APP = Path(__file__).resolve().parents[1]
if str(APP) not in sys.path:
    sys.path.insert(0, str(APP))

from clients import account  # noqa: E402
from lists import pack  # noqa: E402
from niche_fields import ensure, load_for  # noqa: E402

# Filing facts. The same four on every county. They are property fields, not
# custom fields. Core details (beds, baths, lot, sqft, year, structure, value,
# last sale, equity, parcel id) are not here.
PROPERTY = {
    "Tax Auction Date": "tax_auction_date",
    "Foreclosure Date": "foreclosure_date",
    "Probate Open Date": "probate_open_date",
    "Personal Representative": "personal_representative",
}


def _labels(client) -> dict[str, str]:
    out = {}
    for row in client.custom_fields():
        label = str(row.get("label") or "")
        if label:
            out[label.casefold()] = label
    return out


def _property_fields(row: dict) -> dict:
    fields = {}
    for column, key in PROPERTY.items():
        raw = row.get(column)
        if raw is None or str(raw).strip() == "":
            continue
        fields[key] = str(raw).strip()
    return fields


def _values(handed: dict, labels: dict[str, str]) -> dict:
    """Keep the field values the list passed out, when the account has that label."""
    values = {}
    for label, raw in handed["fields"].items():
        real = labels.get(label.casefold())
        if real:
            values[real] = raw
    return values


def _hit(client, street: str) -> dict | None:
    want = street.casefold()
    for row in client.find_record(street):
        if want in str(row.get("address") or "").casefold() and row.get("uuid"):
            return row
    return None


def _apply(client, target: str, row: dict, handed: dict, values: dict, *, commit: bool) -> None:
    listed = str(row.get("Lists") or "").strip()
    if listed:
        client.add_to_list(target, listed, commit=commit)
    if handed["tags"]:
        client.add_tag(target, handed["tags"], commit=commit)
    if handed["board"]:
        client.add_note(target, handed["board"], commit=commit)
    facts = _property_fields(row)
    if facts:
        client.update_record(target, facts, commit=commit)
    if values:
        client.set_record_fields(target, values, commit=commit)


def save_rows(rows: list[dict], county: Path, *, commit: bool) -> dict:
    """created, updated, failed. An existing record's owner is not changed.

    `county` is the county folder. The lists are src/county_lists.md. The
    county file adds anything that county has on top.
    """
    counts = {"created": 0, "updated": 0, "failed": 0}
    lists: list[str] = []
    if not rows:
        return counts
    spec = load_for(county)
    client = account()
    seen: set[str] = set()
    for row in rows:
        listed = str(row.get("Lists") or "").strip()
        key = listed.casefold()
        if not listed or key in seen:
            continue
        seen.add(key)
        lists.append(listed)
        ensure(client, spec, listed, commit=commit)
    labels = _labels(client)
    for row in rows:
        street = str(row.get("Property Street Address") or "").strip()
        state = str(row.get("Property State") or "").strip()
        if not street or not state:
            counts["failed"] += 1
            print("SAVE failed:", street[:40] or "(no street)", "missing street or state")
            continue
        try:
            hit = _hit(client, street)
            handed = pack(str(row.get("Lists") or ""), row, county)
            values = _values(handed, labels)
            if hit:
                _apply(client, str(hit["uuid"]), row, handed, values, commit=commit)
                counts["updated"] += 1
                continue
            first = str(row.get("Owner First Name") or "").strip()
            last = str(row.get("Owner Last Name") or "").strip()
            mail_street = str(row.get("Mailing Street Address") or "").strip()
            mailing = None
            if mail_street:
                mailing = {
                    "street": mail_street,
                    "city": row.get("Mailing City") or "",
                    "state": row.get("Mailing State") or "",
                    "postal_code": str(row.get("Mailing ZIP Code") or ""),
                }
            created = client.add_property(
                street,
                str(row.get("Property City") or ""),
                state,
                str(row.get("Property ZIP Code") or ""),
                first_name=first,
                last_name="" if not first else last,
                company="" if first else last,
                lists=str(row.get("Lists") or ""),
                tags=", ".join(handed["tags"]),
                notes=handed["board"],
                mailing=mailing,
                commit=commit,
            )
            if commit:
                result = created.get("result") if isinstance(created, dict) else None
                uuid = (result or {}).get("uuid") if isinstance(result, dict) else None
                if not uuid:
                    again = _hit(client, street)
                    uuid = again.get("uuid") if again else None
                if uuid:
                    facts = _property_fields(row)
                    if facts:
                        client.update_record(str(uuid), facts, commit=True)
                    if values:
                        client.set_record_fields(str(uuid), values, commit=True)
            counts["created"] += 1
        except Exception as exc:  # one address does not sink the rest
            counts["failed"] += 1
            print("SAVE failed:", street[:40], type(exc).__name__, str(exc)[:160])
    if commit:
        _post_run(counts, lists)
    return counts


def _post_run(counts: dict, lists: list[str]) -> None:
    """Tell the app the upload finished. The app shows it, and posts the webhook if one is set."""
    base = os.environ.get("SIFTFTM_URL", "").strip().rstrip("/")
    if not base:
        return
    now = datetime.now(timezone.utc).isoformat()
    uploaded = counts["created"] + counts["updated"]
    payload = {
        "started": now,
        "finished": now,
        "committed": True,
        "blocked": False,
        "stages": [{
            "name": ", ".join(lists) or "upload",
            "status": "failed" if counts["failed"] and not uploaded else "ok",
            "detail": "created %d, updated %d, failed %d" % (counts["created"], counts["updated"], counts["failed"]),
            "records": uploaded + counts["failed"],
            "uploaded": uploaded,
            "seconds": 0,
        }],
        "costs": [],
    }
    try:
        req = urllib.request.Request(
            base + "/api/runs",
            data=json.dumps(payload).encode(),
            headers={"content-type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=5)
    except Exception as exc:
        print("APP did not take the run:", type(exc).__name__, str(exc)[:120])
