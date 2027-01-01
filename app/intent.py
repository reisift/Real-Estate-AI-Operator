"""What the operator asked for, in their own words.

Quotes, questions, declined skills, mixed instructions and follow-ups are read here so recognition,
spend, handoff and reuse cannot disagree. Permissions, identity and evidence stay in the runtime.
"""
from __future__ import annotations

import re

from . import quotes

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
_PLACE = re.compile(
    r"\b(?:for|in|on)\s+(?P<named>[A-Za-z][A-Za-z.'’-]+(?:\s+[A-Za-z][A-Za-z.'’-]+)?)"
    r"(?:\s+county)?(?:\s*,)?(?:\s+(?P<state>[A-Za-z]{2}))?\b"
)
_STOP_PLACE = {
    "a", "an", "the", "our", "my", "this", "that", "these", "those", "market", "analysis",
    "buy", "box", "farm", "rank", "single", "family", "county", "state",
}
_STATES = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga", "hi", "ia", "id", "il", "in", "ks",
    "ky", "la", "ma", "md", "me", "mi", "mn", "mo", "ms", "mt", "nc", "nd", "ne", "nh", "nj", "nm",
    "nv", "ny", "oh", "ok", "or", "pa", "ri", "sc", "sd", "tn", "tx", "ut", "va", "vt", "wa", "wi",
    "wv", "wy", "dc",
}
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
    "please", "just", "only",
}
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


def _mentioned_county(text: str | None, county: str | None) -> bool:
    name = _norm_county(county)
    return bool(name) and re.search(rf"\b{re.escape(name)}(?:\s+county)?\b", str(text or ""), re.I) is not None


def named_place(text: str | None) -> dict:
    """The complete market the operator named: county or city, plus state when they said it."""
    words = live(text)
    found = {}
    skip = _SKIP_MOD | {"run", "pull", "check", "for", "in", "on", "fresh"}
    if match := re.search(r"\b((?:[A-Za-z][A-Za-z.'’-]+\s+){0,2}[A-Za-z][A-Za-z.'’-]+)\s+county\b", words, re.I):
        parts = [p for p in match[1].split() if p.casefold() not in skip]
        if parts:
            found["county"] = " ".join(parts[-3:])
        if state := re.search(r"\bcounty\b(?:\s*,)?\s+([A-Za-z]{2})\b", words[match.start():], re.I):
            if state[1].casefold() in _STATES:
                found["state"] = state[1].upper()
    for match in _PLACE.finditer(words):
        named = (match["named"] or "").strip()
        bits = named.split()
        if bits and bits[-1].casefold() in _STATES and not match["state"]:
            found.setdefault("state", bits[-1].upper())
            named = " ".join(bits[:-1])
            bits = named.split()
        head = bits[0].casefold() if bits else ""
        if named and head not in skip and named.casefold() not in skip:
            found.setdefault("county", named)
        state = (match["state"] or "").strip()
        if state and state.casefold() in _STATES:
            found["state"] = state.upper()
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
    if match := re.search(r"\b([A-Z]{2})\b", words):
        if match[1].casefold() in _STATES:
            found.setdefault("state", match[1])
    if found.get("county"):
        found["county"] = re.sub(r"\s+county$", "", found["county"], flags=re.I)
    return found


def place_mismatch(text: str | None, args: dict | None) -> bool:
    """True when the tool is pointed at a different market than the one they named."""
    words = live(text)
    named = named_place(words)
    args = args or {}
    given = str(args.get("county") or args.get("city") or "").strip()
    state = str(args.get("state") or "").strip()
    if named.get("county") and given and _norm_county(named["county"]) != _norm_county(given):
        return True
    if named.get("state") and state and named["state"].casefold() != state.casefold():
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
    """Saved rows stay usable only while market, source and named filters still match."""
    if not original:
        return True
    words, prior = live(text), live(original)
    here, there = named_place(words), named_place(prior)
    for key in ("county", "state"):
        if here.get(key) and there.get(key) and here[key].casefold() != there[key].casefold():
            return False
    sources, old = _marks(_SOURCE, words), _marks(_SOURCE, prior)
    if sources and old and sources != old:
        return False
    filters, before = _marks(_FILTERISH, words), _marks(_FILTERISH, prior)
    if filters and before and filters != before:
        return False
    return True


def continues(text: str | None, original: str | None = "") -> bool:
    """A follow-up on work already under way, not a new independent request."""
    words = live(text)
    if not words or discussion(words):
        return False
    if _NEW_WORK.search(words) and not _POINTS_BACK.search(words):
        return False
    if original and named_place(words) and not same_scope(words, original):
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
