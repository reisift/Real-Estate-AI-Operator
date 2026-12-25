"""Is this the same property? One strict comparison for caches, CRM IDs and operator approvals.

compare() answers "match", "conflict" (different street, unit, ZIP or locality) or "unknown"
(not enough on one side to tell). Only "match" may reuse a result or write to a record.
"""
from __future__ import annotations

import re

_UNIT_WORDS = r"apt|apartment|unit|ste|suite|bldg|building|lot|rm|room"
_UNIT_RE = re.compile(rf"(?:\b(?:{_UNIT_WORDS})\b\.?\s*|#\s*)([a-z0-9-]+)\b")
_SUFFIX = {
    "street": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr", "lane": "ln", "court": "ct",
    "boulevard": "blvd", "place": "pl", "circle": "cir", "parkway": "pkwy", "highway": "hwy",
    "terrace": "ter", "trail": "trl", "square": "sq", "north": "n", "south": "s", "east": "e", "west": "w",
    "northeast": "ne", "northwest": "nw", "southeast": "se", "southwest": "sw", "mount": "mt", "saint": "st",
}
_STATES = {
    "alabama": "al", "alaska": "ak", "arizona": "az", "arkansas": "ar", "california": "ca", "colorado": "co",
    "connecticut": "ct", "delaware": "de", "florida": "fl", "georgia": "ga", "hawaii": "hi", "idaho": "id",
    "illinois": "il", "indiana": "in", "iowa": "ia", "kansas": "ks", "kentucky": "ky", "louisiana": "la",
    "maine": "me", "maryland": "md", "massachusetts": "ma", "michigan": "mi", "minnesota": "mn",
    "mississippi": "ms", "missouri": "mo", "montana": "mt", "nebraska": "ne", "nevada": "nv",
    "new hampshire": "nh", "new jersey": "nj", "new mexico": "nm", "new york": "ny", "north carolina": "nc",
    "north dakota": "nd", "ohio": "oh", "oklahoma": "ok", "oregon": "or", "pennsylvania": "pa",
    "rhode island": "ri", "south carolina": "sc", "south dakota": "sd", "tennessee": "tn", "texas": "tx",
    "utah": "ut", "vermont": "vt", "virginia": "va", "washington": "wa", "west virginia": "wv",
    "wisconsin": "wi", "wyoming": "wy", "district of columbia": "dc",
}
_STATE_RE = re.compile(r"\b(" + "|".join(sorted(_STATES, key=len, reverse=True)) + r")\b")
_ZIP_RE = re.compile(r"\b(\d{5})(?:\s*-\s*\d{4})?\b")


def _words(text: str) -> list[str]:
    return re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).split()


def unit_of(text: str) -> str:
    """'Apt 2', 'Unit 2', '#2' and 'Suite 2' are all unit '2'. Empty when there is none."""
    found = _UNIT_RE.search(str(text or "").casefold())
    return found.group(1) if found else ""


def _strip_unit(text: str) -> str:
    return _UNIT_RE.sub(" ", str(text or "").casefold())


def street_key(text: str) -> str:
    return " ".join(_SUFFIX.get(w, w) for w in _words(_strip_unit(text)))


def canonical(text: str) -> str:
    """Free text with every unit notation as 'unit X' and street words in short form."""
    low = _UNIT_RE.sub(lambda m: f" unit {m.group(1)} ", str(text or "").casefold())
    return " ".join(_SUFFIX.get(w, w) for w in _words(low))


def locality(text: str) -> tuple[set[str], str]:
    """City and state words plus the 5-digit ZIP. State names become their two letters."""
    low = _strip_unit(text)
    zip_found = _ZIP_RE.search(low)
    zip_code = zip_found.group(1) if zip_found else ""
    low = _ZIP_RE.sub(" ", low)
    low = _STATE_RE.sub(lambda m: _STATES[m.group(1)], low)
    return {_SUFFIX.get(w, w) for w in _words(low)}, zip_code


def parse(address: str) -> dict:
    """Street (before the first comma), unit anywhere, and everything after the street as locality."""
    raw = str(address or "")
    parts = [p for p in raw.split(",") if _words(p)]
    street_part = parts[0] if parts else ""
    words, zip_code = locality(" ".join(parts[1:]))
    # Unit given as its own comma part ("12 Main St, Apt 2, ...") leaves no locality word behind.
    return {"street": street_key(street_part), "unit": unit_of(raw), "words": words, "zip": zip_code}


def compare(requested: str, resolved: str, fields: dict | None = None) -> str:
    """'match' only when the resolved property agrees with everything the request named."""
    req = parse(requested)
    got = parse(resolved)
    fields = fields if isinstance(fields, dict) else {}
    for name in ("city", "state"):
        got["words"] |= locality(str(fields.get(name) or ""))[0]
    field_zip = locality(str(fields.get("zip") or fields.get("postal_code") or ""))[1]
    if field_zip:
        if got["zip"] and got["zip"] != field_zip:
            return "conflict"
        got["zip"] = field_zip
    field_unit = unit_of(f"unit {fields['unit']}") if fields.get("unit") else ""
    if field_unit:
        if got["unit"] and got["unit"] != field_unit:
            return "conflict"
        got["unit"] = field_unit
    if not req["street"] or not got["street"]:
        return "unknown"
    if req["street"] != got["street"]:
        return "conflict"
    if req["unit"] != got["unit"]:
        return "conflict" if req["unit"] and got["unit"] else "unknown"
    if req["zip"] and got["zip"] and req["zip"] != got["zip"]:
        return "conflict"
    if req["zip"] and not got["zip"]:
        return "unknown"
    if req["words"]:
        if not got["words"]:
            return "unknown"
        if not req["words"] <= got["words"]:
            return "conflict"
    return "match"


def record_fields(row: dict) -> dict:
    """The property's structured location from a CRM search row or a full record.
    Never the owner's mailing address."""
    if not isinstance(row, dict):
        return {}
    addr = row.get("address") if isinstance(row.get("address"), dict) else row
    street = str(addr.get("street") or addr.get("address_1") or addr.get("line1") or "").strip()
    return {
        "street": street,
        "unit": str(addr.get("unit") or addr.get("address_2") or addr.get("unit_number") or "").strip(),
        "city": str(addr.get("city") or "").strip(),
        "state": str(addr.get("state") or "").strip(),
        "zip": str(addr.get("zip5") or addr.get("zip") or addr.get("postal_code") or "").strip()[:5],
    }


def compare_record(requested: str, row: dict) -> str:
    """compare() against a CRM row, using its structured fields before any flattened text."""
    fields = record_fields(row)
    if not fields.get("street"):
        flat = row.get("address") if isinstance(row.get("address"), str) else row.get("full_address")
        return compare(requested, str(flat or ""))
    street = fields["street"]
    if fields["unit"] and not unit_of(street):
        street = f"{street} unit {fields['unit']}"
    resolved = ", ".join(p for p in (street, fields["city"], f"{fields['state']} {fields['zip']}".strip()) if p)
    return compare(requested, resolved, {k: fields[k] for k in ("city", "state", "zip", "unit") if fields[k]})


def _record_id(row: dict) -> str:
    return str(row.get("uuid") or row.get("id") or row.get("dataflik_id") or "").strip()


def resolve(requested: str, rows: list[dict], *, record_id: str = "") -> dict:
    """Pick the one CRM record that is the requested property, or say why not.

    status "match": exactly one record agrees with everything the request named.
    status "ambiguous": more than one record could be it, or the request leaves out a unit, city,
      state or ZIP that would tell them apart. Stop and ask before reading seller details.
    status "none": nothing matches. Conflicting records are listed, never used.
    A trusted record_id wins only when that record does not conflict with the address.
    """
    rows = [r for r in rows or [] if isinstance(r, dict)]
    graded = [(r, compare_record(requested, r)) for r in rows]
    if record_id:
        for r, verdict in graded:
            if _record_id(r) == str(record_id) and verdict != "conflict":
                return {"status": "match", "record": r, "candidates": [r]}
    matches: dict[str, dict] = {}
    for r, verdict in graded:
        if verdict == "match":
            matches.setdefault(_record_id(r) or str(len(matches)), r)
    if len(matches) == 1:
        record = next(iter(matches.values()))
        return {"status": "match", "record": record, "candidates": [record]}
    if len(matches) > 1:
        return {"status": "ambiguous", "candidates": list(matches.values()),
                "reason": "More than one record in the account matches that address."}
    unsure = [r for r, verdict in graded if verdict == "unknown"]
    if unsure:
        return {"status": "ambiguous", "candidates": unsure,
                "reason": "The address leaves out a unit, city, state or ZIP needed to be sure which record it is."}
    return {"status": "none", "candidates": [], "conflicts": [r for r, _ in graded]}
