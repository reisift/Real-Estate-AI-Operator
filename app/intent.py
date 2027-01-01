"""What the operator asked for, in their own words.

Quotes, questions, declined skills, mixed instructions and follow-ups are read here so recognition,
spend, handoff and reuse cannot disagree. Permissions, identity and evidence stay in the runtime.
"""
from __future__ import annotations

import re

from . import quotes, scope

_VERBS = (
    r"check|pull|run|rerun|execute|do|redo|get|build|give|show|start|generate|create|make|"
    r"rank|count|overlay|audit|analy[sz]e|kick(?:\s+off)?|launch|put together|work up"
)
_POLITE = re.compile(r"\b(?:can|could|would|will) you\b|\bplease\b|\bi (?:want|need) you to\b", re.I)
_DISCUSS = re.compile(
    r"\b(?:what do you think|how do you feel|should we|should i|"
    r"would you|could we|what if|what would|how would|"
    r"i(?:'m| am) (?:thinking|curious|wondering)|wondering|"
    r"what about|how about|is it worth|does it make sense|"
    r"tell me about|walk me through|"
    r"how (?:does|do|did)|what (?:is|are|was|were)|"
    r"did you|when did|when was|have you|has (?:anyone|anybody)|"
    r"is (?:a|an|the)\b[^.!?\n]{0,50}\bworth)\b",
    re.I,
)
_NO = (
    r"(?:don['’]?t|dont|do not|never|stop|avoid|skip|no need to|"
    r"i don['’]?t want you to|i do not want you to|without)"
)
_STATE_NAME = "|".join(sorted(map(re.escape, scope.STATE_CODES), key=len, reverse=True))
_STATE_TOKEN = rf"(?:(?i:{_STATE_NAME})|[A-Za-z]{{2}})"
_PLACE = re.compile(
    r"\b(?:for|in|on)\s+(?P<named>[A-Za-z][A-Za-z.'’-]+(?:\s+[A-Za-z][A-Za-z.'’-]+)?)"
    rf"(?:\s+county)?(?:\s*,)?(?:\s+(?P<state>{_STATE_TOKEN}))?\b"
)
_STOP_PLACE = {
    "a", "an", "the", "our", "my", "this", "that", "these", "those", "market", "analysis",
    "buy", "box", "farm", "rank", "single", "family", "county", "state",
}
_COUNTS = {word: n for n, word in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split()
)}
_UNKNOWN_WINDOW = ("unknown", 0)
_WINDOW = re.compile(
    r"\b((?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred)[ -])?[a-z]+|\d+)"
    r"\s*[- ]\s*(days?|weeks?|months?|years?)\b",
    re.I,
)
_DATE_FIELD = re.compile(r"(?:sale|sold|close|closing|record(?:ed|ing)?).{0,12}date|date.{0,12}(?:sale|sold)", re.I)
_CONTINUE = re.compile(
    r"\b(?:the|that|those|these|this|them|it)\s+(?:list|lists|rows|results?|properties|records|ones|data|csv|file)\b"
    r"|\b(?:send|give|hand|pass|share|forward)\b[^.!?\n]{0,40}\b(?:the|that|those|them|it)\b"
    r"|\b(?:update|change|mark|set)\b[^.!?\n]{0,40}\b(?:status(?:es)?|them|those|the list)\b",
    re.I,
)
_POINTS_BACK = re.compile(
    r"\b(?:the same|same (?:rows|list|results?|data|search)|"
    r"(?:that|those|the) (?:list|lists|rows|results?|csv|file|data|ones|properties|records))\b"
    r"|\b(?:give|show|send|hand) me (?:that|those|it|them)\b"
    r"|\b(?:that|those|them|it)\s+(?:out of|as|in|into)\b",
    re.I,
)
_REUSE = re.compile(
    r"\b(?:reformat|same (?:rows|list|results?)|those rows|that list|"
    r"out of a csv|in chat|as a (?:csv|table|list)|csv|spreadsheet)\b"
    r"|\b(?:give|show|send) me (?:that|those|it|them)\b",
    re.I,
)
_NEW_WORK = re.compile(
    r"\b(?:new search|start (?:a |the )?new|another search|fresh (?:search|pull)|"
    r"show me every|find every|search for|look up)\b",
    re.I,
)
_SOURCE = re.compile(
    r"\b(sift\s*map|sold properties|records?(?: page)?|crm|account)\b",
    re.I,
)
_FILTERISH = re.compile(
    r"\b(?:vacant|absentee|condo|condos|single[- ]family|land|commercial|"
    r"in my (?:records|account)|sold)\b",
    re.I,
)
_RECALL = re.compile(
    r"\b(?:the|that|those) (?:buy box|results?|list|rows|numbers)\b"
    r"|\b(?:remind me|from earlier|from before|you (?:found|pulled|ran|showed|built))\b"
    r"|\bwhat(?:'s| was| were) (?:the |that |those )?(?:buy box|results?|list|rows|numbers)\b",
    re.I,
)
_LOOKUPISH = re.compile(
    r"\b(?:lookups?|account|crm|datasift|sift ?map|sold properties|"
    r"(?:our|my|the|any|those|these) (?:tags?|lists?|records?|sequences?)|"
    r"queries|searches|pulls?|reads?)\b",
    re.I,
)
_VAGUE_LIMIT = re.compile(
    r"^(?:it|that|this|them|those|anything|everything|any of (?:it|that|them)|the rest)$",
    re.I,
)
# A negation that introduces a request is not a refusal.
_REQUEST_FRAME = re.compile(
    r"\b(?:(?:don['’]?t|dont|do not|never) (?:forget|hesitate|fail) to|"
    r"why (?:don['’]?t|dont|do not) (?:you|we)|"
    r"(?:can['’]?t|couldn['’]?t|won['’]?t|wouldn['’]?t) (?:you|we)|"
    r"if you (?:don['’]?t|dont|do not) mind|"
    r"(?:don['’]?t|dont|do not) worry(?! about)|"
    r"no (?:problem|worries|rush|hurry))\b",
    re.I,
)
_TAKE_BACK = re.compile(
    r"(?:^|(?<=[.!?;,\n])\s*|\b(?:but|and|actually|sorry|please|oh|wait)\b[\s,]*)"
    r"(?:never ?mind|scratch that|(?:cancel|forget|skip) (?:it|that|this)|no wait)\b[.!]?",
    re.I,
)
_IMPERATIVE = _VERBS + r"|underwrite|find|analy[sz]e|screen"
_ASKING = re.compile(
    r"^(?:how|what|when|why|who|which|did|does|is|are|was|were|should|would|could|can)\b"
    r"|^do (?:you|we|i|they)\b"
    r"|^have (?:you|we|i|they|the|a|an)\b"
    r"|^has (?:anyone|anybody|the|a|an|it|this|that|you|we)\b",
    re.I,
)
_ADVICE_WRAP = re.compile(
    r"\b(?:what do you think|do you think|how do you feel|"
    r"should (?:we|i) (?:run|do|build|pull|check|get|make|create)|"
    r"would it make sense|does it make sense|"
    r"i(?:'m| am) (?:thinking|curious|wondering)|"
    r"tell me about|walk me through|"
    r"how (?:does|do) (?:a|an|the)\b|"
    r"what (?:is|are|was|were)\b)",
    re.I,
)
# Asking whether, when, or how is not an order to do the work.
_ABOUT = re.compile(
    r"\b(?:if|whether)\s+(?:i|we|you)\s+should\b"
    r"|\bshould\s+(?:i|we)\s+(?:run|do|build|pull|check|get|make|create|start)\b"
    r"|\b(?:tell me|let me know|remind me)\s+(?:if|whether|when)\b"
    r"|\bwhen\s+(?:you|we|i|they)\s+last\b"
    r"|\blast time\b.{0,40}\b(?:ran|run|did|pulled|checked|built)\b"
    r"|\b(?:explain|describe|walk me through)\s+how\s+to\b"
    r"|\bhow\s+to\s+(?:run|pull|do|build|check|get|make|create|start|rank|count)\b"
    r"|\bhow\s+(?:do|does|can|could|would|should)\s+(?:i|we|you)\b"
    r"|\bwhat(?:'s| is) the (?:best )?way to\b",
    re.I,
)
_WORK_TAIL = re.compile(
    r"\b(?:"
    r"market\s+(?:analysis|research|weather)|buy\s+box|farm\s+rank|value\s+band|"
    r"demand\s+score|unique\s+(?:buyers?|investors?)|property\s+counts?|best\s+zips?|"
    r"doors?(?:\s+to\s+deal)?|comps?|rehab|kpi|underwrit\w*|"
    r"(?:[\w'-]+\s+){1,4}(?:report|list|audit|brief|overlay|score|rank|box|analysis)"
    r")\b",
    re.I,
)
_SKIP_MOD = _STOP_PLACE | {
    "fresh", "new", "full", "quick", "last", "latest", "saved", "previous", "another", "same",
    "please", "just", "only", "months", "month", "days", "day", "weeks", "week", "years", "year",
    "sold", "properties", "property", "report", "list", "audit", "brief", "overlay", "example",
    "tag", "results", "rows", "csv", "account", "records", "past", "within", "over",
}


def _county_name(words: str) -> str:
    """The place immediately before County, ignoring window and skill words."""
    found = ""
    stop = _SKIP_MOD | {"run", "pull", "check", "for", "in", "on", "fresh", "show", "me", "every"}
    for match in re.finditer(r"\bcounty\b", words, re.I):
        tokens = re.findall(r"[A-Za-z][A-Za-z.'’-]*", words[:match.start()])
        place = []
        for token in reversed(tokens):
            if token.casefold() in stop:
                break
            place.append(token)
            if len(place) == 3:
                break
        if place:
            found = " ".join(reversed(place))
    return found


_ADDRESS = re.compile(
    r"^\d+\w*\s+[A-Za-z0-9.'’-]+(?:\s+[A-Za-z0-9.'’-]+){0,6}"
    r"(?:\s*,\s*[A-Za-z0-9 .'-]+){0,3}$"
)
_LEADING_ADDRESS = re.compile(
    r"^(\d+\w*\s+[A-Za-z0-9.'’-]+(?:\s+(?:st|street|ave|avenue|rd|road|dr|drive|ln|lane|"
    r"blvd|way|ct|court|pl|place|cir|circle|hwy|pkwy)\.?)?)",
    re.I,
)
_QUOTE_ORDER = re.compile(rf"\b(?:{_IMPERATIVE}|underwrite|find|screen)\b", re.I)


def _plain_quote(inside: str | None) -> str:
    return " ".join(str(inside or "").replace("’", "'").split())


def quoted_address(inside: str | None) -> str:
    """The street address inside a quote, without any instruction that followed it."""
    text = _plain_quote(inside).strip(" .")
    if not text:
        return ""
    if _ADDRESS.fullmatch(text) and not _QUOTE_ORDER.search(text):
        return text
    found = _LEADING_ADDRESS.match(text)
    if not found:
        return ""
    rest = text[found.end():].strip(" .,;:")
    if rest and (_QUOTE_ORDER.search(rest) or _WORK_TAIL.search(rest) or _ABOUT.search(rest)):
        return found.group(1).rstrip(".")
    return ""


def _keep_quoted(before, inside, after):
    """Keep a quoted address only when the quote is the address, not a quoted instruction."""
    kept = quoted_address(inside)
    return bool(kept) and kept.casefold() == _plain_quote(inside).strip(" .").casefold()


def said(text: str | None) -> str:
    """The operator's own words, without quoted or pasted commands."""
    raw = str(text or "")
    own = quotes.own_words(raw) or ""
    cleaned = quotes.without_examples(own, keep=_keep_quoted).strip()
    extra = []
    for inside in quotes.marked(raw):
        addr = quoted_address(inside)
        whole = _plain_quote(inside).strip(" .")
        if addr and addr.casefold() != whole.casefold() and addr.casefold() not in cleaned.casefold():
            extra.append(addr)
    return " ".join([cleaned, *extra]).strip()


def live(text: str | None) -> str:
    """Own words still in force after a take-back."""
    words = said(text)
    last = None
    for found in _TAKE_BACK.finditer(words):
        last = found
    if last:
        return words[last.end():].strip(" .,;:")
    return words


def _framed(words: str) -> str:
    return " ".join(_REQUEST_FRAME.sub(" ", words).split())


def about(text: str | None) -> bool:
    """Advice, history or how-to. A question that is the work itself is not this."""
    words = live(text)
    if not words or work_question(words):
        return False
    probe = words
    if re.match(rf"^(?:please\s+)?(?:{_IMPERATIVE})\b", words, re.I) and not words.endswith("?"):
        probe = re.split(r"[.!?]", words, maxsplit=1)[0]
    return bool(_ABOUT.search(probe) or _ADVICE_WRAP.search(probe))


def discussion(text: str | None) -> bool:
    """Advice, explanation or a question about the work. A polite order is not discussion."""
    words = live(text)
    if not words:
        return True
    if about(words):
        return True
    if polite_request(words):
        return False
    plain = _framed(words)
    if plain and plain != words and not _ADVICE_WRAP.search(words) and not _ADVICE_WRAP.search(plain):
        if re.match(rf"^(?:please\s+)?(?:{_IMPERATIVE})\b", plain, re.I):
            return False
        if re.search(rf"\b(?:{_IMPERATIVE})\b", plain, re.I) and not plain.endswith("?") and not _ASKING.search(plain):
            return False
    probe = plain or words
    ordered_later = bool(re.search(rf"[.!;]\s+(?:please\s+)?(?:{_VERBS})\b", probe, re.I))
    if (_ASKING.search(probe) or probe.endswith("?")) and not ordered_later:
        return True
    # An order plus a later aside is still an order.
    if re.match(rf"^(?:please\s+)?(?:{_VERBS})\b", probe, re.I):
        return False
    return bool(_DISCUSS.search(words) or _DISCUSS.search(probe))


def polite_request(text: str | None) -> bool:
    words = live(text)
    if not words or about(words):
        return False
    return bool(_POLITE.search(words) and re.search(rf"\b(?:{_VERBS})\b", words, re.I))


def declined(text: str | None, noun: str) -> bool:
    """This named skill was turned down. Another skill in the same message can still be asked for."""
    words = _framed(live(text))
    if not words or not noun:
        return False
    return bool(
        re.search(rf"\b{_NO}\b(?:\s+\w+){{0,8}}\s+(?:{noun})\b", words, re.I)
        or re.search(rf"\bno\s+(?:{noun})\b", words, re.I)
        or re.search(rf"\bstop\b[^.!?\n]{{0,20}}\b(?:{noun})\b", words, re.I)
    )


def execute(text: str | None, noun: str) -> bool:
    """An order to run this skill. Place names and modifiers may sit between the verb and the noun."""
    words = live(text)
    if not words or not noun or declined(words, noun):
        return False
    if discussion(words) and not polite_request(words):
        return False
    fill = r"(?:[\w'’.-]+\s+){0,6}"
    if re.search(rf"\b(?:{_VERBS})\s+(?:me\s+|us\s+)?{fill}(?:{noun})\b", words, re.I):
        return True
    if re.search(rf"\b(?:{noun})\s+(?:on|for|in)\b", words, re.I) and re.search(
            rf"\b(?:{_VERBS}|want|need|please)\b", words, re.I):
        return True
    return False


def orders(text: str | None, pattern) -> bool:
    """True when an execute pattern is an actual order, including a question that is the work itself."""
    words = live(text)
    folded = " ".join(words.replace("’", "'").casefold().split())
    if not folded or pattern is None or not (pattern.search(words) or pattern.search(folded)):
        return False
    if not discussion(words) or polite_request(words):
        return True
    return work_question(words)


def _norm_county(value: str | None) -> str:
    return re.sub(r"\s+county$", "", " ".join(str(value or "").split()), flags=re.I).casefold()


def state_code(value: str | None) -> str:
    """Resolve a spelled-out state or abbreviation through the shared registry."""
    raw = " ".join(str(value or "").replace(".", " ").split())
    if not raw:
        return ""
    up = raw.upper()
    if up in scope.STATE_NAMES:
        return up
    folded = raw.casefold()
    if folded in scope.STATE_CODES:
        return scope.STATE_CODES[folded]
    compact = folded.replace(" ", "")
    if compact in {"dc", "districtcolumbia", "districtofcolumbia"}:
        return "DC"
    for name, code in scope.STATE_CODES.items():
        if name.replace(" ", "") == compact:
            return code
    return ""


def mentioned_states(text: str | None, county: str | None = "") -> list[str]:
    """Every state named in the request, ignoring a county that shares a state name."""
    words = str(text or "")
    found: list[str] = []
    scan = words
    place = _norm_county(county)
    if place:
        scan = re.sub(rf"\b{re.escape(place)}\s+county\b", " ", scan, flags=re.I)
        # In a geographic suffix, accept natural casing without turning every "in" into Indiana.
        suffix = rf"\b{re.escape(place)}(?:\s+county\b\s*,?|\s*,)\s+({_STATE_TOKEN})\b"
        for hit in re.finditer(suffix, words, re.I):
            token = hit[1]
            if token in {"in", "or", "In", "Or"} and re.match(r"\s+\w", words[hit.end():]):
                continue
            if code := state_code(token):
                found.append(code)
    for match in re.finditer(rf"\b(?:{_STATE_NAME})\b", scan, re.I):
        if code := state_code(match.group(0)):
            found.append(code)
    for match in re.finditer(r"\b([A-Z]{2})\b", scan):
        if code := state_code(match.group(1)):
            found.append(code)
    out = []
    for code in found:
        if code not in out:
            out.append(code)
    return out


def windows(text: str | None) -> set[tuple[str, int]]:
    """Time windows named in the request, normalized so 1 year and 12 months compare."""
    found: set[tuple[str, int]] = set()
    for match in _WINDOW.finditer(live(text) or ""):
        token, unit = match[1].casefold(), match[2].casefold().rstrip("s")
        if token in {"last", "past", "previous", "prior"} and not match[2].lower().endswith("s"):
            count = 1
        elif token.isdecimal() and len(token) <= 5:
            count = int(token)
        else:
            count = _COUNTS.get(token, 0)
        if not count:
            # A window we cannot resolve is not permission to repeat the previous search.
            return {_UNKNOWN_WINDOW}
        if unit == "year":
            found.add(("month", count * 12))
        else:
            found.add((unit, count))
    return found


def _mentioned_county(text: str | None, county: str | None) -> bool:
    name = _norm_county(county)
    return bool(name) and re.search(rf"\b{re.escape(name)}(?:\s+county)?\b", str(text or ""), re.I) is not None


def named_place(text: str | None) -> dict:
    """The complete market the operator named: county or city, plus state when they said it."""
    words = live(text)
    found = {}
    skip = _SKIP_MOD | {"run", "pull", "check", "for", "in", "on", "fresh"}
    if county := _county_name(words):
        found["county"] = county
        if state := re.search(rf"\bcounty\b(?:\s*,)?\s+({_STATE_TOKEN})\b", words, re.I):
            token = state[1]
            if (len(token) != 2 or token.isupper()) and (code := state_code(token)):
                found["state"] = code
    for match in _PLACE.finditer(words):
        named = (match["named"] or "").strip()
        bits = named.split()
        if bits and state_code(bits[-1]) and len(bits[-1]) == 2 and bits[-1].isupper() and not match["state"]:
            found.setdefault("state", state_code(bits[-1]))
            named = " ".join(bits[:-1])
            bits = named.split()
        head = bits[0].casefold() if bits else ""
        if named and head not in skip and named.casefold() not in skip:
            found.setdefault("county", named)
        state = (match["state"] or "").strip()
        if state and (len(state) != 2 or state.isupper()) and (code := state_code(state)):
            found["state"] = code
    if not found.get("county"):
        body = re.sub(
            rf"^(?:please\s+)?(?:(?:can|could|would|will)\s+you\s+)?(?:{_VERBS})\s+"
            rf"(?:me\s+|us\s+)?(?:(?:the|a|an|our|my)\s+)?(?:(?:fresh|new|full|quick)\s+)?",
            "", words, flags=re.I,
        ).strip()
        specific = re.match(
            r"^(?:market\s+(?:analysis|research|weather)|buy\s+box|farm\s+rank|value\s+band|"
            r"demand\s+score|unique\s+(?:buyers?|investors?)|property\s+counts?|best\s+zips?|"
            r"doors?(?:\s+to\s+deal)?|comps?|rehab|kpi|underwrit\w*)\b",
            body, re.I,
        )
        named = ""
        if not specific:
            if hit := re.search(
                r"\b(?:market\s+(?:analysis|research|weather)|buy\s+box|farm\s+rank|value\s+band|"
                r"demand\s+score|unique\s+(?:buyers?|investors?)|property\s+counts?|best\s+zips?)\b",
                body, re.I,
            ):
                named = body[:hit.start()].strip()
            elif hit := re.search(
                r"^(?P<place>.+?)\s+(?P<skill>(?:[\w'-]+\s+){1,3}(?:report|list|audit|brief|overlay))$",
                body, re.I,
            ):
                named = hit["place"].strip()
        named = re.sub(r"\s+county$", "", named, flags=re.I).strip(" ,")
        if (named and named.casefold() not in skip and not re.search(r"\b(?:for|in|on)\b", named, re.I)
                and (named[0].isupper() or " " in named or specific or re.search(
                    r"\b(?:market\s+(?:analysis|research|weather)|buy\s+box|farm\s+rank|value\s+band)\b",
                    body, re.I))):
            found["county"] = named
    if found.get("county"):
        found["county"] = re.sub(r"\s+county$", "", found["county"], flags=re.I)
    states = mentioned_states(words, found.get("county") or "")
    if len(states) > 1:
        found["ambiguous"] = True
        found.pop("state", None)
    elif len(states) == 1:
        found["state"] = states[0]
    elif found.get("state"):
        found["state"] = state_code(found["state"]) or found["state"]
    county = found.get("county") or ""
    if (county and state_code(county)
            and not re.search(rf"\b{re.escape(county)}\s+county\b", words, re.I)):
        found["ambiguous"] = True
    return found


def place_mismatch(text: str | None, args: dict | None) -> bool:
    """True when the tool is pointed at a different market than the one they named."""
    words = live(text)
    named = named_place(words)
    args = args or {}
    query = args.get("query") if isinstance(args.get("query"), dict) else {}
    given = str(args.get("county") or args.get("city") or query.get("county") or query.get("city") or "").strip()
    state = str(args.get("state") or query.get("state") or "").strip()
    market = bool(given or state)
    if named.get("ambiguous") and market:
        return True
    if named.get("county") and given and _norm_county(named["county"]) != _norm_county(given):
        return True
    want, got = state_code(named.get("state")), state_code(state)
    if want and state and (not got or want != got):
        return True
    if want and given and not state:
        return True
    if given and (named.get("county") or named.get("state")) and not _mentioned_county(words, given):
        return True
    return False


def _marks(pattern, text: str | None) -> set[str]:
    marks = set()
    for found in pattern.finditer(str(text or "")):
        value = found.group(1) if found.lastindex else found.group(0)
        marks.add(re.sub(r"\s+", "", value.casefold()))
    return marks


def same_scope(text: str | None, original: str | None = "") -> bool:
    """Saved rows stay usable only while market, source, filters and time windows still match."""
    if not original:
        return True
    words, prior = live(text), live(original)
    here, there = named_place(words), named_place(prior)
    if here.get("ambiguous") or there.get("ambiguous"):
        return False
    if here.get("county") and there.get("county") and _norm_county(here["county"]) != _norm_county(there["county"]):
        return False
    if here.get("state") and there.get("state") and state_code(here["state"]) != state_code(there["state"]):
        return False
    sources, old = _marks(_SOURCE, words), _marks(_SOURCE, prior)
    if sources and old and sources != old:
        return False
    filters, before = _marks(_FILTERISH, words), _marks(_FILTERISH, prior)
    if filters and filters != before:
        return False
    asked, had = windows(words), windows(prior)
    if _UNKNOWN_WINDOW in asked or (asked and asked != had):
        return False
    return True


def _query(table: dict | None) -> dict:
    scope_ = dict((table or {}).get("scope") or {})
    query = scope_.get("query")
    if isinstance(query, dict):
        scope_.update(query)
    return scope_


def dataset_windows(table: dict | None) -> set[tuple[str, int]]:
    query = _query(table)
    found: set[tuple[str, int]] = set()
    for key in ("sold_within_months", "last_months"):
        if type(query.get(key)) is int:
            found.add(("month", query[key]))
    months = query.get("months")
    if type(months) is int:
        found.add(("month", months))
    elif isinstance(months, list) and months and not found:
        found.add(("month", len(months)))
    return found


def _table(tables, name):
    rows = list(tables or [])
    by_id = [t for t in rows if t.get("id") == name]
    if len(by_id) == 1:
        return by_id[0]
    matches = [t for t in rows if t.get("source") == name]
    return matches[0] if len(matches) == 1 else None


def _narrower(asked: set[tuple[str, int]], held: set[tuple[str, int]]) -> bool:
    if len(asked) != 1 or len(held) != 1:
        return False
    (unit, want), (had_unit, have) = next(iter(asked)), next(iter(held))
    return unit == had_unit and want < have


def _where_proves_window(table: dict | None, where: dict | None) -> bool:
    rows = (table or {}).get("rows") or []
    if not rows or not where:
        return False
    fields = [key for key in where if _DATE_FIELD.search(str(key))]
    if not fields:
        return False
    return all(any(row.get(field) not in (None, "", []) for row in rows) for field in fields)


def covers(text: str | None, table: dict | None, where: dict | None = None) -> bool:
    """Whether this saved dataset can answer the requested market, window and filters."""
    if not table:
        return False
    words = live(text)
    query = _query(table)
    named = named_place(words)
    if named.get("ambiguous"):
        return False
    if named.get("county") and query.get("county") and _norm_county(named["county"]) != _norm_county(query.get("county")):
        return False
    if named.get("state") and query.get("state") and state_code(named["state"]) != state_code(query.get("state")):
        return False
    asked, held = windows(words), dataset_windows(table)
    if _UNKNOWN_WINDOW in asked:
        return False
    if asked:
        if held and asked == held:
            pass
        elif held and _narrower(asked, held) and _where_proves_window(table, where):
            pass
        else:
            return False
    blob = json_blob(query)
    proof = json_blob(where or {})
    for mark in _marks(_FILTERISH, words):
        if mark in {"sold"} and ("sold" in blob or "month" in blob):
            continue
        if mark in {"inmyaccount", "inmyrecords"} and ("inmyaccount" in blob or "inmyrecords" in blob
                                                       or "in_my_account" in blob or "in_my_records" in blob):
            continue
        if mark not in blob and mark not in proof:
            return False
    return True


def json_blob(value) -> str:
    if isinstance(value, dict):
        return "".join(json_blob(k) + json_blob(v) for k, v in value.items())
    if isinstance(value, (list, tuple, set)):
        return "".join(json_blob(v) for v in value)
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


def saved_covers(text: str | None, tables, spec: dict | None, original: str | None = "") -> bool:
    """Reuse is allowed for the same query, or a narrower one the saved rows can still prove."""
    spec = spec or {}
    words, prior = live(text), live(original)
    asked = prior if prior and same_scope(words, prior) and not windows(words) else words
    table = _table(tables, spec.get("dataset"))
    if table is None:
        return True
    return covers(asked, table, spec.get("where") if isinstance(spec.get("where"), dict) else {})


def continues(text: str | None, original: str | None = "") -> bool:
    """A follow-up on work already under way, not a new independent request."""
    words = live(text)
    if not words or discussion(words):
        return False
    if _NEW_WORK.search(words) and not _POINTS_BACK.search(words):
        return False
    if original and not same_scope(words, original):
        return False
    return bool(_POINTS_BACK.search(words) or _CONTINUE.search(words))


def reuses_saved(text: str | None, original: str | None = "") -> bool:
    """Reuse saved rows only when they pointed back and the requested scope still matches."""
    words = live(text)
    if not words or discussion(words):
        return False
    if _NEW_WORK.search(words) and not _POINTS_BACK.search(words):
        return False
    if not _POINTS_BACK.search(words):
        return False
    if original and not same_scope(words, original):
        return False
    return bool(_REUSE.search(words))


def recalls(text: str | None) -> bool:
    words = live(text)
    return bool(words and _RECALL.search(words) and not execute_any(words))


def work_question(text: str | None) -> bool:
    """A question that is the work itself, not advice about whether to do it."""
    words = live(text)
    if not words or _ADVICE_WRAP.search(words) or _ABOUT.search(words):
        return False
    if re.search(r"\b(?:what if|what would|how would|could we)\b", words, re.I):
        return False
    if re.match(r"^(?:what(?:'s| is| are| was| were)|how (?:does|do) (?:a|an|the))\b", words, re.I):
        return False
    return bool((_ASKING.search(words) or words.endswith("?"))
                and re.match(r"^(?:where|how|what|which)\b", words, re.I))


def execute_any(text: str | None) -> bool:
    words = live(text)
    if not words:
        return False
    for part in re.split(r"[.!?;]|\b(?:but|and then)\b", words):
        clause = part.strip(" ,")
        if not clause or discussion(clause):
            continue
        if re.match(rf"^(?:please\s+)?(?:{_NO})\b", clause, re.I) and not _REQUEST_FRAME.search(clause):
            continue
        if (re.match(rf"^(?:please\s+)?(?:{_IMPERATIVE})\b", clause, re.I)
                or polite_request(clause) or _REQUEST_FRAME.search(clause)):
            return True
    return False


def skill_only_limit(what: str | None) -> bool:
    """Declining a named piece of work is not a lookup prohibition."""
    phrase = " ".join(str(what or "").split())
    if not phrase or _LOOKUPISH.search(phrase):
        return False
    core = " ".join(re.sub(r"\b(?:the|a|an|my|our|your|this|that)\b", " ", phrase, flags=re.I).split())
    return bool(core) and not _VAGUE_LIMIT.fullmatch(core)


def waiting_choice(text: str | None) -> bool:
    words = live(text)
    return bool(re.search(
        r"\b(?:i['’]?ll|ill|i will|we['’]?ll|we will|let me|then i)\s+(?:then\s+)?(?:choose|pick|select|decide)\b"
        r"|\b(?:choose|pick|select)\b[^.!?\n]{0,40}\b(?:which|later|myself)\b",
        words, re.I,
    ))
