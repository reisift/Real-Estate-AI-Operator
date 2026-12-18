"""What the mouth is allowed to say.

ElevenLabs will read 162,000 as digits and Dr as the letters D-R.
This rewrites the line first: numbers as words, street suffixes as words.
Discord text and the message board stay as written. Only the voice uses this.
"""
from __future__ import annotations

import re

from .scope import STATE_NAMES

_ONES = [
    "zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine",
    "ten", "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen",
    "seventeen", "eighteen", "nineteen",
]
_TENS = ["", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]

# USPS street suffixes. The last word of a house-number span.
_SUFFIX = {
    "aly": "Alley", "anx": "Annex", "arc": "Arcade", "ave": "Avenue", "av": "Avenue",
    "byu": "Bayou", "bch": "Beach", "bnd": "Bend", "blf": "Bluff", "blvd": "Boulevard",
    "br": "Branch", "brg": "Bridge", "brk": "Brook", "bg": "Burg", "byp": "Bypass",
    "cp": "Camp", "cyn": "Canyon", "cpe": "Cape", "cswy": "Causeway", "ctr": "Center",
    "cir": "Circle", "ct": "Court", "cv": "Cove", "crk": "Creek", "cres": "Crescent",
    "xing": "Crossing", "dl": "Dale", "dm": "Dam", "dr": "Drive", "dv": "Divide",
    "est": "Estate", "expy": "Expressway", "ext": "Extension", "fall": "Fall",
    "fls": "Falls", "fry": "Ferry", "fld": "Field", "flt": "Flat", "frd": "Ford",
    "frst": "Forest", "frg": "Forge", "frk": "Fork", "ft": "Fort", "fwy": "Freeway",
    "gdn": "Garden", "gtwy": "Gateway", "gln": "Glen", "gn": "Green", "grv": "Grove",
    "hbr": "Harbor", "hvn": "Haven", "hts": "Heights", "hwy": "Highway", "hl": "Hill",
    "holw": "Hollow", "inlt": "Inlet", "is": "Island", "isle": "Isle", "jct": "Junction",
    "ky": "Key", "knl": "Knoll", "lk": "Lake", "lndg": "Landing", "ln": "Lane",
    "lgt": "Light", "lf": "Loaf", "lck": "Lock", "ldg": "Lodge", "loop": "Loop",
    "mall": "Mall", "mnr": "Manor", "mdw": "Meadow", "ml": "Mill", "msn": "Mission",
    "mt": "Mount", "mtn": "Mountain", "nck": "Neck", "orch": "Orchard", "oval": "Oval",
    "park": "Park", "pkwy": "Parkway", "pass": "Pass", "psge": "Passage", "path": "Path",
    "pike": "Pike", "pne": "Pine", "pl": "Place", "pln": "Plain", "plz": "Plaza",
    "pt": "Point", "prt": "Port", "pr": "Prairie", "radl": "Radial", "ramp": "Ramp",
    "rnch": "Ranch", "rpd": "Rapid", "rpds": "Rapids", "rst": "Rest", "rdg": "Ridge",
    "riv": "River", "rd": "Road", "rte": "Route", "row": "Row", "rue": "Rue",
    "run": "Run", "shl": "Shoal", "shrs": "Shores", "skwy": "Skyway", "spg": "Spring",
    "spgs": "Springs", "spur": "Spur", "sq": "Square", "sta": "Station",
    "stra": "Stream", "st": "Street", "smt": "Summit", "ter": "Terrace",
    "trwy": "Throughway", "trce": "Trace", "trak": "Track", "trfy": "Trafficway",
    "trl": "Trail", "trlr": "Trailer", "tunl": "Tunnel", "tpke": "Turnpike",
    "upas": "Underpass", "un": "Union", "vly": "Valley", "via": "Via", "vw": "View",
    "vlg": "Village", "vl": "Ville", "vis": "Vista", "walk": "Walk", "wall": "Wall",
    "wl": "Well", "wls": "Wells",
}
_DIR = {
    "n": "North", "s": "South", "e": "East", "w": "West",
    "ne": "Northeast", "nw": "Northwest", "se": "Southeast", "sw": "Southwest",
}
_UNIT = {
    "apt": "Apartment", "bsmt": "Basement", "bldg": "Building", "dept": "Department",
    "fl": "Floor", "frnt": "Front", "hngr": "Hangar", "lbby": "Lobby", "lot": "Lot",
    "lowr": "Lower", "ofc": "Office", "ph": "Penthouse", "pier": "Pier", "rear": "Rear",
    "rm": "Room", "side": "Side", "slip": "Slip", "spc": "Space", "ste": "Suite",
    "unit": "Unit", "uppr": "Upper",
}

_SUF_ALT = "|".join(sorted(_SUFFIX, key=len, reverse=True))
_ADDR = re.compile(
    rf"\b(\d{{1,6}})\s+"
    rf"((?:[A-Za-z][A-Za-z.'-]*\s+){{0,5}})"
    rf"({_SUF_ALT})\.?\b",
    re.I,
)
_UNIT_AFTER = re.compile(r"\b(Apt|Ste|Bldg|Unit|Rm|Fl|Lot|Ph)\.?\s+(?=#?\d)", re.I)
_STATE_ZIP = re.compile(r",\s*([A-Za-z]{2})\s+(\d{5})(?:-(\d{4}))?\b")
_NAMED_ZIP = re.compile(r"\b(ZIP(?: code)? )([0-9]{5})\b", re.I)
_UNIT_WORD = re.compile(
    r"(\$?\d[\d,]*(?:\.\d+)?)\s*(sq\.?\s*ft\.?|sqft|sf)\b"
    r"|(\$?\d[\d,]*(?:\.\d+)?)\s+(mi)\b",
    re.I,
)
_NUMBER = re.compile(
    r"(?P<cur>\$)?(?P<num>\d{1,3}(?:,\d{3})+|\d+)(?P<dec>\.\d+)?(?P<pct>\s*%)?"
)


def _under_thousand(n: int) -> str:
    if n < 20:
        return _ONES[n]
    if n < 100:
        tens, rest = divmod(n, 10)
        return _TENS[tens] if rest == 0 else f"{_TENS[tens]}-{_ONES[rest]}"
    hundreds, rest = divmod(n, 100)
    head = f"{_ONES[hundreds]} hundred"
    return head if rest == 0 else f"{head} {_under_thousand(rest)}"


def cardinal(n: int) -> str:
    """62 → sixty-two. 162000 → one hundred sixty-two thousand."""
    if n < 0:
        return "negative " + cardinal(-n)
    parts: list[str] = []
    for size, name in ((1_000_000_000, "billion"), (1_000_000, "million"), (1_000, "thousand")):
        if n >= size:
            count, n = divmod(n, size)
            parts.append(f"{_under_thousand(count)} {name}")
    if n or not parts:
        parts.append(_under_thousand(n))
    return " ".join(parts)


def year_words(n: int) -> str:
    """1992 → nineteen ninety-two. 2026 → twenty twenty-six."""
    if 2000 <= n <= 2009:
        rest = n - 2000
        return "two thousand" if rest == 0 else f"two thousand {cardinal(rest)}"
    if 2010 <= n <= 2099:
        hi, lo = divmod(n, 100)
        return f"{cardinal(hi)} {cardinal(lo)}" if lo else f"{cardinal(hi)} hundred"
    hi, lo = divmod(n, 100)
    left = cardinal(hi)
    if lo == 0:
        return f"{left} hundred"
    if lo < 10:
        return f"{left} oh {cardinal(lo)}"
    return f"{left} {cardinal(lo)}"


def _zip_words(z: str) -> str:
    """32218 → three twenty-two eighteen. Not three, two, two, one, eight."""
    if len(z) != 5 or not z.isdigit():
        return z
    def pair(code):
        return ("oh " if code[0] == "0" else "") + cardinal(int(code))
    return f"{cardinal(int(z[0]))} {pair(z[1:3])} {pair(z[3:5])}"


def apply_feedback(text: str, feedback: list[str]) -> str:
    """Format explicit ZIPs for this spoken assignment only. Leave counts and chat copies alone."""
    for note in reversed(feedback):
        if not re.search(r"\bzips?\b", note, re.I):
            continue
        if re.search(r"\b(?:don['’]?t|do not|stop|group(?:ed)?|in pairs)\b", note, re.I):
            break
        if re.search(r"\b(?:digit[- ]by[- ]digit|one digit at a time|each digit|individual digits)\b", note, re.I):
            return _NAMED_ZIP.sub(lambda m: m[1] + " ".join(_ONES[int(d)] for d in m[2]), text)
    return text


def _expand_address(match: re.Match) -> str:
    number, middle, last = match.group(1), match.group(2), match.group(3)
    suffix = _SUFFIX.get(last.lower().rstrip("."))
    if not suffix:
        return match.group(0)
    words = middle.split()
    token = words[0].lower().rstrip(".") if words else ""
    if token in _DIR and len(token) <= 2:
        words[0] = _DIR[token]
    return f"{number} {' '.join(words)} {suffix}".replace("  ", " ").strip()


def _expand_unit(match: re.Match) -> str:
    word = match.group(1)
    said = _UNIT.get(word.lower().rstrip("."))
    return f"{said} " if said else match.group(0)


def _expand_state(match: re.Match) -> str:
    code = match.group(1).upper()
    state = STATE_NAMES.get(code)
    if not state:
        return match.group(0)
    spoken = _zip_words(match.group(2))
    plus = match.group(3)
    if plus and len(plus) == 4:
        spoken += f" dash {cardinal(int(plus[:2]))} {cardinal(int(plus[2:]))}"
    return f", {state} {spoken}"


def _units(match: re.Match) -> str:
    if match.group(1):
        return f"{match.group(1)} square feet"
    return f"{match.group(3)} miles"


def _number(match: re.Match, source: str) -> str:
    raw_num = match.group("num")
    digits = raw_num.replace(",", "")
    if len(digits) > 6 and not match.group("cur") and "," not in raw_num:
        return match.group(0)
    dec = match.group("dec")
    after = source[match.end() : match.end() + 16]
    n = int(digits)
    house = bool(re.match(r"\s+[A-Z]", after))
    if (
        not match.group("cur")
        and not dec
        and not match.group("pct")
        and not house
        and "," not in raw_num
        and len(digits) == 4
        and 1800 <= n <= 2099
    ):
        words = year_words(n)
    else:
        words = cardinal(n)
        if dec:
            words += " point " + " ".join(cardinal(int(ch)) for ch in dec[1:])
    if match.group("cur"):
        words += " dollar" if n == 1 and not dec else " dollars"
        if dec:
            cents = int(dec[1:].ljust(2, "0")[:2])
            if cents:
                words += f" and {cardinal(cents)} cents"
    if match.group("pct"):
        words += " percent"
    return words


def for_mouth(text: str) -> str:
    """The line ElevenLabs should read. Digits and street abbreviations are already words."""
    said = text or ""
    if not said.strip():
        return said
    said = _UNIT_WORD.sub(_units, said)
    said = _NAMED_ZIP.sub(lambda m: m[1] + _zip_words(m[2]), said)
    said = _ADDR.sub(_expand_address, said)
    said = _STATE_ZIP.sub(_expand_state, said)
    said = _UNIT_AFTER.sub(_expand_unit, said)

    def repl(match: re.Match) -> str:
        return _number(match, said)

    return _NUMBER.sub(repl, said)
