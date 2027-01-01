"""After transcription, before the model. Off-topic lines get a question, not a lecture.

The product, a real-estate investment, and how this company sells are in scope.
A misheard noun ("wheelchair") or a random topic is not. The caller has already
run heard_for_voice, so a known mishear is corrected before this check.
"""
from __future__ import annotations

import re

from . import registry

STATE_NAMES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "D C",
}
STATE_CODES = {name.casefold(): code for code, name in STATE_NAMES.items()}

STEER = (
    "That's outside DataSift, a deal, and how you sell. "
    "Did you mean a screen, a market, or the way you work a lead?"
)

# One hit keeps the line. Phrases are checked on the lowered text.
_DOMAIN = re.compile(
    r"\b(?:"
    r"datasift|rei\s?sift|sift\s*map|siftline|sift\s*stack|"
    r"market\s*finder|sold\s+propert\w*|doors?\s+to\s+deal|"
    r"skip\s*trace|phonebook|open\s+api|"
    r"propert\w*|house|houses|deal|deals|lead|leads|seller|sellers|buyer|buyers|"
    r"count(?:y|ies)|market|markets|zip|zips|city|cities|metro|suburb|"
    r"comp(?:s|ing)?|arv|rehab|equity|mortgage|tax|delinquen\w*|probate|foreclos\w*|"
    r"wholesal\w*|rental|rentals|flip|flips|cap\s*rate|noi|rent|tenant|"
    r"list|lists|record|records|owner|owners|phone|phones|distress\w*|vacant|absentee|"
    r"mail|drip|drips|sequence|offer|offers|contract|title|closing|"
    r"acquisition|disposition|kpi|investor|investors|invest\w*|"
    r"sold|price|prices|bed|beds|bath|baths|sq\.?\s*ft|lot|acre|"
    r"presets?|filter|filters|tag|tags|status|statuses|boards?|columns?|phases?|tasks?|cards?|"
    r"usage|credit|credits|api|endpoint|account|screen|page|feature|"
    r"tool|tools|branch|branches|limit|limits|error|errors|blocked|"
    r"address|addresses|score|scores|prediction|transaction|transactions|"
    r"follow[\s-]?up|cadence|objection|appointment|script|motivation|"
    r"seller\s+financ\w*|negotiat\w*|wholesale|assignment|"
    r"spend|spent|spending|cost|costs|ledger|"
    r"wake|citrus|franklin|cuyahoga|ohio|florida|nc|north\s+carolina|"
    r"alabama|alaska|arizona|arkansas|california|colorado|connecticut|delaware|"
    r"georgia|hawaii|idaho|illinois|indiana|iowa|kansas|kentucky|louisiana|"
    r"maine|maryland|massachusetts|michigan|minnesota|mississippi|missouri|"
    r"montana|nebraska|nevada|new\s+hampshire|new\s+jersey|new\s+mexico|new\s+york|"
    r"north\s+dakota|oklahoma|oregon|pennsylvania|rhode\s+island|"
    r"south\s+carolina|south\s+dakota|tennessee|texas|utah|vermont|virginia|"
    r"washington|west\s+virginia|wisconsin|wyoming"
    r")\b",
    re.I,
)

_UNDERWRITING = re.compile(r"\bunderwrit\w*|\b(?:offer\s+package|quick\s+screen)\b", re.I)
_NOT_A_DEAL = re.compile(r"\b(?:insur\w*|polic(?:y|ies)|bonds?|securities|ipos?|annuit\w*)\b", re.I)
_GEOGRAPHY = re.compile(r"\b(?:neighborhoods?|advanced\s+geography)\b", re.I)
_AREA_LOOKUP = re.compile(
    r"\b(?:search|find|look up|pull|list|show|count|check|filter|how many)\b"
    r"|\b(?:which|what) neighborhoods? (?:match|start|begin|contain|come up|are available)\b",
    re.I,
)
_NO_LOOKUP = re.compile(
    r"\b(?:(?:don['’]?t|do not|never|without|avoid|stop)\s+(?!spend|charg|pay|open|using credits)|"
    r"how (?:to|do|can|would|should)|"
    r"what (?:if|do you think)|should (?:i|we)|explain)\b", re.I,
)

# Housing-market weather is a skill. Outdoor weather stays out.
_MARKET_WEATHER = re.compile(
    r"\b(?:"
    r"market(?:[\s-]+finder)?[\s-]+weather|"
    r"(?:zip|county|neighborhood|housing|mls|investor)[\s-]+weather"
    r")\b",
    re.I,
)

# A hit here is out, even if a state name is in the same sentence ("weather in Ohio").
_OUT = re.compile(
    r"\b(?:"
    r"wheel\s*chairs?|quantum|physics|recipe|recipes|weather|forecast|"
    r"football|basketball|baseball|soccer|hockey|movie|movies|song|songs|"
    r"celebrity|celebrities|pokemon|minecraft|politics|election|vaccine|"
    r"symptom|symptoms|disease|homework|video\s+game|tv\s+show|"
    r"horoscope"
    r")\b",
    re.I,
)

_EXPLAIN = re.compile(
    r"(?<!don['’]t\s)(?<!do not\s)(?<!stop\s)(?<!quit\s)"
    r"\b(?:tell me(?: what you know| about)?|what do you know|explain|how (?:does|do)\b|what(?:'s| is) (?:a|an)\b|describe|talk about)\b",
    re.I,
)
_NEGATED_EXPLAIN = re.compile(
    r"\b(?:don['’]?t|do not|stop|quit)\s+(?:keep\s+)?(?:tell(?:ing)?\s+me|explain(?:ing)?|talk(?:ing)?)\b",
    re.I,
)
_IMPERATIVE = re.compile(
    r"\b(?:run\s+it|go\s+ahead|finish|continue|keep\s+going|do\s+(?:it|the|that|your)|"
    r"give\s+me\s+the\s+result|just\s+(?:run|do|give|go|finish)|proceed|execute|start\s+it)\b",
    re.I,
)
_FOLLOWUP = re.compile(
    r"\b(?:explain|describe|talk about|tell me (?:more )?about) (?:that|this|those|it|the (?:last|first|second) one)\b"
    r"|\bhow (?:do (?:we|you|i) (?:do|get|know|calculate|use|find) (?:it|that|this|those)"
    r"|does (?:it|that|this) (?:work|happen|change|affect))\b",
    re.I,
)

# "Yes, code 620299" is what we tell them to send, so it's about our work whatever was said just before it.
_CODE = re.compile(r"\bcode[\s:#]+(?=\w*\d)\w{4,}\b", re.I)

_GLUE = frozenset(
    "i me my you your we our they them it its a an the and or but so if then "
    "to of for on in at with from by as is are was were be been being "
    "do does did doing have has had having can could should would will "
    "just now again please hey hi hello yo yeah yes yep no nope ok okay "
    "let lets let's see there here this that those these what when where who why how "
    "know hear heard listening talk talking say said think thinking "
    "go going gonna wanna want need like about around "
    "uh um hmm mm yeah right well oh ah "
    "stop quiet hush silence enough cancel pause wait hold"
    .replace("'", "")
    .split()
)


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", (text or "").lower().replace("’", "'"))


def in_scope(text: str) -> bool:
    text = text or ""
    return bool(_DOMAIN.search(text) or _GEOGRAPHY.search(text) or registry.mentioned(text)
                or _UNDERWRITING.search(text) and not _NOT_A_DEAL.search(text))


def neighborhood_search(text: str) -> bool:
    """An explicit search or autocomplete question, even without the product name."""
    return bool(_GEOGRAPHY.search(text) and _AREA_LOOKUP.search(text) and not _NO_LOOKUP.search(text))


def _glue_only(text: str) -> bool:
    words = _words(text)
    if not words:
        return True
    return all(word.strip("'") in _GLUE for word in words)


def question(text: str, prior: str = "", *, active: bool = False) -> str:
    """The steer question, or empty when the line can go to the model."""
    said = " ".join((text or "").split())
    if not said:
        return ""
    if _OUT.search(_MARKET_WEATHER.sub(" ", said)):
        return STEER
    if in_scope(said) or _glue_only(said) or _CODE.search(said):
        return ""
    if active and _IMPERATIVE.search(said):
        return ""
    explain = bool(_EXPLAIN.search(said)) and not bool(_NEGATED_EXPLAIN.search(said))
    # A follow-up while the last line was the business stays. A new explain does not.
    if (active or in_scope(prior)) and (not explain or _FOLLOWUP.search(said)):
        return ""
    words = [word.strip("'") for word in _words(said) if word.strip("'") not in _GLUE]
    if explain and len(words) >= 1:
        return STEER
    if len(words) >= 2:
        return STEER
    return ""
