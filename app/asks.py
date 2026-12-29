"""What the operator asked for, turned down and limited, from their own words.

The first check, the queued job and the worker all read a request through here, so they can't disagree. A request, its
address and its permissions count only when they're the operator's: not inside a quote or quotation marks (app/quotes.py),
and not in something they said not to do. Limits work the other way and count wherever they are."""
from __future__ import annotations

import re

from . import quotes, usage

_CUT = "\n\0\n"
# Has a "no" in it, but isn't one.
_SOFT = re.compile(
    r"\b(?:(?:don't|do not|never) (?:forget|hesitate|fail) to|(?:why don't|can't|couldn't|won't|wouldn't) (?:you|we)|if you don't mind"
    r"|(?:don't|do not) worry(?! about)|not (?:only|a problem)|no (?:problem|worries|rush|hurry)|no later than)\b", re.I)
_NO = re.compile(
    r"\b(?:\w+n't|dont|cant|wont|shouldnt|cannot|not|never|no|nothing|none|neither|nor|without|unless|except|skip|avoid|stop|cancel"
    r"|forget|leave (?:out|off)|hold off|refrain|instead of|rather than)\b", re.I)
# Nothing has been turned down yet: "do not, under any circumstances, ..." runs on past its commas.
_EMPTY = re.compile(
    r"(?:\W|\b(?:i|you|we|us|me|to|want|need|have|do|this|that|it|anything|please|ever|again|yet|now|at all|under (?:any|no) circumstances)\b)*", re.I)
# "12 Oak St. in Tampa" is one sentence.
_STOP = re.compile(r"[!?;\n\0]|\.(?=\s*$|\s+[^a-z\s])|(?<!\b[Ss]t)(?<!\b[Rr]d)(?<!\b[Dd]r)(?<!\b[Ll]n)(?<!\b[Cc]t)(?<!\b[Pp]l)(?<!\b[Aa]ve)(?<!\b[Bb]lvd)\.(?=\s)")
_SENTENCE = re.compile(r"[!?;\n\0]|\.(?=\s|$)")
_TURN = re.compile(r"\b(?:but|however)\b|,|\s[-–—]+\s|—|\bjust\b", re.I)
# A whole clause that takes back what came before it.
_NEVER_MIND = re.compile(
    r"(?:^|[.!?;,\n\0—–]|\b(?=but\b|actually\b|no wait\b))\s*(?:(?:but|and|or|actually|sorry|please|no|oh|hey|on second thought|you know what)\b[\s,]*)*"
    r"(?:no|nope|nah|not|don't|dont|do not|not (?:yet|now)|no wait|wait|stop|hold (?:on|off)|never ?mind|scratch that"
    r"|(?:cancel|forget|skip) (?:it|that|this|about it))\s*(?=[.!?;,\n\0—–]|$)", re.I)

_ORDER = (r"\b(?:run|rerun|do|redo|pull|get|give|need|want|make|start|build|create|show|send|let me see|finish|check|put together|work up"
          r"|(?:would|'d) like|go ahead|please)\b")
_MENTIONED = re.compile(  # "The underwrite for 12 Oak St was wrong" talks about one.
    r"\b(?:the|that|this|my|our|your|his|her|their|last|previous|old|earlier)(?: [\w-]+){0,2}\s+$")
_ASKED_ABOUT = re.compile(  # "Did you underwrite 12 Oak St?", "I'll underwrite it myself"
    r"\s*(?:(?:hey|so|and|what|when|how|why|where|who|which)\b[\s,]*)*(?:(?:did|was|were) \w+|(?:has|have|had) (?:you|we|they|he|she|i|it))\b"
    r"|.*\b(?:i'll|we'll|(?:i|we) (?:will|can|could)|(?:i'm|i am|we're|we are) going to)(?: just| also)? $")
_DOES_IT = re.compile(r"(?:underwrite|find|analyze) (?:me )?(?:it|this|that|these|those|the|some|cash|buyers?|\d)")

_FILED = r"(?:post(?:s|ed|ing)?|publish\w*|tag|upload\w*|pdf|board|record|writ\w*|save)"
_WRITE = (r"(?:post(?:s|ed|ing)?|publish\w*|upload\w*|shar(?:e|ed|ing)|send|sent|sending|tag(?:s|ged|ging)?|pdfs?|board|records?"
          r"|writ\w*|sav(?:e|ed|ing)|notes?|attach\w*)")
_PAID = r"(?:spend\w*|usage|credits?|paid|charg\w*)"
_SPEND = r"(?:spend(?:s|ing)?(?! \$?\d)|usage|credits|paid (?:opens?|pulls?|reads?|data|details?|usage|anything))"
_KEEP_BACK = re.compile(
    r"\b(?:preview|dry run|just show|only show|show me first|read[- ]only|off the record|(?:keep|kept) (?:it|this|that) (?:private|between us)"
    r"|(?:for )?my eyes only|privately|(?:off|out of) (?:of )?(?:the |my |our )?(?:board|record|crm|datasift)"
    r"|leave (?:the |my |our )?(?:board|record|crm|datasift) (?:alone|untouched|as is))\b")
_FREE_ONLY = re.compile(r"\bfree (?:records?|opens?|reads?|data) only\b|\b(?:for free|free only|at no cost|if it's free)\b")
_POST_WORD = re.compile(r"\b(?:post(?:s|ed|ing)?|publish\w*|upload\w*)\b(?!-)")
_POST_ORDER = re.compile(
    r"(?:(?:^|[.,;:!?\n\0])\s*|\b(?:and|then|also|please|you|(?:want|need|remember|like|sure|you) to)\s+)(?:post|publish|upload)\b"
    r"|\bposting (?:it |that )?(?:is|'s) (?:fine|ok|okay|good|approved)\b|\b(?:ok|okay|fine|approved) to post\b")
_ON_POST_RD = re.compile(  # A street name, not the board.
    r"\b(\d+\w*(?: \w+)?) post\b(?= (?:\w+ )?(?:rd|road|st|street|ave|avenue|dr|drive|ln|lane|ct|court|way|blvd|cir|circle|pl|place|trl|trail|pkwy|hwy)\b)", re.I)
_LATER = re.compile(r"\b(?:later|tomorrow|until|unless|if|(?:after|once|when|before) (?:i|we)|wait|maybe|might|should)\b")
_USE_WORD = re.compile(r"\b(?:usage|credits)\b")
_USE_OK = re.compile(r"\b(?:approve|approved|authorize|authorized|use|spend|ok|okay|fine|go ahead|yes)\b")


def _straight(text: str | None) -> str:
    return str(text or "").replace("’", "'").replace("‘", "'")


def _fold(text: str) -> str:
    return re.sub(r"[^\S\n]+", " ", text.casefold())


def _refusals(text: str) -> list[tuple[int, int]]:
    """Each stretch they turned down: from the "no" to the end of its sentence, or to where the sentence turns."""
    found, at = [], 0
    while no := _NO.search(text, at):
        stop = _STOP.search(text, no.end())
        end = stop.start() if stop else len(text)
        for turn in _TURN.finditer(text, no.end(), end):
            word = turn[0].casefold()
            nothing_yet = _EMPTY.fullmatch(text, no.end(), turn.start()) is not None
            if word in ("but", "however"):
                end = turn.start()
                break
            if no[0].casefold() == "no" and nothing_yet:
                end = turn.start()  # "No, underwrite 14 Elm St."
                break
            if nothing_yet or word != "just" and re.search(r"\b(?:or|nor)\b", text[turn.end():end], re.I):
                continue  # "Do not, ever, ..." and "don't run, post or save it" haven't turned yet.
            end = turn.start()
            break
        found.append((no.start(), end))
        at = max(end, no.end())
    return found


def _soften(text: str) -> str:
    return _SOFT.sub(lambda found: " " * len(found[0]), text)


def _affirmed(text: str) -> str:
    """The same without what they turned down, or anything before a "never mind". "Without" marks each gap."""
    text = _soften(text)
    for taken_back in _NEVER_MIND.finditer(text):
        if re.search(r"\w", text[:taken_back.start()]):
            text = re.sub(r"[^\n\0]", " ", text[:taken_back.end()]) + text[taken_back.end():]
    out, at = [], 0
    for start, end in _refusals(text):
        out += [text[at:start], " without . "]
        at = end
    return "".join([*out, text[at:]])


def said(text: str | None, keep=None) -> list[str]:
    """What they asked for themselves, split wherever a quote interrupted. A request or an address has to be whole in one."""
    whole = _CUT.join(quotes.without_examples(_straight(piece), keep) for piece in quotes.pieces(text))
    return [part.strip() for part in _affirmed(whole).split("\0") if part.strip()]


def _requests(part: str, pattern: re.Pattern) -> bool:
    part = _fold(part)
    for found in pattern.finditer(part):
        before = re.split(r"[!?;,:\n]|\.(?=\s)", part[:found.start()])[-1]
        about = re.match(r"underwritten\b", found[0]) or _ASKED_ABOUT.match(before)
        doing = _DOES_IT.match(part, found.start()) and not re.search(r"\b(?:the|that|this|my|our|your|his|her|their) $", before)
        ordered = doing or not _MENTIONED.search(before) or re.search(_ORDER, before) or re.match(r"[^.!?;\n]*\bplease\b", part[found.end():])
        if not about and ordered:
            return True
    return False


def wants(text: str | None, pattern: re.Pattern) -> bool:
    """They asked for this work. Turning it down, talking about it or quoting it isn't asking."""
    def keep(before: str, inside: str, after: str) -> bool:  # Run the "market analysis" for Wake.
        return pattern.fullmatch(_fold(inside.strip())) is not None and re.search(rf"{_ORDER}(?: \w+){{0,2}}\s*$", before, re.I) is not None

    return any(_requests(part, pattern) for part in said(text, keep))


def allows(text: str | None, pattern: re.Pattern) -> bool:
    """They gave this permission themselves. Nothing in quotation marks can."""
    return any(pattern.search(_fold(part)) for part in said(text))


def named(before: str, inside: str, after: str) -> bool:
    """A few marked words that tell nobody to do anything: Pull the record on "12 Oak St"."""
    return len(inside.split()) <= 6 and not re.search(_ORDER, _fold(inside))


def subjects(text: str | None, pattern: re.Pattern, acts: tuple | list) -> list[str]:
    """Where to look for the address or place they mean. Underwrite "12 Oak St" names one. An example that asks for
    something, or sits in another sentence, doesn't."""
    def keep(before: str, inside: str, after: str) -> bool:
        around = _SENTENCE.split(before)[-1] + " " + _SENTENCE.split(after)[0]
        return not any(act.search(_fold(inside)) for act in (pattern, *acts)) and pattern.search(_fold(around)) is not None

    return said(text, keep)


def aside(text: str | None, pattern: re.Pattern, acts: tuple | list) -> str:
    """Everything they only quoted or turned down."""
    kept = "\n".join(subjects(text, pattern, acts))
    marked = [inside for piece in quotes.pieces(text) for inside in quotes.marked(piece) if _straight(inside) not in kept]
    own = _soften(_straight("\n".join(quotes.pieces(text))))
    return "\n".join([*quotes.cited(text), *marked, *(own[start:end] for start, end in _refusals(own))])


def _turned_down(text: str | None, words: str, nearby: str) -> bool:
    """A "no" about this, wherever it is: a quoted one may still be meant."""
    text = _soften(_straight(text))
    spans, text = _refusals(text), text.casefold()
    near = re.compile(rf"\b(?:don't|dont|do not|no|without|never|skip|avoid)\b[^.!?;]{{0,40}}\b{nearby}\b")
    return near.search(" ".join(text.split())) is not None or any(re.search(rf"\b{words}\b", text[a:b]) for a, b in spans)


def spending(text: str | None) -> str:
    """"no" when they held spending back, "ask" when they brought it up without saying yes, else ""."""
    folded = " ".join(_straight(text).casefold().split())
    if _turned_down(text, _SPEND, _PAID) or _FREE_ONLY.search(folded) or usage.refuses(folded):
        return "no"
    unclear = any(_USE_WORD.search(line) and not _USE_OK.search(line) or _USE_WORD.search(line) and asks
                  for part in said(text) for line, asks in _lines(part))
    return "ask" if unclear else ""


def posting(text: str | None, address: str = "") -> str:
    """"no" when they held the post back, "ask" when they brought it up without telling us to, else ""."""
    text = _straight(text)
    for name in {address, address.split(",")[0]} - {""}:  # 12 Post Oak Rd isn't about posting.
        text = re.sub(re.escape(name.strip()), " here ", text, flags=re.I)
    text = _ON_POST_RD.sub(r"\1", text)
    if _turned_down(text, _WRITE, _FILED) or _KEEP_BACK.search(" ".join(text.casefold().split())):
        return "no"
    for part in said(text):
        for line, asks in _lines(part):
            words = _POST_WORD.findall(line) or re.findall(r"\bboard\b", line)
            if words and (len(_POST_ORDER.findall(line)) < len(words) or _LATER.search(line) or asks and _POST_ORDER.match(line)):
                return "ask"
    return ""


def _lines(part: str) -> list[tuple[str, bool]]:
    """Each sentence, and whether it's a question."""
    part, out, at = _fold(part), [], 0
    for stop in _SENTENCE.finditer(part):
        out.append((part[at:stop.start()].strip(), stop[0] == "?"))
        at = stop.end()
    return [*out, (part[at:].strip(), False)]
