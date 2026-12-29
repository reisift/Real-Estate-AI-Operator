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
_FREE_ONLY = re.compile(
    r"\bfree (?:records?|opens?|reads?|data|stuff|part|only)(?: only)?\b(?<=only)|\b(?:for free|at no (?:cost|charge)|free of charge)\b"
    r"|\b(?:if|when|while|as long as|so long as|provided|assuming|unless)(?: that)?(?: (?:it|that|this|they)(?:'s|'re| is| are| stays?)?(?: not| isn't)?)?"
    r"(?: all| completely| totally)? free\b(?! and clear| of (?:liens?|debt))"
    r"|\b(?:only|just|stick (?:to|with)|keep (?:it|this)(?: to)?) (?:(?!you|i\b|we\b)\w+ ){0,3}free\b(?! and clear| of (?:liens?|debt))"
    r"|\b(?:if|as long as|so long as|provided)\b[^.!?;,]{0,20}\b(?:(?:doesn't|does not|don't|won't|will not|isn't going to) (?:cost|charge)|costs? (?:me |us )?(?:nothing|zero|\$?0\b)|no (?:cost|charge))")
_POST_WORD = re.compile(r"\b(?:post(?:s|ed|ing)?|publish\w*|upload\w*)\b(?!-)")
_POST_ORDER = re.compile(
    r"(?:(?:^|[.,;:!?\n\0])\s*|\b(?:and|then|also|please|you|(?:want|need|remember|like|sure|you) to)\s+)(?:post|publish|upload)\b"
    r"|\bposting (?:it |that )?(?:is|'s) (?:fine|ok|okay|good|approved)\b|\b(?:ok|okay|fine|approved) to post\b")
_ON_POST_RD = re.compile(  # A street name, not the board.
    r"\b(\d+\w*(?: \w+)?) post\b(?= (?:\w+ )?(?:rd|road|st|street|ave|avenue|dr|drive|ln|lane|ct|court|way|blvd|cir|circle|pl|place|trl|trail|pkwy|hwy)\b)", re.I)
_LATER = re.compile(r"\b(?:later|tomorrow|until|unless|if|(?:after|once|when|before) (?:i|we)|wait|maybe|might|should)\b")
_NO_CHANGES = re.compile(  # The numbers can change. Their account can't.
    r"\b(?:no|zero|without|(?:don't|dont|do not|never|not) (?:\w+ )?mak(?:e|ing)|without making) (?:any |other |more )*(?:\w+ )?(?:changes?|edits?|updates?|modifications?|writes?)\b"
    r"(?! (?:to|in|on) (?:the |my |our )?(?:\w+ )?(?:arv|price|prices|numbers?|offer|comps?|estimate|budget|scope|rehab|repairs?|math)\b)"
    r"|\b(?:don't|dont|do not|never|not|without) (?:\w+ )?(?:touch|chang|modif|updat|alter|edit|add|log)(?:e|y|ing|ying)?\b[^.!?;,]{0,25}"
    r"\b(?:anything|datasift|sift|crm|account|cards?|file)\b"
    r"|\bnothing (?:\w+ ){0,3}(?:changed|saved|written|added|updated|touched)\b|\bkeep (?:the |my |our )?(?:datasift|crm|account) (?:as is|the same|unchanged)\b")
_USE_WORD = re.compile(r"\b(?:usage|credits)\b")
_USE_OK = re.compile(r"\b(?:approve|approved|authorize|authorized|use|spend|ok|okay|fine|go ahead|yes)\b")

# What's still waiting on their go-ahead. Three things say so: who decides (them), a word that puts that first
# ("before", "until", "first"), and what it holds back.
_OK = (r"(?:\w+ )?(?:ok|okay|approval|permission|go-?ahead|sign-?off|say-?so|confirmation|consent|blessing|authorization"
       r"|green light|thumbs up|yes)\b")
_DECIDE = (r"(?:approv\w*|confirm\w*|ok(?:ay)?(?:ed|'d)?|authoriz\w*|sign(?:ed)? off|agree\w*|green-?light\w*"
           r"|(?:say|said) (?:so|yes|go|ok|okay|when|it's)|clear(?:ed)? (?:it|this|that)|(?:give|gave|given|tell|told|let) you)\b")
_START_OF = r"(?:^|[,;:]\s*|\b(?:and|but|please|just|then|also|always|should|must|you|(?:you|need) to) )"
_CHECK = r"(?:check(?: in| back)?|confirm|clear (?:it|this|that)|run (?:it|this|that)|verify|talk) (?:with|by|past|to) (?:me|us)\b"
_GATE = re.compile(
    rf"\b(?:ask|tell|show|send|give|warn|alert|notify|ping|text|message|consult) (?:me|us)\b|\blet (?:me|us)\b|\b{_CHECK}"
    rf"|\b(?:my|our) {_OK}|\b(?:for|get|have|need) (?:an? |the )?{_OK}"
    r"|\b(?:i|we)(?:'d| would)? (?:want|need|have|like|get|must|should) (?:to )?(?:\w+ )?(?:approve|confirm|ok|okay|see|review|sign off|check|decide|authorize|know|look|read|hear)\b"
    rf"|{_START_OF}(?:ask|check|confirm|check in|double-?check)(?= (?:first|before|again)\b|\s*(?:[,;]|$))"
    rf"|{_START_OF}(?:wait|stop|pause|hold(?: off| on| up)?)(?= (?:before|until|till)\b|\s*(?:[,;]|$))")
_NOT_NEEDED = re.compile(  # "No need to ask me before you post"
    r"(?:\bno (?:need|reason)|n't|\b(?:dont|do not|not|never|without|stop|quit|instead of))(?: (?:to|have|need|needing|bother|you|always|keep|ever|even|that|feel|like|please))* $")
_BEFORE = re.compile(
    r"\b(?:before|prior to)\s+(?:(?:you|u|ya)\b|(?:we|it|they|that|this)(?:'s|'re)? (?:is|are|gets?|goes|go|spend|post|run|start|proceed|pay|use)\b"
    r"|(?:the |any )?(?:spend|post|run|start|usage|credits|upload|charges?|cost|changes?|write)\b"
    r"|(?!closing|listing|selling|buying|morning|evening|meeting|building|spring|leaving|moving)(?:\w+ly )?\w+ing\b)(?P<held>[^,;]*)")
_FIRST = re.compile(
    rf"(?:\b(?:ask (?:me|us)|{_CHECK})|{_START_OF}(?:ask|check|confirm)|\blet (?:me|us) know)(?P<held>(?: (?:about|if|whether|for|on|to)\b[^,;]{{0,50}})?) first\b(?P<more>(?: (?:about|if|whether|for|on)\b[^,;]*)?)"
    rf"|(?:^|[,;:]\s*|\b(?:and|but|please) )first,? (?:please )?(?:ask (?:me|us)|{_CHECK}|get (?:my|our) {_OK})")
_LOOK = re.compile(  # Seeing it first holds the post. They can't see it until it's done.
    r"\b(?:let me|(?:i|we)(?:'d| would)? (?:want|need|have|like) to) (?:\w+ )?(?:see|review|look|read|check)\b(?P<held>[^,;]*) first\b")
_APPROVE = re.compile(
    r"\b(?:let me|(?:i|we)(?:'ll| will| must|(?:'d| would)? (?:want|need|have|like) to)) (?:\w+ )?(?:approve|authorize|sign off|ok|okay|green-?light)\b(?P<held>[^,;]*)")
_WHEN = re.compile(
    rf"\b(?:after|once|when|whenever|if|as soon as|until|till|til|unless) (?:i|we)(?:'(?:ve|ll|d|m))?(?: (?:have|had|can|could|will|get to|do|first|\w+ly))* {_DECIDE}"
    r"|\b(?:until|till|til) (?:i|we)\b|\bunless (?:i|we)(?:'ve)? (?:\w+ )?(?:ask|check|review|see|look|hear|reply|answer|verify|tell|told|want|request)\w*"
    r"|\b(?:until|unless|after|once) you(?:'ve)? (?:\w+ )?(?:ask|check|hear|talk|clear|confirm|run|get|got)\w*\b[^,;]*\b(?:me|us|my|our)\b"
    r"|\b(?:until|till|unless|once|after|when|if|upon|pending) (?:it's |it is |that's |this is |my |our )?(?:approv(?:ed|al)|confirmed|confirmation|authorized|authorization|told|further notice)\b")
_NEEDS_OK = re.compile(
    rf"\b(?:until|unless|after|once|upon|on|pending|only with|subject to|needs?|requires?|get|gets|want|for|contingent on|depend\w* on) (?:you (?:have|get|got) )?(?:my|our) {_OK}"
    rf"|\b(?:my|our) {_OK} (?:is |comes? |goes )?(?:required|needed|first)\b|\b(?:wait|hold|ask|stop)(?: (?:me|off|on))? for (?:me|us|an? |the )?\s?{_OK}")
_WAIT = re.compile(
    rf"{_START_OF}(?:(?:wait|hold(?: off| on| up)?|pause|stand by|sit tight|stop)(?: (?:it|that|this|there|here))? "
    r"(?=(?:until|till|til|before|for (?:me|us|now)|on (?:me|that|this|it|post\w*|spend\w*|start\w*|running|the)|to (?:run|start|post|spend|proceed))\b)|hold off\s*(?=[,;]|$))(?P<held>[^,;]*)")
_NOT_YET = re.compile(
    r"(?:n't|\b(?:dont|do not|never|not))(?: (?:to|you|want|actually|please|even|ever|just))* "
    r"(?:start|proceed|begin|go ahead|move forward|launch|kick (?:it|this) off|(?:run|do|underwrite) (?:it|this|that|anything|any of (?:it|this)))"
    r"(?: (?:it|this|that|with (?:it|this|that)|on (?:it|this|that)))?(?= (?:just )?(?:yet|now|until|till|unless|without|before|right now|for now)\b|\s*(?:[,;]|$))")
_NOT_WITHOUT = re.compile(
    r"(?:n't|\b(?:dont|do not|never|no|nothing|not|cannot|nobody))\b(?P<held>[^;]*?)\b(?:(?:without|before)(?: first)? (?:asking|checking|telling|confirming|clearing|running (?:it|this|that) by|consulting|talking|letting me)"
    rf"|without (?:(?:my|our|an?|any|the) )?{_OK}|without me\b|before (?:i|we)\b|before you(?:'ve)? (?:ask|check|clear|confirm|hear|talk))")
_FOLLOW_UP = re.compile(  # "Check with me", unless that's for afterwards.
    rf"\b(?:{_CHECK}|ask (?:me|us)(?= (?:about|on|if|whether|for|to)\b))(?P<held>[^,;]*)")
_AFTERWARDS = re.compile(r"\b(?:after|afterwards?|when|once|if|later|then|tomorrow|with|about|on|whether|for|to)\b")
_NEGATED = re.compile(r"n't\b|\b(?:dont|do not|never|no|nothing|not)\b")
_THEIR_OWN = re.compile(  # "I won't call until I see it" is their plan, not ours.
    r"\b(?:i|we|he|she|they|(?:the|my|our) \w+)(?:'ll|'m|'re| will| won't| can't| cannot| can| am| are| don't| do not| doesn't| is| isn't)\b(?!.*\b(?:want|need|like|you|it|this)\b)")
_HOLDS_SPEND = re.compile(r"\b(?:spend\w*|spent|usage|credits?|paid|pay|paying|charg\w*|costs?|buy|purchas\w*|money|bill\w*|open\w* (?:the |any |paid |property )*details?)\b")
_HOLDS_POST = re.compile(
    rf"\b(?:{_WRITE}|datasift|crm|chang\w*|touch\w*|updat\w*|edit\w*|add|adding|log|logging)\b")
_HOLDS_START = re.compile(
    r"(?<!the )(?<!this )(?<!that )(?<!my )(?<!your )\bunderwrit\w*|\b(?:run|running|start\w*|begin\w*|proceed\w*|go ahead|launch\w*|kick\w*|pull|pulling"
    r"|analy[sz]\w*|find|finding|do(?:ing)? (?:it|this|that|any\w*))\b")
_NOT_OURS = re.compile(r"\b(?:call\w*|text\w*|email\w*|contact\w*|reach\w*|offer\w*|bid\w*|sign|signing|negotiat\w*|meet\w*|visit\w*|talk\w*)\b")
_GO = re.compile(
    r"\b(?:go ahead|go for it|(?:i|we) (?:approve|authorize)|approved|you have my|no need to ask|(?:ok|okay|fine|good) to (?:start|run|go|proceed))\b(?! (?:the )?(?:spend|post|usage|credits))")
_GO_SPEND = re.compile(r"\b(?:use|spend|approve|authorize|approved)\b[^.!?;]{0,25}\b(?:usage|credits)\b|\b(?:ok|okay|fine|good|free|ahead and) (?:to )?spend\b|\bwith credits\b")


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


def _holds(words: str, otherwise: tuple = ("start",)) -> set[str]:
    """Which of start, spend and post these words are about. Unclear means the work itself."""
    found = {name for name, pattern in (("start", _HOLDS_START), ("spend", _HOLDS_SPEND), ("post", _HOLDS_POST)) if pattern.search(words)}
    return found or (set() if _NOT_OURS.search(words) else set(otherwise))


def _waiting(line: str) -> set[str]:
    """What one sentence leaves for them to decide."""
    out: set[str] = set()

    def ours(found: re.Match) -> bool:
        return _NOT_NEEDED.search(line[:found.start()] + (found[0][:len(found[0]) - len(found[0].lstrip())])) is None

    gates = [gate for gate in _GATE.finditer(line) if ours(gate)]
    for found in _BEFORE.finditer(line):
        if any(not found.start() < gate.start() < found.start("held") for gate in gates):
            out |= _holds(found[0])
    for found in _FIRST.finditer(line):
        if ours(found):
            out |= _holds((found["held"] or "") + (found["more"] or ""))
    for found in _LOOK.finditer(line):
        out |= _holds(found["held"], ("post",))
    for found in (*_APPROVE.finditer(line), *_WAIT.finditer(line)):
        if ours(found):
            out |= _holds(found["held"] or "")
    if _NOT_YET.search(line):
        out.add("start")
    for found in _NOT_WITHOUT.finditer(line):
        out |= _holds(found["held"])
    for found in _FOLLOW_UP.finditer(line):
        if ours(found) and not _BEFORE.search(line):
            about = _holds(found["held"], ())
            out |= about or (set() if _AFTERWARDS.search(found["held"]) else {"start"})
    for found in (*_WHEN.finditer(line), *_NEEDS_OK.finditer(line)):
        ahead = line[:found.start()]
        clause = max((cut.end() for cut in re.finditer(r"[,;]|\b(?:but|and|then)\b", ahead)), default=0)
        if _THEIR_OWN.search(ahead[clause:]) or not ours(found):
            continue
        if no := _NEGATED.search(ahead):  # "Don't run it and post it until I say so" is about both.
            clause = min(clause, no.start())
        after = re.split(r"[;]" if not ahead.strip() else r"[,;]|\b(?:but|and|then)\b", line[found.start():])[0]
        out |= _holds(ahead[clause:] + after)
    return out


def awaiting(text: str | None, address: str = "") -> set[str]:
    """What they said to leave until they decide: any of "start", "spend" and "post". Asking us to come back for a yes
    isn't the yes. A quoted condition can hold back the spend or the post, never the work they asked for themselves."""
    def read(whole: str) -> set[str]:
        whole = _ON_POST_RD.sub(r"\1", _soften(_straight(whole)))
        for name in {address, address.split(",")[0]} - {""}:
            whole = re.sub(re.escape(name.strip()), "here", whole, flags=re.I)
        return set().union(*(_waiting(line) for part in _STOP.split(whole) if (line := _fold(part).strip(" .,-–—"))))

    own = "\n".join(quotes.without_examples(_straight(piece)) for piece in quotes.pieces(text))
    return read(own) | read(str(text or "")) & {"spend", "post"}


def standing(earlier: list[str], text: str | None, requests) -> str:
    """A condition they set on its own ("Ask me before you spend anything") still holds for the next request, until they
    lift it. One that came with a request belongs to that request."""
    held: set[str] = set()
    for said_then in earlier:
        lifted = _lifted(said_then)
        held -= lifted
        if not any(wants(said_then, pattern) for pattern in requests):
            held |= awaiting(said_then)
    held -= _lifted(text)
    return "\n".join(f"Ask me before you {name}." for name in ("start", "spend", "post") if name in held)


def _lifted(text: str | None) -> set[str]:
    out = {"start", "spend", "post"} if allows(text, _GO) else set()
    if allows(text, _GO_SPEND):
        out |= {"start", "spend"}
    if allows(text, _POST_ORDER):
        out.add("post")
    return out - awaiting(text)


def holds_spending(text: str | None) -> bool:
    """No paid opens under this message: free only, or they want to decide first."""
    return bool(_FREE_ONLY.search(" ".join(_straight(text).casefold().split())) or awaiting(text) & {"start", "spend"})


def spending(text: str | None) -> str:
    """"no" when they held spending back, "ask" when they brought it up without saying yes, else ""."""
    folded = " ".join(_straight(text).casefold().split())
    if _turned_down(text, _SPEND, _PAID) or _FREE_ONLY.search(folded) or usage.refuses(folded):
        return "no"
    unclear = any(_USE_WORD.search(line) and not _USE_OK.search(line) or _USE_WORD.search(line) and asks
                  for part in said(text) for line, asks in _lines(part))
    return "ask" if unclear or "spend" in awaiting(text) else ""


def posting(text: str | None, address: str = "") -> str:
    """"no" when they held the post back, "ask" when they brought it up without telling us to, else ""."""
    text = whole = _straight(text)
    for name in {address, address.split(",")[0]} - {""}:  # 12 Post Oak Rd isn't about posting.
        text = re.sub(re.escape(name.strip()), " here ", text, flags=re.I)
    text = _ON_POST_RD.sub(r"\1", text)
    if _turned_down(text, _WRITE, _FILED) or any(
            held.search(" ".join(text.casefold().split())) for held in (_KEEP_BACK, _NO_CHANGES)):
        return "no"
    for part in said(text):
        for line, asks in _lines(part):
            words = _POST_WORD.findall(line) or re.findall(r"\bboard\b", line)
            if words and (len(_POST_ORDER.findall(line)) < len(words) or _LATER.search(line) or asks and _POST_ORDER.match(line)):
                return "ask"
    return "no" if "post" in awaiting(whole, address) else ""


def _lines(part: str) -> list[tuple[str, bool]]:
    """Each sentence, and whether it's a question."""
    part, out, at = _fold(part), [], 0
    for stop in _SENTENCE.finditer(part):
        out.append((part[at:stop.start()].strip(), stop[0] == "?"))
        at = stop.end()
    return [*out, (part[at:].strip(), False)]
