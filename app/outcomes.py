"""Each thing an operator asked for in one request, with its own evidence and status.

The list comes from the operator's words. Results come from stored rows and finished jobs only,
so a later calculation, table or attachment can't stand in for an outcome that is still open.
"""
from __future__ import annotations

import json
import math
import re
from datetime import date

from clients import address_match

from . import calculations as calc
from . import config, datasets, evidence, jobs, origin, skills
from .evidence import BLOCKED, DONE, NOT_NEEDED, PARTIAL, PENDING, SETTLED, UNKNOWN

MAP_SOURCES = {"siftmap", "siftmap-filter"}
BOX_SKILLS = {"buy-box": "buy_box", "market-analysis": "market_analysis"}
FILTER_SKILL = "siftmap-filter-presets"

_NAMES = "|".join(map(re.escape, config.DISCORD_AGENTS)) or r"(?!)"
_MAP = r"sift ?map"
_BUILD = r"(?:make|create|build|save|set ?up|generate|draft|prepare|put together|design)"
_FILTER = r"(?:(?:saved |new )?(?:filter(?:ed)? )?(?:filters?|presets?|saved search(?:es)?))"
_FILTER_BUILD = re.compile(
    rf"\b{_BUILD}\b(?:(?!\b(?:search|and|then)\b)[^.!?;\n]){{0,40}}?\b{_MAP}(?:'s)? {_FILTER}\b"
    rf"|\b{_BUILD}\b(?:(?!\b(?:search|and|then)\b)[^.!?;\n]){{0,40}}?\b{_FILTER}\b"
    rf"(?:(?!\b(?:search|and|then)\b)[^.!?;\n]){{0,25}}?\b(?:in|inside|inside of|on|for|within|into|under|using) "
    rf"(?:the )?{_MAP}\b"
    rf"|\b(?:in|inside|on|for) {_MAP},? {_BUILD}\b(?:(?!\b(?:search|and|then)\b)[^.!?;\n]){{0,30}}?\b{_FILTER}\b",
    re.I,
)
_MAP_SEARCH = re.compile(
    rf"\b(?:search|run|pull|query|look (?:in|at|through|up)|check|count|show|find|list|get)\b"
    rf"(?:(?!\b(?:and|then)\b)[^.!?;\n]){{0,40}}?\b{_MAP}\b"
    rf"|\b{_MAP}\b(?:(?!\b(?:and|then)\b)[^.!?;\n]){{0,15}}?\b(?:search|results?|properties|homes|houses)\b"
    rf"|\b(?:in|on|from|inside) {_MAP}\b,? (?:what|how|which|show|find|search|pull|count|get|list)\b"
    rf"|\bmap search\b",
    re.I,
)
_DECLINED = re.compile(
    r"\b(?:don['’]?t|do not|never|no need to|without|skip|avoid|instead of|not)\s+(?:\w+\s+){0,3}$", re.I,
)
_RECALL = re.compile(
    r"\b(?:what|which|how many)\b[^.!?\n]{0,60}\b(?:did|have) (?:you|we)\b"
    r"|\b(?:you|we) (?:found|pulled|ran|showed|built)\b|\b(?:show|give|tell) me\b[^.!?\n]{0,60}\bagain\b"
    r"|\bremind me\b|\b(?:from|in) (?:earlier|before|yesterday|the last (?:run|pull|answer))\b", re.I,
)
_COMBO = re.compile(
    r"\b(?:records?|lists?|stack(?:ed|ing)?|membership) (?:combos?|combinations?|stacks?)\b"
    r"|\b(?:combos?|combinations?) of (?:(?:my|our|the|system|custom) )*(?:lists?|records?)\b"
    r"|\b(?:stacked lists?|list stacking)\b", re.I,
)
_ACCOUNT = re.compile(
    r"\b(?:(?:my|our|your|the) (?:account |crm |datasift |reisift )?records|records? page|account records"
    r"|(?:my|our) (?:account|crm|database|datasift|reisift))\b", re.I,
)
_SOLD = re.compile(r"\bsold[ -]propert(?:y|ies)\b", re.I)
_MINE = r"(?:(?:my|our) (?:own )?(?:account |crm |datasift |reisift )?(?:records|account|crm|database|datasift|reisift)" \
        r"|the (?:account|crm)|(?:my |our |the )?records page)"
_OVERLAP = re.compile(
    rf"\b(?:in|inside|inside of|within|on|overlap\w*(?: with)?|match\w*(?: with| against)?|intersect\w*(?: with)?|"
    rf"against|cross[- ]?(?:check|referenc)\w*(?: with| against)?)\s+(?:of )?{_MINE}\b"
    rf"|\b{_MINE}\b[^.!?;\n]{{0,60}}?\b(?:in|inside|on|overlap\w*(?: with)?|match\w*(?: with| against)?|against|"
    rf"intersect\w*(?: with)?|appear\w* (?:in|on))\s+(?:the )?sold[ -]propert"
    rf"|\b(?:cross[- ]?(?:check|referenc)\w*|match|compare|intersect)\s+{_MINE}\b[^.!?;\n]{{0,40}}?\bsold[ -]propert"
    rf"|\boverlap\b[^.!?;\n]{{0,80}}?(?:{_MINE}|sold[ -]propert)"
    rf"|\b(?:which|how many|any) of {_MINE}\b[^.!?;\n]{{0,40}}?\b(?:sold|sold[ -]propert)",
    re.I,
)
_STATUS = re.compile(
    r"\b(?:update|change|set|switch|move|mark|flag|tag)\b(?:(?!\b(?:and|then)\b)[^.!?;\n]){0,50}?"
    r"\b(?:status(?:es)?\b(?:\s+(?:to|as)\s+[\"“']?(?P<to>[\w-]+(?: (?!in\b|on\b|for\b|and\b|inside\b)[\w-]+)?))?"
    r"|(?:as|to) [\"“']?(?P<as>sold|closed|dead|lost|inactive)\b)", re.I,
)
_BOX = re.compile(r"\bbuy[ -]?(?:box|block)(?:es|s)?\b", re.I)
_TRANSFER = re.compile(
    rf"\b(?:give|send|hand(?: ?off)?|pass|forward|transfer|deliver|share|assign|route)\b"
    rf"(?:(?!\b(?:then)\b)[^.!?;\n]){{0,80}}?\b(?:to|with)\s+@?(?P<to>{_NAMES})\b"
    rf"|\b(?:have|ask|let|get|tell|delegate(?: it| this| that)? to|hand ?off(?: to)?)\s+@?(?P<who>{_NAMES})\b"
    rf"|\b@?(?P<subj>{_NAMES})\s+(?:should|needs to|will|can)\s+(?:then\s+)?(?:audit|review|build|create|make|check|look)\b",
    re.I,
)
_CHOICE = re.compile(
    r"\b(?:i['’]?ll|i will|we['’]?ll|we will|let me|let us|i want to|i['’]?d like to|wait for me to|"
    r"after i|once i|until i|before i)\s+(?:then\s+|first\s+)?(?:choose|pick|select|decide)\b"
    r"|\b(?:wait|hold)\b[^.!?;\n]{0,30}\b(?:my|for my) (?:choice|pick|decision|go[- ]ahead)\b"
    r"|\b(?:choose|pick|select|decide)\b[^.!?;\n]{0,40}\b(?:later|afterward|afterwards|myself)\b"
    r"|\b(?:i['’]?ll|i will|we['’]?ll|let me)\s+(?:tell you|confirm|let you know)\b[^.!?;\n]{0,40}\b(?:later|which|what)\b"
    r"|\bask me (?:which|what|before)\b", re.I,
)
_ALL_MONTHS = re.compile(
    r"\b(?:as (?:many months|far) back as|as far back|all (?:of )?(?:the )?(?:available )?(?:months|history)|"
    r"every (?:available )?month|(?:full|entire|whole|maximum|max|longest) (?:available )?(?:history|window|lookback)|"
    r"maximum (?:number of )?months)\b", re.I,
)
_TYPE_WORDS = re.compile(
    r"\b(single[- ]family|sfr|condos?|condominiums?|townho(?:use|me)s?|mobile homes?|manufactured|"
    r"multi[- ]?family|vacant land|land only)\b", re.I,
)
_MONTHS = "zero one two three four five six seven eight nine ten eleven twelve".split()


def _asked(pattern, text):
    """Matches the operator didn't turn down."""
    return [m for m in pattern.finditer(text) if not _DECLINED.search(text[max(0, m.start() - 40):m.start()])]


def without_filter_builds(text):
    """The request minus any instruction to build a SiftMap filter. Building one is not a search."""
    return _FILTER_BUILD.sub(" ", text)


def _sentences(text):
    """(start, end) spans. A decimal point or 'St. Johns' doesn't end one."""
    spans, start = [], 0
    for m in re.finditer(r"(?<!\bst)(?<!\bSt)[.!?;]+(?=\s|$)|\n+", text):
        if text[start:m.start()].strip():
            spans.append((start, m.start()))
        start = m.end()
    if text[start:].strip():
        spans.append((start, len(text)))
    return spans


def _sentence(text, at):
    return next(((a, b) for a, b in _sentences(text) if a <= at <= b), (0, len(text)))


def _months(text):
    spans = re.findall(r"\b(\d{1,3}|" + "|".join(_MONTHS[1:]) + r")[ -]months?\b", text, re.I)
    if not spans:
        return None
    last = spans[-1].casefold()
    return int(last) if last.isdigit() else _MONTHS.index(last)


def _types(text):
    return sorted({calc.property_type(re.sub(r" only$", "", m, flags=re.I)) for m in _TYPE_WORDS.findall(text)})


def _own_clause(text):
    """The part of a sentence before a buy box is asked for."""
    box = _BOX.search(text)
    return text[:box.start()] if box and box.start() else text


# ── the Sold Properties filters a request names ──────────────────────────────

_NUM = r"\$?\s?(\d[\d,]*(?:\.\d+)?)\s?(k|m|mm|thousand|million)?\b\s?%?"
_LOW = r"(?:at least|min(?:imum)?(?: of)?|over|above|(?<!no )(?<!not )more than|greater than|>=?|from)"
_HIGH = r"(?:no more than|not more than|at most|up to|max(?:imum)?(?: of)?|under|below|less than|fewer than|<=?)"
_SCALE = {"k": 1000, "thousand": 1000, "m": 10**6, "mm": 10**6, "million": 10**6}
_UNITS = {"beds": r"(?:beds?|bedrooms?|br|bd)", "baths": r"(?:baths?|bathrooms?|ba)"}
_TAKEN, _GONE = "zqxtaken", "zqxgone"  # Stand in for a parsed condition, kept or excluded.
# Words that frame a request or shape its answer. They never narrow which sales count.
_FRAME = set((
    "a an the and or but of to for on in at by with from it its this that these those them they their there here "
    "we our us you your i me my mine is are was were be been being am do does did has have had having "
    "what which how who where whether if so can could would should will may please then now all each any "
    "every some over out up about into as also too just only already currently still right actually "
    "let want need like know see find check look pull show tell give get go run search identify determine "
    "figure compare cross reference match matches matched matching overlap overlaps overlapping appear "
    "appears exist exists located found present listed list include included including contain contains "
    "sold sale sales property properties home homes house houses record records one ones investor investors "
    "deal deals transaction transactions data table tab page section report account crm database datasift "
    "reisift own inside within under through throughout across among against between county area market "
    "whole entire "
    "total number count many much both limit limited restrict restricted filter filtered narrow narrowed "
    "specifically stick focus keep use using based consider considering regarding per back far available "
    "months month window lookback period history past last previous prior make sure help "
    "results result csv export spreadsheet file download summary summarize breakdown break down group "
    "grouped sort sorted address addresses date dates price prices amount amounts zip zips code codes "
    "neighborhood neighborhoods distressor distressors type types flag flags flagged "
    "s t re ll ve d m start first next since during until take provide return possible thanks thank "
).split())
_SHAPE = re.compile(
    r"\b(?:(?:grouped|sorted|broken down|ordered|ranked|split|organi[sz]ed|group|sort|order|break (?:it |them )?down)"
    r" by|(?:along |together )?with (?:the |their |its |each |all )?(?:sale |sold |property )?(?:address|price|amount|"
    r"date|detail|info|zip|neighbou?rhood|distressor|type|count|total|list|name|owner|equity|bed|bath|value|sqft|"
    r"year)\w*|(?:and |plus |including |include |show(?:ing)?(?: me)? )(?:the |their |its )(?:sale |sold |property )?"
    r"(?:address|price|amount|date|detail|zip|neighbou?rhood|distressor|type|equity|bed|bath|value)\w*)"
    r"(?:(?!\b(?:only|where|that|which|with|without|except|exclud\w*|are in|is in)\b)[^.;\n])*", re.I)
_HEAD = r"(?:sold[ -]propert(?:y|ies)|propert(?:y|ies)|homes?|houses?|sales?|records?|ones|deals?|transactions?)"
_CUE = (r"(?:only|just|solely|exclusively|with|without|having|featuring|where|whose|who|that|which|whenever|"
        r"limit(?:ed|ing)?(?: (?:it|them|this|those|the \w+))? to|restrict(?:ed|ing)?(?: \w+)? to|"
        r"narrow(?:ed|ing)?(?: \w+)?(?: down)? to|filter(?:ed|ing)?(?: \w+)? (?:to|for|by|on)|"
        r"focus(?:ed|ing)? on|stick(?:ing)? to|specifically|such as|like|involving|containing|owned|bought|"
        r"purchased|financed|paid|held|listed|located|near|around|outside|beyond|exclud\w*|except\w*|"
        r"other than|apart from|aside from|minus|ignor\w*|omit\w*|skip\w*|leav\w* out|no|non|not|never|"
        r"\w+n['’]t|cannot|if|unless)")
_STOP = (r"(?=\s+(?:and (?:then|see|tell|show|find|check|give|send)|then|are (?:also |already |currently )?"
         r"(?:in|inside|on|within)|is (?:also |already |currently )?(?:in|inside|on|within)|zqxtaken|zqxgone)\b"
         r"|[.;?!\n]|$)")
_FLAG_WORDS = {name: code for code, names in calc.SALE_FLAGS.items() for name in names}
_FLAG = re.compile(r"\b(" + "|".join(n.replace(" ", r"[- ]") for n in sorted(_FLAG_WORDS, key=len, reverse=True))
                   + r"|is_[a-z_]+)\b(?:[- ](?:owned|owners?|homeowners?|propert(?:y|ies)|homes?|houses?|distressors?))?",
                   re.I)
_CALENDAR = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_NAMED_MONTH = r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|sept?(?:ember)?|" \
               r"oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)"
_UNPARSED = re.compile(
    r"\b(?:(?:in|inside|within|only|just|for) (?:the |my |our |this |that |these |those |certain |specific )?"
    r"(?:[\w'-]+ ){0,2}?(?:zips?|zip ?codes?|neighbou?rhoods?)|distress\w*|built|"
    r"(?:high|low|cheap|expensive|large|small|big)[- ](?:priced?|value|equity|lots?)|"
    r"(?:equity|beds?|bedrooms?|baths?|bathrooms?|priced?|prices|valued?|values|worth|lot size|sq\.? ?ft|"
    r"square f\w+)(?: \w+){0,2} \$?\d|\d[\d,.]*\s?(?:k|%|percent)?[- ]?(?:in |of )?(?:equity|beds?|bedrooms?|"
    r"baths?|bathrooms?|sq\.? ?ft|square f\w+|acres?|acreage)|acreage|exclud\w*|except|"
    r"other than|without (?!updat|chang|send|mark|touch|export|a csv|csv|any changes)|liens?|delinquen\w*|pre[- ]?foreclosures?|cash buyers?|flips?|off[- ]market|"
    r"on[- ]market|investor score|duplex\w*|triplex\w*|commercial|apartments?|owner[- ]occupied|subdivisions?|"
    r"city of|tagged|tags?|status of|with (?:a |the )?status|in (?:the )?status|on (?:the|my|our) [\w ]{1,25}? list)\b"
    r"|\$\s?\d|\b\d+(?:\.\d+)?\s?(?:k|%)(?!\w)"
    r"|\b(?:over|under|above|below|more than|less than|at least|at most|between)\s+\$?\d"
    r"(?!\d|\s*(?:months?|results?|rows?|records?|properties|sales|examples?)\b)", re.I)
_UNPARSED_TIME = re.compile(
    r"\b(?:since|before|after|during|between|prior to)\s+(?:the\s+)?(?:(?:19|20)\d\d|" + _NAMED_MONTH + r"|last|this)\b"
    r"|\b(?:in|for|from|of|during)\s+(?:19|20)\d\d\b"
    r"|\b(?:last|this|past|previous|prior)\s+(?:\d+\s+|few\s+|couple(?: of)?\s+)?(?:years?|quarters?|weeks?|days?|month)\b"
    r"|\b(?:year to date|ytd|q[1-4])\b|\b(?:in|for|during)\s+(?:january|february|march|april|june|july|august|"
    r"september|october|november|december)\b", re.I)


def _amount(digits, scale=""):
    return int(float(digits.replace(",", "")) * _SCALE.get((scale or "").casefold(), 1))


def _residue(rest):
    """Conditions left in a clause after every supported filter was taken out.

    Anything restrictive that is still there is material until shown otherwise: a phrase opened by
    a restricting word, a modifier in front of the noun, or a qualifier between the sales and the
    overlap itself.
    """
    def content(text):
        return [w for w in re.findall(r"[a-z0-9$%]+", text.casefold())
                if w not in _FRAME and w not in (_TAKEN, _GONE)]

    def clean(text):
        text = re.sub(rf"\b(?:{_TAKEN}|{_GONE}|zqxend)\b", " ", text)
        text = re.sub(r"(?:\s+(?:in|for|from|over|during|within|and|or|that|which|are|is|were|was|the|of|on|"
                      r"across|throughout|with|to|as|located|at))+\s*$", "", " " + " ".join(text.split()), flags=re.I)
        return text.strip(" ,:-()")

    found = []

    def keep(text):
        text = clean(text)
        if text and content(text) and not any(text.casefold() in f.casefold() for f in found):
            found.append(" ".join(text.split()[:10]))

    rest = _SHAPE.sub(" ", rest)
    at = 0
    while cue := re.compile(rf"\b{_CUE}\b", re.I).search(rest, at):
        at = cue.end()
        m = re.compile(rf"((?:(?!\b(?:and (?:then|see)|then|zqxend|so (?:that )?(?:i|we|you))\b)[^.;?!\n])*?)"
                       rf"(?:{_STOP}|(?=\s+(?:zqxend|so (?:that )?(?:i|we|you))\b))", re.I).match(rest, at)
        body = m[1]
        if re.fullmatch(r"which|that|who|where|if|like", cue[0], re.I) and not re.search(
                rf"\b(?:{_HEAD}|{_TAKEN}|{_GONE}|those|them|it|this|zqxend)\b[\s,]*$", rest[:cue.start()], re.I):
            continue  # Opens a question or an aside. It doesn't qualify the sales.
        if re.fullmatch(r"only|just", cue[0], re.I) and re.match(
                r"\s*(?:want|need|wonder|check|look|find|show|tell|give|pull|curious|asking|trying|wanted|needed)\b",
                body, re.I):
            continue
        if content(body):
            keep(cue[0] + body)
            at = m.end()
    # "cash sales only", "foreclosure-related sales", "which inherited-by-trust sold properties"
    for m in re.finditer(rf"((?:[\w$%'’-]+ ){{1,3}}?){_HEAD}\b( only\b)?", rest, re.I):
        lead = []
        for w in reversed(m[1].split()):
            if not content(w):
                break
            lead.insert(0, w)
        if lead:
            keep(" ".join([*lead, m[0][len(m[1]):]]))
    # Whatever still qualifies the sales between their mention and the overlap.
    for m in re.finditer(rf"\b{_HEAD}\b((?:(?!\b{_HEAD}\b)[^.;?!\n])*?)zqxend", rest, re.I):
        span = re.split(r"\b(?:and|then)\b", m[1])[0]
        if content(span):
            keep(re.sub(r"^(?:\s*(?:in|for|from|over|during|within|,)\b)+", "", span, flags=re.I))
    return found


def _framing(rest, place):
    """Take the request's own scaffolding out of a clause: the place, the window and the overlap."""
    rest = _ALL_MONTHS.sub(" ", rest)
    rest = re.sub(r"\b(?:as )?(?:far )?back as (?:you|we|it|possible)\w*(?: (?:can|go|could|will))*", " ", rest,
                  flags=re.I)
    rest = re.sub(r"\b(?:(?:over|in|for|during|within|from) )?(?:the )?(?:(?:last|past|previous|prior|trailing|"
                  r"most recent) )?(?:\d{1,3}|" + "|".join(_MONTHS[1:]) + r")[ -]months?(?: back)?\b", " ", rest,
                  flags=re.I)
    rest = re.sub(r"\b(?:without|but (?:don['’]t|do not)|(?:and )?(?:don['’]t|do not)) (?:updat|chang|send|mark|"
                  r"touch|export|spend|us(?:e|ing) (?:any )?(?:credits?|usage))\w*[^.;\n]*"
                  r"|\bwithout (?:a csv|csv|any changes|a file|the file)\b|\bwhether or not\b|\bor not\b", " ", rest,
                  flags=re.I)
    rest = _OVERLAP.sub(" zqxend ", rest)
    rest = re.sub(rf"\b{_MINE}\b", " zqxend ", rest, flags=re.I)
    rest = _COMBO.sub(" ", rest)
    rest = re.sub(rf"@?\b(?:{_NAMES})\b", " ", rest, flags=re.I)
    county = (place or {}).get("county", "")
    if county:
        name = r"[\s.]+".join(map(re.escape, re.findall(r"\w+", county)))
        rest = re.sub(rf"\b{name}\.?(?: county)?\b", " ", rest, flags=re.I)
    rest = re.sub(r"\bcounty\b", " ", rest, flags=re.I)
    if (place or {}).get("state"):
        from .scope import STATE_CODES
        names = [n for n, c in STATE_CODES.items() if c == place["state"]]
        rest = re.sub(r"\b(?:" + "|".join(map(re.escape, [*sorted(names, key=len, reverse=True), place["state"]]))
                      + r")\b", " ", rest, flags=re.I)
    return rest


def _sale_limits(text, place=None, *, loose=False):
    """(filters, months, unresolved) named in one clause. A restriction that can't be pinned down is unresolved.

    Exclusions the source can't apply come back as exclude_<filter> and are applied to the rows read.
    """
    filters, months, unresolved = {}, [], []
    rest = text

    def take(pattern, use):
        nonlocal rest

        def swap(m):
            if evidence.excludes(m.string[:m.start()], m.string[m.end():]):
                unresolved.append(f"excluding {m[0].strip()}")
                return f" {_GONE} "
            use(m)
            return f" {_TAKEN} "
        rest = re.sub(pattern, swap, rest, flags=re.I)

    def put(key, value):
        if key in filters and filters[key] != value:
            unresolved.append(f"two values for {key.replace('_', ' ')}")
        filters[key] = value

    def span(key, low=None, high=None):
        if low is not None:
            put(f"{key}_min", low)
        if high is not None:
            put(f"{key}_max", high)

    def month(year, number):
        months.append(f"{int(year):04d}-{number:02d}")

    def month_range(m):
        a, b = _CALENDAR.index(m[1][:3].casefold()) + 1, _CALENDAR.index(m[3][:3].casefold()) + 1
        end = int(m[4])
        start = int(m[2]) if m[2] else end - (a > b)
        first, last = start * 12 + a - 1, end * 12 + b - 1
        if not 0 <= last - first < 120:
            unresolved.append(m[0])
            return
        for i in range(first, last + 1):
            month(i // 12, i % 12 + 1)

    take(rf"\b(?:from |between )?{_NAMED_MONTH}\.?,?(?: ((?:19|20)\d\d))? ?(?:to|through|thru|-|–|and) "
         rf"{_NAMED_MONTH}\.?,? ((?:19|20)\d\d)\b", month_range)

    def one_month(m, year, number):
        if re.search(r"\b(?:since|before|after|until|to|from|through|prior to)\s+$", m.string[:m.start()], re.I):
            unresolved.append(f"an open-ended window around {m[0]}")
        month(year, number)

    take(rf"\b{_NAMED_MONTH}\.?,? ((?:19|20)\d\d)\b",
         lambda m: one_month(m, m[2], _CALENDAR.index(m[1][:3].casefold()) + 1))
    take(r"\b((?:19|20)\d\d)-(0[1-9]|1[0-2])(?:-01)?\b(?!-)", lambda m: one_month(m, m[1], int(m[2])))

    # Money and percentages first, so a five-digit amount is never read as a ZIP.
    money = r"(?:(?:estimated |property |home |market )?valu(?:e|ed|es)(?: at| of| is)?|worth)"
    take(rf"\b{money} (?:between |from )?{_NUM} ?(?:to|and|-|–) ?{_NUM}",
         lambda m: span("value", _amount(m[1], m[2] or m[4]), _amount(m[3], m[4])))
    take(rf"\b{money} {_LOW} ?{_NUM}", lambda m: span("value", low=_amount(m[1], m[2])))
    take(rf"\b{money} {_HIGH} ?{_NUM}", lambda m: span("value", high=_amount(m[1], m[2])))
    take(rf"\b{money} (?:of )?{_NUM} ?(?:\+|or more|and up|or above|and above)",
         lambda m: span("value", low=_amount(m[1], m[2])))
    take(rf"(?<![\w]){_NUM} ?(?:\+|or more|and up|or above|and above) (?:in )?{money}\b",
         lambda m: span("value", low=_amount(m[1], m[2])))
    take(rf"\b{_LOW} ?{_NUM} (?:in )?{money}\b", lambda m: span("value", low=_amount(m[1], m[2])))
    take(rf"\b{_HIGH} ?{_NUM} (?:in )?{money}\b", lambda m: span("value", high=_amount(m[1], m[2])))

    pct = r"(\d{1,3}) ?(?:%|percent)?"
    take(rf"\bequity (?:between |from |of )?{pct} ?(?:to|and|-|–) ?{pct}",
         lambda m: span("equity", int(m[1]), int(m[2])))
    take(rf"\b{pct} ?(?:to|-|–) ?{pct} equity\b", lambda m: span("equity", int(m[1]), int(m[2])))
    take(rf"\bequity (?:of )?{_LOW} ?{pct}", lambda m: span("equity", low=int(m[1])))
    take(rf"\bequity (?:of )?{_HIGH} ?{pct}", lambda m: span("equity", high=int(m[1])))
    take(rf"\b{_LOW} ?{pct} (?:in )?equity\b", lambda m: span("equity", low=int(m[1])))
    take(rf"\b{_HIGH} ?{pct} (?:in )?equity\b", lambda m: span("equity", high=int(m[1])))
    take(rf"\b{pct} ?(?:\+|or more|and up|or above|and above|plus) (?:in )?equity\b",
         lambda m: span("equity", low=int(m[1])))
    take(rf"\bequity (?:of )?{pct} ?(?:\+|or more|and up|or above|and above)",
         lambda m: span("equity", low=int(m[1])))

    year = r"((?:18|19|20)\d\d)"
    take(rf"\bbuilt (?:between |from |in )?{year} ?(?:to|and|-|–) ?{year}\b",
         lambda m: span("year_built", int(m[1]), int(m[2])))
    take(rf"\bbuilt (?:before|prior to) {year}\b", lambda m: span("year_built", high=int(m[1]) - 1))
    take(rf"\bbuilt after {year}\b", lambda m: span("year_built", low=int(m[1]) + 1))
    take(rf"\bbuilt (?:in or after|since|from) {year}\b|\bbuilt (?:in )?{year} or (?:later|after|newer)\b",
         lambda m: span("year_built", low=int(m[1] or m[2])))
    take(rf"\b(?:built (?:in or before) {year}|built (?:in )?{year} or (?:earlier|before|older))\b",
         lambda m: span("year_built", high=int(m[1] or m[2])))

    for key, unit in _UNITS.items():
        take(rf"\b(\d) ?(?:to|-|–) ?(\d)[- ]?{unit}\b", lambda m, k=key: span(k, int(m[1]), int(m[2])))
        take(rf"\b{_LOW} ?(\d)[- ]?{unit}\b", lambda m, k=key: span(k, low=int(m[1]) + (
            1 if re.match(r"(?:over|above|more than|greater than|>(?!=))", m[0], re.I) else 0)))
        take(rf"\b{_HIGH} ?(\d)[- ]?{unit}\b", lambda m, k=key: span(k, high=int(m[1]) - (
            1 if re.match(r"(?:under|below|less than|fewer than|<(?!=))", m[0], re.I) else 0)))
        take(rf"\b(\d) ?(?:\+|or more|plus)[- ]?{unit}\b|\b(\d)[- ]?{unit} ?(?:\+|or more)",
             lambda m, k=key: span(k, low=int(m[1] or m[2])))
        take(rf"\b(\d)[- ]?{unit}\b", lambda m, k=key: span(k, int(m[1]), int(m[1])))

    def sided(key, pattern, values, flags=re.I):
        """A set-valued condition keeps the direction it was asked in."""
        nonlocal rest

        def swap(m):
            out = evidence.excludes(m.string[:m.start()], m.string[m.end():])
            filters.setdefault(f"exclude_{key}" if out else key, []).extend(values(m))
            return f" {_GONE if out else _TAKEN} "
        rest = re.sub(pattern, swap, rest, flags=flags)

    code = r"\d{5}(?:-\d{4})?(?!\d)"
    listed = rf"{code}(?:\s*(?:,\s*(?:and |or )?|and |or |& |/)\s*(?:zip(?: ?code)? )?{code})*"
    codes = lambda m: re.findall(r"(?<![\d-])\d{5}", m[1])  # noqa: E731
    sided("zips", rf"\bzip(?: ?codes?)?s?(?: codes)?\s*(?:of |is |: ?|#)?({listed})", codes)
    sided("zips", rf"(?<![\d$.,-])\b({listed})(?![\d,.]\d)(?!\s*(?:sq|square|dollars|records|sales|properties))",
          codes)

    hood = r"((?:[A-Z0-9][\w'’-]*)(?: (?:[A-Z0-9][\w'’-]*)){0,3})"
    for pattern in (rf"\b[Nn]eighbou?rhood (?:of |called |named )?{hood}",
                    rf"(?:the )?{hood} [Nn]eighbou?rhood\b"):
        sided("neighborhoods", pattern, lambda m: [m[1]], 0)

    sided("property_types", _TYPE_WORDS.pattern, lambda m: _types(m[1]))
    for key in ("zips", "neighborhoods", "property_types"):
        if set(map(calc._norm, filters.get(key, []))) & set(map(calc._norm, filters.get(f"exclude_{key}", []))):
            unresolved.append(f"both including and excluding the same {key.replace('_', ' ')}")

    flags, joins, marks = [], [], []
    hits = list(_FLAG.finditer(rest))
    for i, m in enumerate(hits):
        name = calc._norm(m[1])
        flag = _FLAG_WORDS.get(name) or calc.sale_flag(m[1])
        marks.append(_TAKEN)
        if flag not in calc.SALE_FLAGS:
            unresolved.append(m[0])
            continue
        if evidence.excludes(rest[:m.start()], rest[m.end():]):
            # A sale lists only the flags that are on, so a missing one doesn't prove it is off.
            unresolved.append(f"excluding {m[1]}")
            marks[-1] = _GONE
            continue
        if i and re.fullmatch(r"\s*(?:and|&|\+|with|that are|who are)?\s*", rest[hits[i - 1].end():m.start()], re.I):
            joins.append(m[1])
        flags.append(flag)
    if joins:
        # Sold Properties ORs distressors, so a request for both at once can't be applied as written.
        unresolved.append("properties with all of those distressors at once")
    if flags:
        filters["distressors"] = flags
        rest = re.sub(r"\bdistress(?:ors?|ed)?(?: (?:flags?|types?|signals?))?(?: (?:of|like|such as))?\b", " ", rest,
                      flags=re.I)
    order = iter(marks)
    rest = _FLAG.sub(lambda m: f" {next(order)} ", rest)

    # The words that carried an exclusion already applied.
    rest = re.sub(rf"(?:{evidence._OUT})(?:\s+(?:for|of|in|inside|within|from|on|at|the|any|all|a|an|those|ones|"
                  rf"that|which|who|are|is|were|was|be|being|located|situated|includ\w*|properties|homes|houses|"
                  rf"sales|records|with|have|has|having))*[\s-]+(?={_GONE}\b)", " ", rest, flags=re.I)
    rest = re.sub(rf"({_GONE})\W*(?:(?:is |are |should be )?(?:excluded|excepted|omitted|aside))\b", r"\1", rest,
                  flags=re.I)

    # Words about the shape of the answer don't narrow it.
    rest = re.sub(r"\b(?:by|per|each|every|all|any|which|their|its|average|median|total|with (?:the|their)"
                  r"|and (?:the|their)|include(?: the| their)?|show(?: me)?(?: the| their)?) "
                  r"(?:zips?(?: ?codes?)?|neighbou?rhoods?|distressors?|year built)\b", " ", rest, flags=re.I)
    rest = _framing(rest, place)
    for pattern in (_UNPARSED, _UNPARSED_TIME):
        for m in pattern.finditer(rest):
            unresolved.append(" ".join(rest[m.start():m.end() + 20].split()[:4]).strip(" ,")
                              .replace("zqxend", "").replace(_TAKEN, "").replace(_GONE, "").strip(" ,"))
    if not unresolved and not loose:
        unresolved += _residue(rest)
    return calc.sale_filters(filters), sorted(set(months)), list(dict.fromkeys(unresolved))


def _limit_clause(text, start, end):
    """The words that scope an overlap: its own sentences, up to the next instruction, plus follow-on limits."""
    clause = text[start:end]
    anchor = max((m.end() for p in (_OVERLAP, _SOLD) for m in p.finditer(clause)), default=0)
    cuts = [m.start() for p in (_BOX, _STATUS, _TRANSFER, _FILTER_BUILD, _MAP_SEARCH, _COMBO)
            for m in p.finditer(clause) if m.start() >= anchor]
    clause = _own_clause(clause[:min(cuts)] if cuts else clause)
    if cuts:
        return clause
    for a, b in _sentences(text):
        if a < end:
            continue
        more = text[a:b].strip()
        if not re.match(r"(?:and |but |also )?(?:only|just|limit|restrict|filter|narrow|exclud|includ|excep|"
                        r"stick to|focus|specifically|for (?:the )?(?:zip|properties|homes)|in zip|not in|"
                        r"outside|without|ignor|omit|leav\w* out|(?:don['’]t|do not) include|no )", more, re.I) \
                or any(p.search(more) for p in (_BOX, _STATUS, _TRANSFER, _FILTER_BUILD)):
            break
        clause += ". " + more
    return clause


def _scope(text, at, geography):
    a, b = _sentence(text, at)
    return geography(text[a:b])


def requested(text, geography):
    """The outcomes this request names, in the order asked. Empty unless it asks for combinations or overlap."""
    text = text or ""
    original, _, correction = text.partition("\nCorrection:")
    correction = text.rsplit("\nCorrection:", 1)[1] if correction else ""
    text = original
    found = []
    if _RECALL.search(text):
        return []

    def add(kind, at, **extra):
        item = {"id": kind, "kind": kind, "at": at, **{k: v for k, v in extra.items() if v}}
        found.append(item)
        return item

    account = _ACCOUNT.search(text)
    sold = _SOLD.search(text)
    combo = next(iter(_asked(_COMBO, text)), None)
    if combo and account:
        a, b = _sentence(text, combo.start())
        near = text[a:b]
        only_sold = _SOLD.search(near) and not _ACCOUNT.search(near) and not re.search(r"record", combo[0], re.I)
        if not only_sold:
            columns = []
            if re.search(r"\bsystem lists?\b", near, re.I):
                columns.append("system_lists")
            if re.search(r"\b(?:custom|user|my own) lists?\b", near, re.I):
                columns.append("lists")
            add("combinations", combo.start(), columns=columns if len(columns) == 1 else [])
    # "not in ZIP 27601 are in my records" narrows the sales. It doesn't decline the lookup.
    overlap = next((m for m in _OVERLAP.finditer(text) if not _DECLINED.search(re.sub(
        r"\bnot\s+(?:\w+\s+){1,3}(?=(?:are|is|were|was)\s+$)", "", text[max(0, m.start() - 40):m.start()],
        flags=re.I))), None) if sold else None
    if overlap:
        a, b = _sentence(text, sold.start())
        c, d = _sentence(text, overlap.start())
        near = text[min(a, c):max(b, d)]
        clause = _limit_clause(text, min(a, c), max(b, d))
        filters, months, unresolved = _sale_limits(clause, {**geography(text), **geography(near)})
        last = _months(clause) or _months(near)
        if months and last:
            unresolved.append("both exact months and a lookback")
        add("overlap", overlap.start(), last_months=last, all_months=bool(_ALL_MONTHS.search(near)),
            property_types=filters.get("property_types"), filters=filters, months=months, unresolved=unresolved)
    if not found:
        return []
    if overlap and (status := next(iter(_asked(_STATUS, text)), None)):
        target = (status["to"] or status["as"] or "").strip()
        add("status", status.start(), depends_on="overlap", target=target)
    box = next(iter(_asked(_BOX, text)), None)
    if box:
        a, b = _sentence(text, box.start())
        near = text[a:b]
        zips = re.findall(r"\b\d{5}\b", near)
        if overlap and a <= overlap.start() <= b:
            near = text[box.start():b]  # The window and ZIP before it belong to the overlap.
            zips = re.findall(r"\b\d{5}\b", near)
        add("buy_box", box.start(), last_months=_months(near), property_types=_types(near),
            zip=zips[0] if len(zips) == 1 else "")
    rest = _FILTER_BUILD.sub(lambda m: " " * len(m[0]), text)
    if search := next(iter(_asked(_MAP_SEARCH, rest)), None):
        add("map_search", search.start())

    builds = _asked(_FILTER_BUILD, text)
    data = sorted(found, key=lambda i: i["at"])
    seen = set()
    for move in _asked(_TRANSFER, text):
        who = (move["to"] or move["who"] or move["subj"]).casefold()
        if re.search(r"\b(?:i|we|you|they)\s+$", text[:move.start()], re.I) and move[0].casefold().startswith("have"):
            continue
        a, b = _sentence(text, move.start())
        near = text[a:b]
        build = next((m for m in builds if a <= m.start() <= b), None)
        if build is None and re.search(rf"\b{_BUILD}\b[^.!?;\n]{{0,40}}\b{_FILTER}\b", near, re.I) \
                and re.search(_MAP, text, re.I):
            build = move
        if build is not None and build in builds:
            builds.remove(build)
        before = [i for i in data if i["at"] <= move.start() and i["kind"] != "status"]
        after = [i for i in data if move.start() < i["at"] <= b and i["kind"] != "status"]
        source = (before or after or [None])[-1 if before else 0]
        if build is not None and box and (source is None or source["kind"] != "buy_box") \
                and (_BOX.search(near) or source is None):
            source = next(i for i in data if i["kind"] == "buy_box")
        kind = "filter" if build is not None else "handoff"
        if (kind, who) in seen:
            continue
        seen.add((kind, who))
        tail = text[move.end():b]
        purpose = re.match(r"[^.!?;\n]{0,30}?\b(?:to|so (?:that )?(?:she|he|they) can)\s+(.+)", tail) \
            if move["to"] else re.match(r"\s*(?:to\s+)?(.+)", tail)
        purpose = re.split(r",?\s+(?:and then|then)\b", purpose[1])[0].strip(" ,")[:90] if purpose else ""
        add(kind, move.start(), id=f"{kind}:{who}", to=who, purpose=purpose if kind == "handoff" else "",
            audit=bool(re.search(r"\baudit", near, re.I)), depends_on=source["kind"] if source else "",
            advice=kind == "handoff" and bool(_ADVICE.search(text[move.start():b])))
        if kind == "handoff" and _NO_LOOKUPS.search(text):
            found[-1]["no_lookups"] = True
    if builds and not any(k == "filter" for k, _ in seen):
        build = builds[0]
        before = [i for i in data if i["at"] <= build.start() and i["kind"] in ("buy_box", "combinations")]
        add("filter", build.start(), depends_on=before[-1]["kind"] if before else "")
    if choice := _CHOICE.search(text):
        a, b = _sentence(text, choice.start())
        about_type = bool(re.search(r"\btypes?\b", text[a:b], re.I))
        for item in found:
            if item["kind"] in ("filter", "handoff", "status") and item.get("depends_on") != "overlap":
                item["choice"] = True
            if item["kind"] == "buy_box" and about_type and not item.get("property_types"):
                item["choice"] = True

    whole = geography(text)
    fixed = geography(correction) if correction else {}
    for item in found:
        if item["kind"] in ("combinations", "overlap", "buy_box", "map_search"):
            own = _scope(text, item["at"], geography)
            if item["kind"] == "overlap" and not own.get("county"):
                own = {**_scope(text, sold.start(), geography), **own}
            place = own if own.get("county") else {**whole, **own}
            if place.get("county") and not place.get("state") and place["county"] == whole.get("county") \
                    and whole.get("state"):
                place = {**place, "state": whole["state"]}
            place = {**place, **fixed}
            item.update(place)
        if item["kind"] == "buy_box" and correction and _types(correction):
            item["property_types"] = _types(correction)
            item.pop("choice", None)
        if item["kind"] == "overlap" and correction:
            filters, months, unresolved = _sale_limits(correction, fixed or whole, loose=True)
            if filters:
                item["filters"] = {**item.get("filters", {}), **filters}
                if "property_types" in filters:
                    item["property_types"] = filters["property_types"]
            if unresolved:
                item["unresolved"] = [*item.get("unresolved", []), *unresolved]
            if months:
                item["months"] = months
                item.pop("last_months", None)
                item.pop("all_months", None)
        if item["kind"] == "overlap" and correction and _months(correction):
            item["last_months"] = _months(correction)
            item.pop("all_months", None)
            item.pop("months", None)
    found.sort(key=lambda i: i["at"])
    # A dependent outcome is always judged after what it depends on.
    ordered = [i for i in found if not i.get("depends_on")] + [i for i in found if i.get("depends_on")]
    for item in ordered:
        item.pop("at")
    return ordered


def needs(items):
    """The datasets these outcomes can't be answered without."""
    source = {"combinations": "records", "overlap": "sold-properties", "map_search": "siftmap"}
    return list(dict.fromkeys(source[i["kind"]] for i in items if i["kind"] in source))


def guidance(items):
    """What the employee has to collect. Python computes and reports each outcome from it."""
    lines = ["Each outcome below is tracked and reported separately from verified data. Collect what each needs; "
             "the final summary is written from that evidence. Don't substitute another source."]
    for item in items:
        kind = item["kind"]
        place = calc.place_text(item.get("county"), item.get("state"))
        where = f" for {place}" if place else ""
        if kind == "combinations":
            lines.append(f"List combinations{where}: read_dataset records with details true"
                         + (f" and filters any_county ['{item['county'].title()}']" if item.get("county") else "")
                         + ". Combinations are counted for you. If lists come back as IDs, also read lists and "
                           "system-lists.")
        elif kind == "overlap":
            span = _span(item) or "the requested window"
            if item.get("unresolved"):
                lines.append(f"Sold Properties overlap{where}: on hold until the operator settles "
                             f"'{item['unresolved'][0]}'. Don't read it or guess a filter. The question is asked "
                             "for you.")
                continue
            left = f" {calc.filters_text(_excluded(item))} is removed for you, so leave that out of the read." \
                if _excluded(item) else ""
            lines.append(f"Sold Properties overlap{where}: read_dataset sold-properties for {span} with exactly "
                         f"filters {_sale_args(item)}.{left} SiftMap, MLS flags and last-sale dates never count.")
        elif kind == "status":
            lines.append("Status update: not possible inside this investigation. It is reported for you.")
        elif kind == "buy_box":
            span = f"last_months {item['last_months']}" if item.get("last_months") else 'months "all"'
            kind_of = f" and filters property_types '{','.join(item['property_types'])}'" \
                if item.get("property_types") else ""
            if item.get("choice"):
                lines.append(f"Buy box{where}: the operator will choose the property type later. Don't run it.")
                continue
            lines.append(f"Buy box{where}: needs a countywide result from the buy_box skill with a property type. "
                         f"Only when that skill can't run, a separate complete sold-properties read with "
                         f"{span}{kind_of}, without in_my_records or other narrowing filters, gives partial "
                         "research.")
        elif kind == "map_search":
            lines.append(f"SiftMap search{where}: read_dataset siftmap.")
        elif kind in ("handoff", "filter"):
            who = item.get("to", "").title()
            what = "SiftMap filter" if kind == "filter" else "Handoff"
            lines.append(f"{what}{' for ' + who if who else ''}: only after its source outcome is verified"
                         + ("; wait for the operator's choice." if item.get("choice") else
                            ". The operator ruled out lookups, so don't send it." if item.get("no_lookups")
                            and _mode(item) == evidence.VERIFY else
                            ". Name the task and the exact records, or the result reference a refusal gives you."
                            + ("" if kind == "filter" else
                               " Delegate with tool analysis." if _mode(item) == evidence.ADVISE else
                               " Delegate with tool read_objective; analysis can't verify records."))
                         + (" The operator chose which record to use; the saved reads are kept, so delegate it now."
                            if item.get("chosen") else ""))
    return " ".join(lines)


_ROW_SIDE = ("exclude_zips", "exclude_neighborhoods")  # Exclusions the source can't apply itself.


def _excluded(item):
    return {k: v for k, v in (item.get("filters") or {}).items() if k in _ROW_SIDE}


def _wanted(item):
    """The Sold Properties filters this outcome asked the source for."""
    wanted = {k: v for k, v in (item.get("filters") or {}).items() if k not in _ROW_SIDE}
    if item.get("property_types"):
        wanted.setdefault("property_types", item["property_types"])
    return wanted


def _sale_args(item):
    extra = "".join(f", {k}: " + (f"'{','.join(v)}'" if isinstance(v, list) else str(v))
                    for k, v in _wanted(item).items())
    return "{in_my_records: true" + extra + "}"


def _span(item):
    if item.get("months"):
        return f"months '{','.join(item['months'])}'"
    return f"last_months {item['last_months']}" if item.get("last_months") else \
        'months "all"' if item.get("all_months") else ""


def answered(items, field, goal):
    """Carry a clarification into every outcome it applies to."""
    out = []
    for item in items:
        item = dict(item)
        if item["kind"] in ("combinations", "overlap", "buy_box", "map_search"):
            for key in ("county", "state"):
                if goal.get(key) and not item.get(key):
                    item[key] = goal[key]
        if field == "last_months" and item["kind"] == "overlap":
            item["last_months"] = goal["last_months"]
            item.pop("all_months", None)
            item.pop("months", None)
        out.append(item)
    return out


def settled(items, answer):
    """The outcomes after the operator replaced or dropped an open condition, or None when the answer is unclear."""
    answer = " ".join(str(answer or "").split()).strip(" .!")
    drop = re.fullmatch(r"(?:please )?(?:just )?(?:drop|remove|forget|ignore)(?: (?:it|them|that|those|"
                        r"(?:that|the|those) (?:conditions?|filters?)))?(?: please)?", answer, re.I)
    filters, months, last = {}, [], None
    if not drop:
        if len(answer.split()) > 14:
            return None
        text = re.sub(r"^(?:(?:please|instead|replace (?:it|that|them) with|use|try|with|only|just)[, ]+)+", "",
                      answer, flags=re.I)
        text = re.sub(r"[, ]+(?:instead|please)$", "", text, flags=re.I)
        filters, months, unresolved = _sale_limits(text)
        last = _months(text)
        left = [w for w in evidence.words(_framing(text, None)).split() if w not in _FRAME]
        if unresolved or not (filters or months or last) or months and last or left and not (filters or months):
            return None
    out = []
    for item in items:
        if item.get("unresolved"):
            item = {k: v for k, v in item.items() if k != "unresolved"}
            if filters:
                item["filters"] = {**item.get("filters", {}), **filters}
                if "property_types" in filters:
                    item["property_types"] = filters["property_types"]
            if months or last:
                for key in ("months", "last_months", "all_months"):
                    item.pop(key, None)
                item.update({"months": months} if months else {"last_months": last})
        out.append(item)
    return out


def scope_error(items, source, scope):
    """A county read has to fit at least one outcome that uses it."""
    if source not in datasets.COUNTY_SETS:
        return ""
    users = [i for i in items if i["kind"] in ("overlap", "buy_box")] if source in datasets.SOLD_SETS else []
    users = users or [i for i in items if i.get("county")]
    if not users or any(_same_place(i, scope) for i in users):
        return ""
    return f"the requested place: {calc.place_text(users[0].get('county'), users[0].get('state'))}"


def unasked_read(goal, source):
    """A SiftMap pull can't answer an overlap or build a filter, so it isn't run in their place."""
    kinds = {i["kind"] for i in goal.get("outcomes") or []}
    if source in MAP_SOURCES and "map_search" not in kinds and kinds & {"overlap", "filter"} \
            and not re.search(rf"\b{_MAP}\b|\bmap search\b", without_filter_builds(goal.get("objective", "")), re.I):
        return ("No SiftMap search was requested. Overlap comes only from sold-properties, and building a "
                "SiftMap filter doesn't need a search.")
    return ""


def question(text):
    """The closing question of a reply, when it asks the operator for a missing input."""
    match = re.search(r"(?:^|(?<=[.!\n]))\s*([^.!?\n]{5,200}\?)\s*$", str(text or ""))
    if not match or not re.search(
            r"\b(?:county|state|months?|window|dates?|property type|type|single[- ]family|which|choose|pick)\b",
            match[1], re.I):
        return ""
    if re.search(r"\b(?:anything else|updated|changed|sent|handed|saved|created)\b", match[1], re.I):
        return ""
    return match[1].strip()


# ── evidence ─────────────────────────────────────────────────────────────────

class _Evidence:
    def __init__(self, assignment):
        self.a = assignment
        self.tables = list(assignment.tables)
        self.findings = list((assignment.payload.get("findings") or {}).values())
        self.owner = assignment.payload.get("owner") or getattr(assignment.agent, "name", "") or ""
        self._team = None

    def of(self, *sources):
        return [t for t in self.tables if t.get("source") in sources]

    def failures(self, *sources):
        return [str(f.get("error") or "") for f in self.findings
                if f.get("kind") == "dataset_read" and not f.get("ok") and f.get("source") in sources]

    def team(self):
        """{employee: {skill}} for everyone on the team, read only when a capability is in question."""
        if self._team is None:
            from .registry import load_agents
            self._team = {name: {s for s in skills.active_skills(agent) if s in skills._ADAPTERS}
                          for name, agent in load_agents().items()}
        return self._team

    def holders(self, *wanted):
        return [name for name, held in self.team().items() if held & set(wanted)]

    def located(self, county):
        """The one state a place lookup or a Sold Properties read tied to this county."""
        states = set()
        for f in self.findings:
            facts = f.get("facts")
            facts = facts.get("result", facts) if isinstance(facts, dict) else {}
            answer = facts.get("answer") if f.get("action") == "place-lookup" and f.get("ok") \
                and isinstance(facts, dict) else None
            if isinstance(answer, dict) and calc.county_key(answer.get("county")) == calc.county_key(county):
                states.add(calc.state_key(answer.get("state")))
        for t in self.tables:
            scope = t.get("scope") or {}
            if t.get("source") in datasets.COUNTY_SETS \
                    and calc.county_key(scope.get("county")) == calc.county_key(county):
                states.add(calc.state_key(scope.get("state")))
        states.discard("")
        return states.pop() if len(states) == 1 else ""


def _result(item, title, status, text, evidence=None, *, need="", files=(), share=None):
    """`share` is what a dependent action may use. It stays in memory; only `evidence` is stored."""
    return {"id": item["id"], "kind": item["kind"], "title": title, "status": status, "text": text,
            "evidence": evidence or {}, "need": need, "files": list(files), "share": share or {},
            **({"depends_on": item["depends_on"]} if item.get("depends_on") else {})}


def _n(count, one, many=None):
    return f"{count:,} {one if count == 1 else many or one + 's'}"


def _same_place(item, scope):
    return (not item.get("county") or calc.county_key(scope.get("county")) == calc.county_key(item["county"])) \
        and (not item.get("state") or calc.state_key(scope.get("state")) == calc.state_key(item["state"]))


def _one_market(tables):
    return len({(calc.county_key((t.get("scope") or {}).get("county")),
                 calc.state_key((t.get("scope") or {}).get("state"))) for t in tables}) <= 1


def _dated(stamp):
    return f"Read {calc.day(stamp)}." if calc.day(stamp) else ""


def _join(*parts):
    return " ".join(p for p in parts if p)


# ── combinations ─────────────────────────────────────────────────────────────

def _combinations(item, ev, export):
    county, state = item.get("county", ""), item.get("state", "")
    assumed = ""
    if county and not state:
        state = ev.located(county)
        assumed = state
    place = calc.place_text(county, state)
    title = f"List combinations in {place}" if place else "List combinations"
    tables = ev.of("records", "preset-records")
    need = "complete records data with details: true" + (f" for {place}" if place else "")
    if not tables:
        failed = ev.failures("records", "preset-records")
        return _result(item, title, BLOCKED if failed else PENDING,
                       _join("No record data came back.", failed[0][:250] if failed else ""), need=need)
    columns = tuple(item.get("columns") or calc.LIST_COLUMNS)
    names = calc.list_names(ev.tables)
    if county and not state:
        seen = {calc.state_key(r.get("state")) for t in tables for r in t.get("rows") or []
                if calc.county_key(r.get("county")) == calc.county_key(county)} - {""}
        if len(seen) > 1:
            return _result(item, title, PENDING, f"Your records have a {place} in {' and '.join(sorted(seen))}. "
                           "Which state do you mean?", {"awaiting": "state"})
        state = next(iter(seen), "")
        place = calc.place_text(county, state)
        title = f"List combinations in {place}"
    scored = [calc.list_combinations(t, county=county, state=state, columns=columns, names=names) for t in tables]
    usable = [s for s in scored if s[0]["complete"]]
    if not usable:
        issue = next((i for t in tables for i in t.get("issues") or []), "The read was incomplete.")
        cap = "" if str(datasets.DETAIL_ROWS) in issue else \
            f"List names come from full record details, capped at {datasets.DETAIL_ROWS} records per read."
        return _result(item, title, BLOCKED, _join(f"The records read was incomplete, so I have no count. "
                                                   f"{issue[:250]}", cap), scored[-1][0])
    usable.sort(key=lambda s: (not s[0].get("elsewhere"), not s[0].get("no_lists"), not s[0]["narrowed_by"] and not s[0].get("preset"),
                               s[0]["in_scope"], s[0]["as_of"]))
    facts, combos = usable[-1]
    if facts.get("no_lists"):
        return _result(item, title, PENDING, "The records were read without their list names.", facts, need=need)
    if facts["read"] and facts["unplaced"] == facts["read"]:
        return _result(item, title, UNKNOWN, f"None of the {_n(facts['read'], 'record')} read has a county and "
                       "state, so I can't tell which are in scope.", facts)
    if facts.get("elsewhere"):
        return _result(item, title, UNKNOWN, "The only records read were for another place "
                       f"({calc.filters_text(facts['elsewhere'])}).", facts, need=need)
    account = facts.get("account_total")
    if account is None:
        account = next((f["account_total"] for f, _ in usable if "account_total" in f), None)
    if account is not None:
        facts["account_total"] = account
    limits = facts["narrowed_by"]
    subset = f"preset {facts['preset']}" if facts.get("preset") else calc.filters_text(limits) if limits else ""
    count = _n(facts["in_scope"], "distinct record")
    if place:
        lead = f"{count} in {place}"
        if account is not None:
            lead += f", out of {account:,} across the whole account"
        elif facts["outside"]:
            lead += f" ({facts['outside']:,} of the {facts['read']:,} read are outside it)"
        lead += "."
    elif account is not None and not subset:
        lead = f"{count} across the whole account."
    else:
        lead = f"{count}."
    if subset:
        lead = f"Partial subtotal: {lead} Limited to {subset}."
    if assumed:
        lead += f" State {assumed} comes from the lookup for this request."
    kinds = {"lists": "custom lists", "system_lists": "system lists"}
    body = ""
    if combos:
        shown = "; ".join(f"{c['combination']}: {c['records']:,}" for c in combos[:10])
        body = (f"{_n(len(combos), 'exact combination')} of {' and '.join(kinds[c] for c in facts['columns'])}. "
                + (f"Top 10: {shown}." if len(combos) > 10 else f"{shown}."))
    elif facts["in_scope"]:
        body = "No list combinations found."
    notes = []
    if facts["unlisted"]:
        notes.append(f"{_n(facts['unlisted'], 'record')} on no list.")
    gaps, missing = [], []
    if subset:
        whole = f"all records in {place}" if place else "all records in the account"
        missing.append(f"the rest of {whole}, outside {subset}")
        facts.update(subtotal=True, missing_scope=missing[0], detail_cap=datasets.DETAIL_ROWS)
        gaps.append(f"Missing: {missing[0]}. Full record details are capped at {datasets.DETAIL_ROWS} records "
                    "per read.")
    if facts["unplaced"]:
        gaps.append(f"Left out {_n(facts['unplaced'], 'record')} with no county or state.")
    if facts["unknown_lists"]:
        gaps.append(f"{_n(facts['unknown_lists'], 'record')} came back without list names.")
    if facts["unnamed_lists"]:
        gaps.append(f"{_n(facts['unnamed_lists'], 'list')} came back as an ID with no name.")
    covered = (place or "whole account") + (f" (partial: {subset})" if subset else "")
    files = [calc.report([{"combination": c["combination"], "records": c["records"], "scope": covered}
                          for c in combos], "list-combinations")] if combos and (export or len(combos) > 10) else []
    need = "the lists and system-lists catalogs to name the list IDs" \
        if facts["unnamed_lists"] and not ev.of("lists", "system-lists") else ""
    if gaps:
        facts["missing"] = missing + [g.rstrip(".") for g in gaps[len(missing):]]
    share = {"subjects": [[c["combination"], *c["lists"]] for c in combos[:10]], "need": "any",
             "county": county, "state": state,
             "data": {"place": place or "whole account", "combinations": combos[:10]}}
    return _result(item, title, PARTIAL if gaps else DONE, _join(lead, body, *notes, *gaps, _dated(facts["as_of"])),
                   facts, need=need, files=files, share=share)


# ── overlap ──────────────────────────────────────────────────────────────────

def _sale_scope(facts):
    stats = facts["coverage"]
    total = stats["total"]
    cover = (f"complete, {stats['fetched']:,} of {_n(total, 'row')} read" if stats["complete"] else
             f"incomplete, {stats['fetched']:,} of {total:,} rows read" if type(total) is int else
             f"incomplete, {_n(stats['fetched'], 'row')} read")
    return _join(f"Window: {facts['window'] or 'not reported'}.", f"Filters: {calc.filters_text(facts['filters'])}.",
                 f"Coverage: {cover}.", _dated(facts["as_of"]))


def _diff(item, scope):
    return evidence.compare(_wanted(item), calc.sale_filters((scope or {}).get("filters")))


def _diff_text(item, diff):
    wanted = _wanted(item)
    parts = []
    if diff["missing"]:
        parts.append(f"The read wasn't limited to {calc.filters_text(diff['missing'])}.")
    for key, got in diff["different"].items():
        parts.append(f"The read used {calc.filters_text({key: got})} when "
                     f"{calc.filters_text({key: wanted[key]})} was asked for.")
    if diff["unasked"]:
        parts.append(f"The read was narrowed by {calc.filters_text(diff['unasked'])}, which wasn't asked for.")
    return " ".join(parts)


def _named(counts):
    return ", ".join(f"{name.replace('_', ' ')} ({_n(n, 'row')})" for name, n in counts.items())


_DISAGREE = {
    "missing_matches": "{n} matched in one read and not in another complete read of the same sales",
    "outside_population": "{n} matched in one read but {verb} missing from the complete read of all those sales",
    "different_population": "two complete reads of the same sales differ by {n}",
}


def _street(row):
    return str(row.get("street") or str(row.get("address") or "").split(",")[0]).strip()


# ── which property ───────────────────────────────────────────────────────────

_SUFFIXES = "st|street|rd|road|ave|av|avenue|dr|drive|ln|lane|ct|court|cir|circle|blvd|boulevard|way|pl|place|ter|" \
            "terrace|trl|trail|pkwy|parkway|hwy|highway|sq|square|loop|run|cv|cove|xing|pt|point|path|row"
_UNIT = r"(?:\b(?:apt|apartment|unit|ste|suite|bldg|building|lot|rm|room)\b\.?\s*#?\s*|#\s*)([a-z]?\d[\w-]*|[a-z])\b"
_FLAT = re.compile(rf"^(\d[\w-]*\s+(?:[\w'’.-]+\s+){{1,5}}?(?:{_SUFFIXES})\b\.?(?:\s+(?:n|s|e|w|ne|nw|se|sw)\b)?)"
                   rf"(?:\s+({_UNIT}))?\s+(.+)$", re.I)
_ZIP5 = re.compile(r"\b(\d{5})(?:-\d{4})?\b")
_LONG_STATES = sorted(address_match._STATES, key=len, reverse=True)


def _text(value):
    return " ".join(str(value).split()) if isinstance(value, (str, int)) and not isinstance(value, bool) else ""


def _city(value):
    return address_match.street_key(_text(value))


def _tail(text):
    """{city, county, state, zip} from what follows a street."""
    out, rest = {}, []
    if m := _ZIP5.search(text):
        out["zip"] = m[1]
        text = text[:m.start()] + " " + text[m.end():]
    for part in (p.strip(" .") for p in text.split(",")):
        part = re.sub(_UNIT, " ", part, flags=re.I).strip()
        if not part or part.casefold() in ("usa", "us", "united states"):
            continue
        if re.search(r"\bcounty$", part, re.I):
            out["county"] = calc.county_key(part)
            continue
        if calc.state_key(part) and (out.get("city") or rest or len(part) == 2):
            out["state"] = calc.state_key(part)
            continue
        low = part.casefold()
        name = next((s for s in _LONG_STATES if low.endswith(" " + s)), "")
        if not name and (m := re.search(r"\s([a-z]{2})$", low)) and calc.state_key(m[1]):
            name = m[1]
        if name:
            out["state"] = calc.state_key(name)
            part = part[:-len(name)].strip()
        rest.append(part)
    if rest:
        out["city"] = _city(rest[0])
    return out


def _place(address):
    """(street key, parts) of one written address."""
    address = _text(address)
    head, _, tail = address.partition(",")
    if not tail and (m := _FLAT.match(head)) and (_ZIP5.search(m[4]) or _tail(m[4]).get("state")):
        head, tail = f"{m[1]} {m[2] or ''}", m[4]
    unit = re.search(_UNIT, address, re.I)
    return address_match.street_key(re.sub(_UNIT, " ", head, flags=re.I)), \
        {"unit": unit[1] if unit else "", **_tail(tail)}


def _identity(row):
    """Which property a row is. Only its own ID and location fields count; notes and owners' addresses don't."""
    if not isinstance(row, dict):
        return evidence.identity()
    nested = row.get("address") if isinstance(row.get("address"), dict) else {}
    fields = address_match.record_fields(row)
    flat = _text(row.get("address")) or _text(row.get("full_address"))
    street = fields["street"]
    if not street and flat and "," not in flat and fields["city"]:
        cut = re.search(rf"\s+{re.escape(fields['city'])}\b", flat, re.I)
        street = flat[:cut.start()] if cut and cut.start() else ""
    if street:
        key, parts = _place(street)
        parts = {"unit": parts.get("unit", "")}
    else:
        key, parts = _place(flat)
    unit = fields["unit"]
    if unit:
        m = re.search(_UNIT, unit, re.I)
        parts["unit"] = m[1] if m else unit
    county = nested.get("county") or row.get("county")
    for name, value in (("city", _city(fields["city"])), ("state", calc.state_key(fields["state"])),
                        ("zip", fields["zip"] if fields["zip"].isdigit() else ""),
                        ("county", calc.county_key(county) if isinstance(county, str) else "")):
        if value:
            parts[name] = value
    ids = {"record": _text(row.get("uuid")) or _text(row.get("record")),
           "property": _text(row.get("dataflik_id")) or _text(row.get("property_id"))}
    return evidence.identity(ids, key, parts, ("unit",))


def _asked_for(target):
    """Which property a lookup asked for."""
    if isinstance(target, str):
        target = {"record": target}
    target = target if isinstance(target, dict) else {}
    value = _text(target.get("record")) or _text(target.get("address")) or _text(target.get("uuid"))
    uuid = _text(target.get("uuid"))
    if value and (calc._ID_LIKE.fullmatch(value) or not re.match(r"\d", value)):
        uuid, value = uuid or value, _text(target.get("address")) if target.get("record") else ""
    return _identity({"uuid": uuid, "address": value,
                      **{k: target[k] for k in ("city", "state", "zip", "county", "unit") if target.get(k)}})


def _sale_subjects(rows):
    """(names, identities), one per property however many times it sold. The first name is unique."""
    groups = {}
    for i, row in enumerate(rows):
        ident = _identity(row)
        key = _text(row.get("property_id")) or json.dumps([ident["key"], ident["parts"]], sort_keys=True) \
            if ident["key"] or row.get("property_id") else str(i)
        group = groups.setdefault(key, {"ident": ident, "row": row, "names": []})
        for name in (row.get("record"), row.get("sale")):
            if _text(name) and _text(name) not in group["names"]:
                group["names"].append(_text(name))
    groups = list(groups.values())
    idents = [g["ident"] for g in groups]

    def alone(i, name):
        return evidence.resolve(idents, _asked_for(name))[0] == i

    subjects = []
    for i, g in enumerate(groups):
        row, parts = g["row"], g["ident"]["parts"]
        street, full = _street(row), _text(row.get("address"))
        spelled = ", ".join(p for p in (street, _text(row.get("city")), " ".join(
            p for p in (calc.state_key(parts.get("state")), parts.get("zip", "")) if p)) if p)
        label = next((n for n in (street, full, spelled) if n and alone(i, n)), "") or \
            f"{full or street or 'record'} [{next(iter(g['ident']['ids'].values()), i + 1)}]"
        subjects.append(list(dict.fromkeys(n for n in (label, street, full, *g["names"]) if n)))
    return subjects, idents


def _overlap(item, ev, export):
    place = calc.place_text(item.get("county"), item.get("state"))
    title = "Sold Properties in your records" + (f", {place}" if place else "")
    wanted = _wanted(item)
    need = "complete sold-properties data" + (f" for {place}" if place else "") + \
        (f" for the last {item['last_months']} months" if item.get("last_months") else
         f" with {_span(item)}" if _span(item) else "") + f" with filters {_sale_args(item)}"

    def unknown(why, missing, facts=None, need=""):
        return _result(item, title, UNKNOWN, f"Overlap is unknown. {why}",
                       {**(facts or {}), "requested": wanted, "missing": [missing]}, need=need)

    if item.get("unresolved"):
        said = "; ".join(f"'{u}'" for u in item["unresolved"][:3])
        ask = (f"Which exact ZIP, property type, distressor, value, equity, bed, bath, year built or month range "
               f"should replace {said}, or should I drop {'it' if len(item['unresolved']) == 1 else 'them'}?")
        return unknown(f"I couldn't turn {said} into an exact Sold Properties filter, so no list is verified. {ask}",
                       f"an exact filter for {said}",
                       {"unresolved": item["unresolved"], "question": ask, "awaiting": "condition"})
    tables = ev.of("sold-properties")
    matching = [t for t in tables if _same_place(item, t.get("scope") or {})]
    if not matching:
        failed = ev.failures("sold-properties")
        why = failed[0][:250] if failed else \
            "The sales read were for another county." if tables else "No Sold Properties data came back."
        if ev.of(*MAP_SOURCES):
            why = _join(why, "SiftMap results, MLS flags and last-sale dates don't count as verified overlap.")
        return unknown(why, need, need=need)
    if not _one_market(matching):
        return unknown("Sales were read for more than one county and the request doesn't say which.",
                       "one county")
    if item.get("last_months") or item.get("months"):
        def in_time(scope):
            months = calc.sale_months(scope)
            if item.get("months"):
                return months == item["months"]
            return scope.get("last_months") == item["last_months"] and len(months) == item["last_months"]
        timed = [t for t in matching if in_time(t.get("scope") or {})]
        if not timed:
            facts, _ = calc.sold_overlap(matching[-1])
            asked = f"the last {item['last_months']} months" if item.get("last_months") \
                else calc.sale_window({"months": item["months"]})
            return unknown(f"This needs {asked} and the read covered {facts['window'] or 'another window'}.",
                           f"sales for {asked}", need=need)
        matching = timed
    fair = [t for t in matching if evidence.fits(_diff(item, t.get("scope")))]
    if not fair:
        # Explain the closest read; a countywide read for a buy box is the least informative.
        closest = min(reversed(matching), key=lambda t: (not calc.in_account_only(t.get("scope")),
                                                         sum(map(len, _diff(item, t.get("scope")).values()))))
        diff = _diff(item, closest.get("scope"))
        return unknown(_diff_text(item, diff), need,
                       {"dataset": closest.get("id"), "applied": calc.sale_filters((closest.get("scope") or {})
                                                                                   .get("filters")),
                        "scope_diff": diff}, need=need)
    scored = [(t, *calc.sold_overlap(t)) for t in fair]
    full = bool(item.get("all_months"))
    scored.sort(key=lambda s: (s[1]["overlap"] is not None,
                               bool((s[0].get("scope") or {}).get("all_months")) if full else False,
                               len(s[1]["months"]) if full else 0, s[1]["in_account_only"], s[1]["as_of"]))
    table, facts, rows = scored[-1]
    place = calc.place_text(facts["county"], facts["state"])
    title = f"Sold Properties in your records, {place}"
    group = calc.sale_group(table.get("scope"))
    peers = [s for s in scored if calc.sale_group(s[0].get("scope")) == group]
    facts["requested"] = wanted

    # Every comparable read has to agree before any one of them is trusted.
    if clashes := calc.sale_disagreements(fair):
        clash = clashes[0]
        said = _DISAGREE[clash["kind"]].format(n=_n(clash["count"], "sale"),
                                               verb="is" if clash["count"] == 1 else "are")
        facts.update(overlap=None, contradictions=clashes[:5])
        facts.pop("properties", None)
        return unknown(f"The reads disagree: {said}.", "Sold Properties reads that agree", facts)
    broken = next((s for s in peers if s[1]["conflicting"]), None)
    if broken and facts["overlap"] is not None:
        table, facts, rows = broken
        facts["requested"] = wanted
    scope = _sale_scope(facts)
    if facts["overlap"] is None:
        why = []
        if not facts["coverage"]["complete"]:
            why.append("The read didn't cover every sale.")
            why += [str(i)[:200] for i in (table.get("issues") or [])[:1]]
        if facts["unknown"]:
            why.append(f"{_n(facts['unknown'], 'sale')} had no in-my-records flag.")
        if facts["conflicting"]:
            why.append(f"{_n(facts['conflicting'], 'row')} contradicted the search"
                       + (f": outside {_named(facts['outside'])}." if facts.get("outside") else "."))
        if not facts["window"]:
            why.append("The read has no date window.")
        if facts["seen"] and not facts["conflicting"]:
            why.append(f"At least {facts['seen']:,} matched in what came back.")
        return unknown(_join(*why, scope), "a complete, consistent Sold Properties read", facts,
                       need=need if facts["unknown"] and not facts["in_account_only"] else "")
    # A row released for action has to show that it fits what was asked.
    unchecked = evidence.check_rows(rows, calc.sale_checks(wanted))["unknown"]
    if unchecked:
        facts.update(overlap=None, unverified=unchecked)
        facts.pop("properties", None)
        return unknown(f"Returned sales don't show {_named(unchecked)}, so I can't confirm they fit. {scope}",
                       f"confirmation that every sale fits {calc.filters_text(wanted)}", facts)
    market = facts.get("market_sales")
    whole = table if market is not None else next(
        (t for t, other, _ in peers if other["coverage"]["complete"] and not other["in_account_only"]), None)
    if market is None and whole is not None:
        market = facts["market_sales"] = calc.sale_coverage(whole)[0]
    if left := _excluded(item):
        facts["requested"] = wanted = {**wanted, **left}
        rows, unsure = calc.left_out(rows, left)
        if unsure:
            facts.update(overlap=None, unverified=unsure)
            facts.pop("properties", None)
            return unknown(f"Returned sales don't show {_named(unsure)}, so I can't apply "
                           f"{calc.filters_text(left)}. {scope}",
                           f"confirmation that every sale fits {calc.filters_text(left)}", facts)
        facts.update(overlap=len(rows), seen=len(rows),
                     properties=len({str(r.get("property_id") or r.get("address") or i) for i, r in enumerate(rows)}))
        facts.pop("market_sales", None)
        market = None
        if whole is not None:
            kept, unsure = calc.left_out(calc._distinct(whole.get("rows") or [], "sold-properties"), left)
            if not unsure:
                market = facts["market_sales"] = len(kept)
        group = json.dumps([group, left], sort_keys=True)
        scope = _join(scope, f"Removed from those rows: {calc.filters_text(left)}.")
    n = facts["overlap"]
    if market is not None:
        lead = f"{n:,} of {_n(market, 'investor sale')} {'is' if n == 1 else 'are'} in your records."
    else:
        lead = f"{_n(n, 'investor sale')} {'is' if n == 1 else 'are'} in your records."
    if n and facts["properties"] != n:
        lead += f" Those cover {_n(facts['properties'], 'property', 'properties')}."
    if rows:
        lead += " " + "; ".join(str(r.get("address") or "address missing") for r in rows[:5]) \
            + (f"; and {n - 5:,} more." if n > 5 else ".")
    short = full and not (table.get("scope") or {}).get("all_months")
    if short:
        scope = _join(scope, "I couldn't confirm that this is the full available history.")
        facts.update(short_window=True, missing=["the full available history"])
    keep = ("address", "zip", "county", "state", "sale_date", "sale_amount", "property_type_group", "distressors")
    files = []
    if rows and export:
        files = [calc.report([{**{k: r[k] for k in keep if k in r}, "window": facts["window"],
                               "source": "Sold Properties"} for r in rows], "sold-overlap")]
    facts["count"] = n
    subjects, identities = _sale_subjects(rows)
    share = {"subjects": subjects, "identities": identities, "need": "all", "addresses": True,
             "county": facts["county"], "state": facts["state"],
             "data": {"place": place, "window": facts["window"], "filters": wanted,
                      "sales": [{k: r[k] for k in ("sale", "address", "zip", "sale_date", "sale_amount") if k in r}
                                for r in rows]}}
    if rows and not short:
        facts["ref"] = evidence.reference("overlap", group, sorted(calc.sale_id(r) for r in rows))
    return _result(item, title, PARTIAL if short else DONE, _join(lead, scope), facts, files=files,
                   need=need if short else "", share=share)


# ── buy box ──────────────────────────────────────────────────────────────────

def _box_tool(finding):
    tool = finding.get("tool") or ""
    if tool:
        return tool if tool in BOX_SKILLS.values() else ""
    label = str(finding.get("source") or "").casefold().replace("_", " ").replace("-", " ")
    return {"buy box": "buy_box", "market analysis": "market_analysis",
            "the market analysis": "market_analysis"}.get(label, "")


def _box_mismatch(item, box):
    if not _same_place(item, box):
        return f"the result was for {calc.place_text(box['county'], box['state'])}"
    if item.get("property_types") and box.get("property_types") != item["property_types"]:
        return "the result used a different property type"
    if (box.get("one_zip") or "") != (item.get("zip") or ""):
        return f"the result covered only ZIP {box['one_zip']}" if box.get("one_zip") else \
            f"the result wasn't limited to ZIP {item['zip']}"
    if item.get("last_months") and box.get("months") != item["last_months"]:
        return f"the result didn't cover the last {item['last_months']} months"
    return ""


def _window_months(window):
    found = re.findall(r"(\d{4})-(\d{2})", window)
    if len(found) != 2:
        return None
    (y1, m1), (y2, m2) = ((int(y), int(m)) for y, m in found)
    return (y2 - y1) * 12 + m2 - m1 + 1


def _buy_box(item, ev, export):
    place = calc.place_text(item.get("county"), item.get("state"))
    title = f"Buy box for {place}" if place else "Buy box"
    rejected, failed, waiting = [], [], bool(item.get("choice"))
    for f in reversed(ev.findings):
        tool = _box_tool(f)
        if not tool:
            continue
        facts = f.get("facts")
        if not f.get("ok"):
            waiting = waiting or isinstance(facts, dict) and bool(facts.get("needs_type"))
            failed.append(str(f.get("error") or "The buy box run failed.")[:250])
            continue
        if waiting and not item.get("property_types"):
            break  # An older result doesn't answer a choice that is still open.
        box = calc.buy_box_result(facts, as_of=f.get("as_of") or "", tool=tool)
        if box is None:
            rejected.append("the buy box result had no usable scope, window, date or matching criteria")
            continue
        box["months"] = _window_months(box["window"])
        if issue := _box_mismatch(item, box):
            rejected.append(issue)
            continue
        where = calc.place_text(box["county"], box["state"])
        text = _join(f"{', '.join(box['property_types'])}, from {_n(box['investor_sales'], 'investor sale')}, "
                     f"{box['window']}.", f"{box['summary'][:1].upper()}{box['summary'][1:]}." if box["summary"] else "",
                     f"Result returned {calc.day(box['as_of'])}.")
        criteria = box.pop("criteria")
        box.update(zips=criteria["zips"], options=len(criteria["options"]),
                   ref=evidence.reference("buy_box", calc.county_key(box["county"]), box["state"], box["window"],
                                          criteria))
        share = {"subjects": [[z] for z in criteria["zips"]] or [[calc.county_key(box["county"])]],
                 "need": "all", "county": box["county"], "state": box["state"], "criteria": criteria,
                 "data": {"place": where, "window": box["window"], "summary": box["summary"], **criteria}}
        return _result(item, f"Buy box for {where}", DONE, text, box, share=share)
    tables = ev.of("sold-properties")
    typeless = waiting or not item.get("property_types")
    whole = [t for t in tables if calc.countywide_sales(t)]
    if not item.get("county") and not _one_market(whole):
        whole = []
    for t in reversed(whole):
        scope = t["scope"]
        box = {"source": "sold-properties", "dataset": t.get("id"), "county": scope["county"],
               "state": calc.state_key(scope["state"]), "window": calc.sale_window(scope),
               "months": scope.get("last_months"), "as_of": t["as_of"], "investor_sales": len(t["rows"]),
               "property_types": calc.property_types((scope.get("filters") or {}).get("property_types")),
               "filters": dict(scope.get("filters") or {})}
        if issue := _box_mismatch(item, box):
            rejected.append(issue)
            continue
        if box["property_types"] and not item.get("property_types"):
            rejected.append(f"the sales read were limited to {', '.join(box['property_types'])}, "
                            "which wasn't asked for")
            continue
        profile = calc.sold_profile([t], "buy box and list combination").removeprefix("Buy box: ")
        if not profile:
            continue
        # A profile describes sales. It has no criteria a search or a teammate could act on.
        missing = (["your choice of property type"] if typeless else []) + \
            ["usable buy box criteria from the buy box skill"]
        box.update(summary=profile, research_only=True, missing=missing,
                   **({"awaiting": "property_type"} if typeless else {}))
        text = _join(f"Partial research only. Profile of {_n(len(t['rows']), 'countywide investor sale')}, "
                     f"{box['window']}.", f"Filters: {calc.filters_text(box['filters'])}.", profile,
                     _dated(t["as_of"]), failed[0] if failed and not waiting else "",
                     f"The buy box is still open and needs {' and '.join(missing)}.")
        need = _box_need(item, ev, place) if not (typeless or failed) and _box_skill(ev) else ""
        return _result(item, f"Buy box for {calc.place_text(box['county'], box['state'])}", PARTIAL, text, box,
                       need=need)
    if waiting:
        return _result(item, title, PENDING, "Waiting on your choice of property type.",
                       {"awaiting": "property_type", "missing": ["your choice of property type"]})
    if failed:
        return _result(item, title, BLOCKED, f"No buy box. {failed[0]}")
    why = f"Not built: {rejected[0]}." if rejected else "Not built. There is no countywide buy box result."
    if not rejected and any(calc.in_account_only(t.get("scope")) for t in tables):
        why += " The sales already in your records are too narrow to build one from."
    return _result(item, title, PENDING, why, need=_box_need(item, ev, place))


def _box_skill(ev):
    from .runner import skill_was_requested  # runner imports objectives, which imports this module.

    said = ev.a.payload.get("original") or ev.a.payload.get("text") or ev.a.goal.get("objective", "")
    return "buy-box" in ev.team().get(ev.owner, set()) and skill_was_requested(said, "buy-box")


def _box_need(item, ev, place):
    where = f" for {place}" if place else ""
    if _box_skill(ev):
        return f"a countywide buy box result{where} from the buy_box skill"
    if item.get("zip") or ev.failures("sold-properties"):
        return ""
    span = f"last_months {item['last_months']}" if item.get("last_months") else 'months "all"'
    only = f" and only filters property_types '{','.join(item['property_types'])}'" \
        if item.get("property_types") else " and no filters"
    return f"a separate complete sold-properties read{where} with {span}{only} as partial research for the buy box"


# ── map search ───────────────────────────────────────────────────────────────

def _map_places(table):
    scope = table.get("scope") or {}
    query = scope.get("query") if isinstance(scope.get("query"), dict) else {}
    applied = scope.get("applied") if isinstance(scope.get("applied"), dict) else {}
    places = [query] if query.get("county") else []
    places += [{"county": a.get("search") or a.get("name"), "state": a.get("state")}
               for a in applied.get("addresses") or []
               if isinstance(a, dict) and str(a.get("type") or "").casefold() == "county"]
    return places


def _map_fits(item, table):
    if not item.get("county"):
        return True
    places = _map_places(table)
    if places:
        return all(calc.county_key(str(p.get("county") or "").split(",")[0]) == calc.county_key(item["county"])
                   and (not item.get("state") or not p.get("state")
                        or calc.state_key(p["state"]) == calc.state_key(item["state"])) for p in places)
    rows = table.get("rows") or []
    return bool(rows) and all(calc.in_place(r, item["county"], item.get("state", "")) for r in rows)


def _map_search(item, ev, export):
    place = calc.place_text(item.get("county"), item.get("state"))
    title = f"SiftMap search in {place}" if place else "SiftMap search"
    need = "complete siftmap data" + (f" for {place}" if place else "")
    tables = [t for t in ev.of(*MAP_SOURCES) if _map_fits(item, t)]
    done = [t for t in tables if not t.get("issues")]
    if not done:
        failed = ev.failures(*MAP_SOURCES) + [str(i) for t in tables for i in t.get("issues") or []]
        return _result(item, title, BLOCKED if failed else PENDING,
                       _join("No SiftMap results.", failed[0][:250] if failed else ""), need=need)
    chosen = next((c for c in reversed(ev.a.calculations()) if c[0].get("base") in MAP_SOURCES
                   and any(t["id"] in str(c[0]["dataset"]) for t in done)), None)
    if chosen:
        facts, rows, _ = chosen
        used = [t for t in done if t["id"] in str(facts["dataset"])]
        text = calc.summary(facts, "SiftMap properties")
        evidence = {k: v for k, v in facts.items() if k != "preview_only"}
    else:
        used = done[-1:]
        rows = used[0]["rows"]
        text = f"{_n(len(rows), 'SiftMap property', 'SiftMap properties')}."
        evidence = {"dataset": used[0]["id"], "selected": len(rows)}
    scope = used[0].get("scope") or {}
    applied = scope.get("applied") if isinstance(scope.get("applied"), dict) else {}
    query = scope.get("query") if isinstance(scope.get("query"), dict) else {}
    filters = applied.get("filters") or {k: v for k, v in query.items() if k not in ("county", "state")}
    evidence = {**evidence, "source": used[0]["source"], "scope": scope, "as_of": used[0].get("as_of", "")}
    files = [calc.report(rows, "siftmap")] if rows and export else []
    where = (_map_places(used[0]) or [item])[0]
    county = str(where.get("county") or "").split(",")[0]
    share = {"subjects": [[calc.county_key(county)]] if county else [], "need": "any", "county": county,
             "state": where.get("state") or item.get("state", ""),
             "exact": calc.map_filter(applied) if applied else None,
             "data": {"search": applied or query, "selected": len(rows)}}
    return _result(item, title, DONE, _join(text, f"Filters: {calc.filters_text(filters)}.",
                                            _dated(evidence["as_of"])), evidence, files=files, share=share)


# ── actions ──────────────────────────────────────────────────────────────────

def _upstream(item, done):
    return done.get(item.get("depends_on"))


def _writes(ev, actions=(), tools=()):
    return [r for r in ev.a.reads if r.get("write") and (r.get("action") in actions or r.get("tool") in tools)]


def _status(item, ev, done):
    target = item.get("target", "")
    title = f"Status update to {target.title()}" if target else "Status update"
    source = _upstream(item, done)
    if source is None:
        return _result(item, title, BLOCKED, "Nothing changed. There is no verified list.")
    verdict, why = evidence.gate(source)
    if verdict == "held":
        facts = {"waiting_on": source["id"], "missing": why}
        if source["evidence"].get("overlap") is None:
            return _result(item, title, BLOCKED, "Nothing changed. The overlap is unknown, so there is no verified "
                           f"list. Missing: {why}.", facts)
        return _result(item, title, PENDING, f"Nothing changed. The list is incomplete. Missing: {why}.", facts)
    if verdict == "empty":
        return _result(item, title, NOT_NEEDED, "No matching rows to update. Nothing changed.",
                       {"overlap": 0, "dataset": source["evidence"]["dataset"]})
    n = source["evidence"]["count"]
    subjects = source["share"]["subjects"]
    changed, stray = set(), False
    for w in _writes(ev, actions={"set-status"}):
        if not w.get("committed"):
            continue
        sent, back = w.get("records") or [], w.get("returned") or []
        writes = [{"asked": _asked_for(r), "got": back[n] if len(back) == len(sent) else None}
                  for n, r in enumerate(sent)]
        hits, _ = evidence.attribute(source["share"].get("identities") or [], writes)
        if not sent or sum(map(len, hits.values())) != len(sent) \
                or target and evidence.words(w.get("status")) != evidence.words(target):
            stray = True
            continue
        changed.update(hits)
    if len(changed) == len(subjects):
        return _result(item, title, DONE, f"Updated {_n(len(changed), 'record')}.",
                       {"changed": len(changed), "ref": source["evidence"].get("ref", "")})
    if changed or stray:
        return _result(item, title, PARTIAL if changed else UNKNOWN,
                       f"{len(changed):,} of {_n(len(subjects), 'record')} confirmed updated."
                       + (" A status change ran that I couldn't match to this list and status." if stray else ""),
                       {"changed": len(changed), "unmatched": stray})
    # The shared account client only previews a status change, and no installed skill commits one.
    return _result(item, title, BLOCKED, f"Nothing changed. No installed skill can change a record's status, "
                   f"so {_n(n, 'match', 'matches')} still {'needs' if n == 1 else 'need'} updating.",
                   {"capability": False})


def _held_back(item, ev, done, title, what):
    source = _upstream(item, done)
    verdict, why = evidence.gate(source, choice=bool(item.get("choice")))
    if verdict == "empty":
        return _result(item, title, NOT_NEEDED, f"No matching rows for {what}. Nothing was sent.",
                       {"overlap": 0, "dataset": source["evidence"].get("dataset")})
    if verdict == "held":
        facts = {"waiting_on": source["id"], "missing": why}
        detail = f" Missing: {why}." if source["evidence"].get("missing") else ""
        if source["status"] == PARTIAL and source["evidence"].get("count") == 0:
            return _result(item, title, PENDING, f"Nothing was sent. No matches in what was read.{detail}", facts)
        return _result(item, title, BLOCKED, f"Nothing was sent. It depends on: {source['title']} "
                       f"({source['status']}).{detail}", facts)
    if verdict == "choice":
        return _result(item, title, PENDING, "Waiting for your choice. Nothing was sent.", {"awaiting": "choice"})
    return None


_ALIASES = {"audit": ("audit", "review", "investigate"), "filter": ("filter", "preset", "search"),
            "advise": ("advise", "advice", "recommend", "suggest", "opinion", "feedback")}
_ADDRESS = re.compile(
    r"\b\d{1,6}[a-z]?\s+(?:(?!(?:the|from|on|in|of|my|our|your|and|to|by|that|with|for|sales?|records?|leads?|"
    r"propert(?:y|ies)|deals?|zips?|months?|matches|homes?|houses?)\b)[\w'’.-]+\s+){1,4}?"
    r"(?:st|street|rd|road|ave|avenue|dr|drive|ln|lane|ct|court|cir|circle|blvd|boulevard|way|pl|place|ter|"
    r"terrace|trl|trail|pkwy|parkway|hwy|highway)\b", re.I)


_ADVICE = re.compile(r"\b(?:advi[cs]e|recommend\w*|suggest\w*|opinion|feedback|thoughts|weigh in|brainstorm\w*|"
                     r"coach\w*|strategi[sz]e|input on)\b", re.I)
_VERIFY = re.compile(r"\b(?:audit\w*|investigat\w*|inspect\w*|verif\w*|validat\w*|check\w*|look up|confirm\w*|"
                     r"research\w*|skip ?trac\w*|comp|underwrit\w*)\b", re.I)
# Reads that show work on one account record. Finding its address or rereading the sale doesn't.
_RECORD_PROOF = {
    "kind": "records",
    "reads": ["record", "record-notes", "record-log", "record-fields", "record-cards", "record-tasks",
              "record-documents"],
    "datasets": sorted(datasets.LOCATIONS), "tools": ["datasift_record_lookup"],
    "how": "Read each record live with datasift_account. Start with the record action for its full address, "
           "then use the uuid it returns for record-notes, record-log or record-tasks. For more than a few, one "
           "records read_dataset covering them also counts.",
}
_SET_PROOF = {"kind": "set", "reads": ["records", "record-count", "map-search", "sold-properties", "market-finder"],
              "datasets": sorted(datasets.LOCATIONS | datasets.COUNTY_SETS | MAP_SOURCES), "tools": [],
              "how": "Read the underlying data live before answering."}
_NO_LOOKUPS = re.compile(
    r"\b(?:no|without|skip|avoid|(?:don['’]?t|do not|never)\s+(?:do|run|make|perform|use))\s+"
    r"(?:(?:doing|running|making|performing|using)\s+)?(?:(?:any|more|further|additional|new|extra|live|account|"
    r"crm|datasift)\s+)*(?:look[- ]?ups?|(?:live|account|crm|datasift) (?:reads?|data|access|pulls?)|"
    r"(?:more|further|additional|extra|new) (?:reads?|pulls?|searches))\b"
    r"|\b(?:don['’]?t|do not|never|without)\s+(?:look(?:ing)? (?:anything |them |it |those |these )?up|"
    r"(?:access(?:ing)?|open(?:ing)?|pull(?:ing)?|read(?:ing)?|check(?:ing)?|quer(?:y|ying))\s+"
    r"(?:(?:the|my|our|any|those|these|live|actual|individual)\s+)*(?:crm|account|records|datasift|live data))\b"
    r"|\bstay out of (?:the |my |our )?(?:crm|account|datasift)\b", re.I)


def _offline(assignment):
    """Whether the operator ruled out live lookups for this work."""
    payload = assignment.payload
    said = [assignment.goal.get("objective"), payload.get("text"), payload.get("original"), payload.get("asked"),
            *(payload.get(k) and " ".join(map(str, payload[k])) for k in ("additions", "questions", "feedback"))]
    return bool(payload.get("no_lookups")) or any(_NO_LOOKUPS.search(str(s)) for s in said if s)


def _scope_of(payload):
    """Whose evidence this is: the operator, the account and the connection."""
    return origin.scope(payload)


def _mode(item):
    """What completes this transfer. Only the operator's wording decides; records default to verification."""
    if item["kind"] == "filter":
        return evidence.ADVISE  # A saved filter is proven separately, by its committed write.
    said = item.get("purpose", "")
    if item.get("audit") or _VERIFY.search(said):
        return evidence.VERIFY
    if _ADVICE.search(said) or item.get("advice"):
        return evidence.ADVISE
    return evidence.VERIFY if item.get("depends_on") == "overlap" else evidence.ADVISE


def _binding(item, done, payload=None):
    """(binding, aliases, share) for the transfer this outcome asks for."""
    source = _upstream(item, done) or {"evidence": {}, "share": {}}
    share = source["share"]
    task = item.get("purpose", "")
    if item["kind"] == "filter":
        purpose, aliases, task = "filter", _ALIASES["filter"], "prepare a SiftMap filter preview from this result"
    else:
        purpose = "audit" if item.get("audit") else task
        aliases = _ALIASES["audit"] if item.get("audit") else _ALIASES["advise"] if _mode(item) == evidence.ADVISE \
            and _ADVICE.search(task) else ()
        if item.get("audit") and not re.search(r"\baudit", task, re.I):
            task = "audit"
    ref = source["evidence"].get("ref") or evidence.reference(item.get("depends_on") or item["id"],
                                                              source["evidence"].get("dataset"), share.get("data"))
    proof = _RECORD_PROOF if share.get("addresses") else _SET_PROOF
    verify = _mode(item) == evidence.VERIFY
    idents = share.get("identities") if verify else None
    if idents and item.get("chosen"):
        idents = [dict(i) for i in idents]
        for label, chosen in item["chosen"].items():
            for n, names in enumerate(share.get("subjects", ())):
                if names and names[0] == label and not idents[n]["ids"].get("record"):
                    idents[n].update(ids={**idents[n]["ids"], "record": chosen}, chosen=True)
    binding = evidence.bind(item["id"], item["to"], purpose, ref, share.get("subjects", ()),
                            need=share.get("need", "all"), data=share.get("data"), mode=_mode(item), task=task,
                            proof=proof if verify else None, identities=idents,
                            scope=_scope_of(payload or {}))
    if (payload or {}).get("task_id"):
        binding["sealed"] = True  # Work on the bus only accepts reads the runtime stamped.
    return binding, aliases, share


# ── finding a property in text ───────────────────────────────────────────────

_SPELLINGS = {}
for _long, _short in address_match._SUFFIX.items():
    _SPELLINGS.setdefault(_short, {_short}).add(_long)


def _spelled(key):
    return r"[\s.,'’-]+".join("(?:" + "|".join(sorted(_SPELLINGS.get(w, {w}), key=len, reverse=True)) + r")"
                              if w in _SPELLINGS else re.escape(w) for w in key.split())


_STATE_WORD = r"(?-i:" + "|".join(s.upper() for s in address_match._STATES.values()) + r")|" + \
              "|".join(_LONG_STATES)


def _after(text, at, idents):
    """(end, parts) for the unit and locality written right after a street in running text."""
    parts = {}

    def take(pattern):
        nonlocal at
        m = re.compile(pattern, re.I).match(text, at)
        if m:
            at = m.end()
        return m
    if m := take(rf"\s*,?\s*{_UNIT}"):
        parts["unit"] = m[1]
    cities = sorted({i["parts"]["city"] for i in idents if i["parts"].get("city")}, key=len, reverse=True)
    known_city = "|".join(map(_spelled, cities))
    place = r"((?-i:[A-Z][a-z'’.-]+)(?: (?-i:[A-Z][a-z'’.-]+)){0,2})"
    ahead = rf"(?=\s*,?\s*(?:(?:{_STATE_WORD})\b|\d{{5}}\b))"
    if m := take(rf"\s*(?:,|\bin\b)\s*({place})\s+county\b"):
        parts["county"] = calc.county_key(m[1])
    elif known_city and (m := take(rf"\s*(?:,|\(|\bin\b)?\s*\b({known_city})(?![\w-])")):
        parts["city"] = _city(m[1])
    elif m := take(rf"\s*(?:,|\(|\bin\b)\s*{place}{ahead}"):
        parts["city"] = _city(m[1])
    if m := take(rf"\s*(?:,|\(|\bin\b)?\s*\b({_STATE_WORD})\b"):
        parts["state"] = calc.state_key(m[1])
    if m := take(r"\s*,?\s*\(?(\d{5})(?:-\d{4})?\b"):
        parts["zip"] = m[1]
    return at, parts


def _locate(binding, text):
    """[(start, end, index | None, fits)] for every property named in `text`."""
    idents, subjects = binding.get("identities") or [], binding.get("subjects") or []
    text, spots = str(text or ""), []

    def free(a, b):
        return not any(a < y and x < b for x, y, *_ in spots)

    def add(a, b, fits):
        spots.append((a, b, fits[0] if len(fits) == 1 else None, fits))
    for i, names in enumerate(subjects):  # Labels made unique with an ID.
        if names and names[0].endswith("]"):
            for m in re.finditer(re.escape(names[0]), text, re.I):
                add(m.start(), m.end(), [i])
    for key in sorted({i["key"] for i in idents if i.get("key")}, key=len, reverse=True):
        for m in re.finditer(rf"(?<![\w-]){_spelled(key)}(?![\w-])", text, re.I):
            if free(m.start(), m.end()):
                end, parts = _after(text, m.end(), idents)
                add(m.start(), end, evidence.candidates(idents, evidence.identity(None, key, parts, ("unit",))))
    for m in _ADDRESS.finditer(text):
        if free(m.start(), m.end()):
            add(m.start(), _after(text, m.end(), idents)[0], [])
    for i, ident in enumerate(idents):
        names = [v for v in ident["ids"].values() if not v.isdigit()]
        names += [n for n in subjects[i][1:] if not re.match(r"\d", n) and len(n) > 1]
        for name in names:
            for m in re.finditer(rf"(?<![\w-]){re.escape(name)}(?![\w-])", text, re.I):
                if free(m.start(), m.end()):
                    add(m.start(), m.end(), [i])
    return sorted(spots, key=lambda s: s[0])


def _pick(binding, name):
    idents = binding.get("identities") or []
    for i, names in enumerate(binding.get("subjects") or []):
        if names and evidence.words(names[0]) == evidence.words(name):
            return i
    return evidence.resolve(idents, _asked_for(name))[0]


# What people say about a record and what the record calls it.
_TERMS = {
    "followup": ["follow up", "follow ups", "followup", "followups", "followed up", "following up", "follow through",
                 "callback", "callbacks", "call back", "call backs", "called back", "calling back", "outreach",
                 "contact", "contacts", "contacted", "contacting", "touch", "touches", "touchpoint", "touchpoints",
                 "reached out", "reach out", "reaching out"],
    "call": ["call", "calls", "called", "calling", "phone call", "phone calls", "predictivecall", "dialed", "dials",
             "dial", "phoned"],
    "text": ["sms", "text", "texts", "texted", "texting", "text message", "text messages"],
    "voicemail": ["voicemail", "voicemails", "rvm"],
    "mail": ["directmail", "direct mail", "mail", "mailer", "mailers", "mailed"],
    "task": ["task", "tasks", "todo", "to do", "to dos", "reminder", "reminders", "next step", "next steps"],
    "note": ["note", "notes", "message", "messages", "comment", "comments"],
    "activity": ["activity", "activities", "log", "logs", "event", "events", "history", "activity log"],
    "owner": ["owner", "owners", "owned", "owns", "ownership", "owner of record"],
    "company": ["llc", "company", "corporation", "corp", "inc", "entity", "business"],
    "assignee": ["assignee", "assigned", "assignment", "assigned to", "rep", "unassigned"],
    "board": ["board", "boards", "card", "cards", "pipeline", "siftline", "pipeline card", "pipeline cards"],
    "document": ["document", "documents", "attachment", "attachments"],
    "field": ["custom field", "custom fields"],
    "seller": ["seller", "sellers", "homeowner", "home owner", "lead", "prospect"],
}
# What a recorded call or text did. Each is its own fact.
_STATES = {
    "made": ["made", "placed", "attempted", "outbound", "outgoing", "dialed out"],
    "answered": ["answered", "connected", "picked up"],
    "missed": ["missed"],
    "unanswered": ["unanswered", "no answer", "not answered"],
    "received": ["received", "inbound", "incoming", "replied", "responded"],
    "accepted": ["accepted"], "refused": ["refused", "rejected", "declined"],
    "sent": ["sent"], "canceled": ["canceled", "cancelled"],
    "failed": ["failed"],
    "delivered": ["delivered"],
}
_ASIDES = ("@seller", "@activity")


def _reading(binding):
    if (binding.get("proof") or {}).get("kind") != "records":
        return {}
    return {"find": lambda text: [s[:3] for s in _locate(binding, text)],
            "pick": lambda name: _pick(binding, name), **_READING}


# Notes speak loosely, so a note about a call can answer a claim about follow-up. The note is quoted as written.
_LOOSE = {**{k: v for k, v in _TERMS.items() if k not in ("call", "text", "voicemail")},
          "followup": _TERMS["followup"] + _TERMS["call"] + _TERMS["text"] + _TERMS["voicemail"]}
_READING = {"vocabulary": _TERMS, "states": _STATES, "frame": _ASIDES, "loose": _LOOSE}


# ── what a read shows ────────────────────────────────────────────────────────

# action: (one, many, default page size, largest page the client asks for, arguments that narrow it)
_LISTS = {
    "record-notes": ("note", "notes", 25, None, ()),
    "record-log": ("activity", "activities", 50, 100, ()),
    "record-fields": ("custom field", "custom fields", 1000, 1000, ()),
    "record-cards": ("pipeline card", "pipeline cards", 100, 100, ()),
    "record-tasks": ("task", "tasks", 100, 100, ("completed",)),
    "record-documents": ("document", "documents", 50, 100, ()),
}
_PAGING = {"record", "limit", "offset"}
_HIDDEN = re.compile(r"(?:^|_)(?:uuid|id|url|link|phone|phones|email|emails|latitude|longitude|created|updated|"
                     r"author|first_name|last_name|full_name|owner_name|mailing\w*|avatar|color|image|photo|"
                     r"account|operator|apn|parcel)(?:_|$)",
                     re.I)
_PLACE_KEYS = {"record", "address", "full_address", "street", "city", "state", "zip", "zip5", "county", "unit",
               "postal_code", "card", "query", "found", "exit_code", "ok", "errors", "retrieved_at",
               "other_matches", "raw_detail", "neighborhood"}
_FINE = re.compile(r"\b(?:no (?:issues?|problems?|concerns?)|all (?:clear|good|set|caught up)|up to date|"
                   r"caught up|on track|nothing (?:outstanding|pending|overdue))\b", re.I)
_HERE = "on the record"
_STAMP = re.compile(r"\d{4}-\d\d-\d\d")


def _label(value):
    if isinstance(value, dict):
        return _text(value.get("title") or value.get("label") or value.get("name"))
    return _text(value)


def _finished(task):
    """True done, False open, None unknown. DataSift writes a completion time, or null while open."""
    said = set()
    for key in ("completed", "completed_at", "is_completed"):
        if key in task:
            value = task[key]
            if isinstance(value, bool):
                said.add(value)
            elif value is None and key != "is_completed":
                said.add(False)
            elif isinstance(value, str) and _STAMP.match(value):
                said.add(True)
            else:
                return None
    return said.pop() if len(said) == 1 else None


def _tally(of, n, state="", *, exact=True, many="", **more):
    return {"t": "count", "of": of, "many": many or of + "s", "state": state, "n": n, "exact": exact,
            **{k: v for k, v in more.items() if v not in (None, "")}}


def _nothing():
    return {"typed": [], "clear": None}


def _int(value):
    return value if type(value) is int and value >= 0 else None


_ATTEMPTS = {"predictivecall_attempts": ("call attempt", "call"), "sms_attempts": ("text attempt", "text"),
             "rvm_attempts": ("voicemail attempt", "voicemail"), "directmail_attempts": ("mail attempt", "mail")}


def _all_done(n):
    return "the only task is marked complete" if n == 1 else f"all {_n(n, 'task')} completed"


def _task_counts(total, left, late=None, keys=("tasks total", "tasks incomplete"), done=None):
    """Typed task counts and (clear, basis) from a record's own counters."""
    total, left, late, done = _int(total), _int(left), _int(late), _int(done)
    if total is not None and left is not None and left > total:
        return [], None, ""
    if done is not None and total is not None:
        if done > total or left is not None and done + left != total:
            return [], False if left or late else None, ""  # The counters disagree with each other.
        left = total - done
    out, base = [], {"many": "tasks", "primary": True}
    if total is not None:
        out.append(_tally("task", total, key=keys[0], where=_HERE, **base))
    if left is not None:
        out.append(_tally("task", left, "open", key=keys[1], total=total, where=_HERE, **base))
        if total is not None:
            out.append(_tally("task", total - left, "done", total=total, **base))
    if late is not None:
        out.append(_tally("task", late, "overdue", key="tasks overdue", total=total, where=_HERE, **base))
    if left or late:
        return out, False, ""
    if total and left == 0:
        return out, True, _all_done(total)
    return out, None, ""


def _facts_of(row):
    """Typed facts, and whether they show a clean record, from every field of one record."""
    flat = datasets.flatten({k: v for k, v in row.items() if k not in _PLACE_KEYS and not _HIDDEN.search(k)})
    flat.update({k: v for k, v in row.items() if k not in _PLACE_KEYS and k not in datasets._PEOPLE
                 and k not in datasets._NOISE and isinstance(v, (str, int, float, list))})
    facts, clear, basis = _task_counts(flat.pop("tasks_total", None), flat.pop("tasks_incomplete", None),
                                       flat.pop("tasks_overdue", None), done=flat.pop("tasks_complete", None))
    owner = row.get("owner") if isinstance(row.get("owner"), dict) else {}
    company = flat.pop("owner_is_company", None)
    if owner.get("company") or owner.get("type") == "company" or company is True:
        facts.append({"t": "value", "field": "owner type", "value": "company"})
    elif _text(owner.get("type")) or company is False:
        facts.append({"t": "value", "field": "owner type", "value": _text(owner.get("type")) or "person"})
    if "assigned_to" in row or any(k.startswith("assigned_to") for k in flat):
        on = bool(row.get("assigned_to")) or any(v for k, v in flat.items() if k.startswith("assigned_to"))
        facts.append({"t": "flag", "field": "assignee", "on": on, "key": "assigned to",
                      "raw": "set" if on else "none",
                      "says": "Someone is assigned to the record" if on else "No one is assigned to the record"})
    for key, value in flat.items():
        if _HIDDEN.search(key) or value in (None, "") or key in _PLACE_KEYS or key.startswith("assigned_to") \
                or key in ("owner_type", "owner_company"):
            continue
        name = key.replace("_", " ")
        short = key.removeprefix("outreach_")
        if short in _ATTEMPTS and _int(value) is not None:
            of, also = _ATTEMPTS[short]
            facts.append(_tally(of, value, key=name, where=_HERE, also=[also], states=sorted(_STATES),
                                same=["made", "sent"]))
            continue
        if isinstance(value, list):
            labels = list(filter(None, map(_label, value)))
            facts += [{"t": "value", "field": name, "value": v[:120], "multi": True} for v in labels]
        elif isinstance(value, bool):
            facts.append({"t": "flag", "field": name, "on": value, "raw": str(value).lower(),
                          "says": f"{name}: {'yes' if value else 'no'}"})
        elif isinstance(value, (int, float)):
            facts.append({"t": "value", "field": name, "value": value})
        elif isinstance(value, str) and not calc._ID_LIKE.fullmatch(value) or \
                isinstance(value, str) and value.isdigit():
            facts.append({"t": "value", "field": name, "value": value[:160]})
    return {"typed": facts, "clear": clear, **({"basis": basis} if basis else {})}


def _cover(cover, whole, seen, of, many, only=""):
    cover = dict(cover) if cover else evidence.coverage(seen, why="" if whole else
                                                        "the read stopped before the end of the list")
    if only:
        cover["only"] = only
    return {**cover, "of": of, "many": many}


def _tasks_seen(items, whole=True, only=None, cover=None):
    """Counts and verdict over every task. `only` is the completed filter the read used."""
    today = date.today().isoformat()
    n = {"open": 0, "done": 0, "unknown": 0, "overdue": 0}
    rows = []
    for t in items:
        state = _finished(t)
        if only is not None:
            state = only if state is None and not any(k in t for k in ("completed", "completed_at")) else state
            if state is not only:
                state = None  # The row contradicts the filter it came back under.
        due = str(t.get("due_date") or "")[:10]
        due = due if _STAMP.fullmatch(due) else ""
        name = "unknown" if state is None else "done" if state else "open"
        n[name] += 1
        fact = {"t": "item", "of": "task", "state": name,
                "title": (_text(t.get("title")) or _text(t.get("name")))[:120]}
        raw = next((k for k in ("completed", "completed_at", "is_completed") if k in t), "")
        if raw and state is not None:
            fact["raw"] = f"{raw}: {t[raw] if isinstance(t[raw], str) else json.dumps(t[raw])}"
        if due and name == "open":
            fact["due"] = due
            if due < today:
                fact["late"] = True
                n["overdue"] += 1
        rows.append(fact)
    size = len(rows)
    scope = "" if only is None else "done" if only else "open"
    cover = _cover(cover, whole, size, "task", "tasks", scope)
    full, sure = cover["complete"], cover["complete"] and not n["unknown"]
    base = {"many": "tasks", "primary": True, "where": _HERE}
    total = size if full and only is None else None
    facts = []
    if only is None:
        facts.append(_tally("task", size, exact=full, key="tasks total", **base))
    for state in ("open", "done", "overdue"):
        if scope and state != scope and not (scope == "open" and state == "overdue"):
            continue
        if state == "overdue" and not n["overdue"] and not any(r.get("due") for r in rows):
            continue
        if sure or n[state]:
            facts.append(_tally("task", n[state], state, exact=sure, total=total, key=f"tasks {state}", **base))
    if n["unknown"]:
        facts.append(_tally("task", n["unknown"], "unknown", exact=full, total=total, **base))
    seen = {"typed": facts + rows, "cover": cover, "clear": None}
    if n["open"]:
        seen.update(clear=False, observed=f"{'' if sure else 'At least '}{_n(n['open'], 'task')} still open.")
    elif not size and full and only is not True:
        seen["observed"] = "No open tasks are on the record." if only is False else "No tasks are on the record."
    elif size and sure and only is None:
        seen.update(clear=True, basis=_all_done(size))
    parts = [f"{n[s]:,} {label}" for s, label in (("done", "marked complete"), ("open", "open"),
                                                  ("unknown", "in an unknown state")) if n[s]]
    if parts:
        seen["summary"] = f"Of the tasks checked: {', '.join(parts)}."
    return seen


def _note_text(n):
    return n if isinstance(n, str) else next(
        (_text(n[k]) for k in ("message", "text", "note", "body", "content") if _text(n.get(k))), "")


def _only_fine(s):
    """Whether a statement says all is well and nothing else."""
    if not _FINE.search(s) or evidence._HEDGE.search(s.casefold()) or s.endswith("?"):
        return False
    rest = _FINE.sub(" ", s)
    if re.search(r"\d|\b(?:but|except|unless|until|if|though|although|before|after|was|were)\b", rest, re.I):
        return False
    return bool(evidence._CLEAN.match(evidence._trim(s).casefold())) or not evidence.concepts(rest)


def _notes_seen(items, whole=True, cover=None):
    facts, unread, fine, bad, other = [], 0, "", False, 0
    for n in items:
        said = evidence.statements(_note_text(n))
        unread += not said
        for s in said:
            facts.append({"t": "note", "text": s, "by": "A note says"})
            if evidence.lacking(_FINE.sub(" ", s)):
                bad = True  # "Not all clear" denies the all-clear.
            elif _only_fine(s):
                fine = fine or s
            else:
                other += 1  # Free text can describe a problem in any words.
    cover = _cover(cover, whole, len(items), "note", "notes")
    if unread and cover["complete"]:
        cover = _cover(evidence.coverage(len(items) - unread, total=cover.get("total"), dropped=unread),
                       False, 0, "note", "notes")
    seen = {"typed": [_tally("note", len(items) - unread, exact=cover["complete"], where=_HERE), *facts],
            "cover": cover, "clear": None}
    if bad:
        seen["clear"] = False
    elif other:
        seen["unjudged"] = True
        if fine:
            seen["aside"] = (f'A note says "{fine[:140]}" The other notes are free text, '
                             "so they can't confirm that nothing is wrong.")
    elif fine and cover["complete"]:
        seen.update(clear=True, basis=f'a note says "{fine[:140]}"')
    return seen


# event type: (family, state). A task event is about the task; a call event is about the call.
_EVENTS = {
    "owner.call.made": ("call", "made"), "owner.call.answered": ("call", "answered"),
    "owner.call.noanswer": ("call", "unanswered"), "owner.call.missed": ("call", "missed"),
    "owner.call.received": ("call", "received"), "owner.sms.sent": ("text", "sent"),
    "owner.sms.received": ("text", "received"), "owner.sms.failed": ("text", "failed"),
    "owner.sms.delivered": ("text", "delivered"),
    "task.completed": ("task", "done"), "task.created": ("task", "created"), "task.deleted": ("task", "deleted"),
    "task.overdue": ("task", "overdue"),
}
_OFFERS = {"accepted": "accepted", "refused": "refused", "rejected": "refused", "sent": "sent",
           "canceled": "canceled", "seller_considering": "seller considering", "under_contract": "under contract"}
_LOG_STATES = {of: sorted({s for o, s in _EVENTS.values() if o == of}) for of in ("call", "text")}
_CONTACT = {"call", "text", "voicemail", "follow up", "mail"}
# An attempt and the outcomes that imply one happened. One dial or text can log both.
_IMPLIED = {"call": ("made", ("answered", "unanswered")), "text": ("sent", ("delivered", "failed"))}
_LOG = "in the activity log"
_ATTEMPT_EVENT = re.compile(r"property\.([a-z]+)\.attempts(?:\.(\w+))?")
# Words in an event type this reader doesn't know that may still mean someone reached out.
_CHANNELS = re.compile(r"call|dial|sms|text|rvm|voicemail|mail|outreach|attempt|touch|contact|door|knock|visit")


def _event(r):
    kind = _text(r.get("event_type") or r.get("event") or r.get("action"))
    if not kind:
        return None
    when = _text(r.get("timestamp") or r.get("created"))[:10]
    label = re.sub(r"[._]+", " ", kind)
    fact = {"t": "event", "of": "activity", "many": "activities", "state": "", "key": kind, "label": label,
            "where": "The activity log", **({"when": when} if _STAMP.fullmatch(when) else {})}
    payload = r.get("payload") if isinstance(r.get("payload"), dict) else {}
    if kind in _EVENTS:
        fact["of"], fact["state"] = _EVENTS[kind]
        call = payload.get("call") if isinstance(payload.get("call"), dict) else {}
        if kind == "owner.call.made" and call.get("direction") not in (None, "", "outbound"):
            fact["state"] = "received" if call.get("direction") == "inbound" else ""
        fact["many"] = fact["of"] + "s"
        fact["label"] = f"{fact['of']} {'marked complete' if fact['state'] == 'done' else fact['state']}".strip()
        task = payload.get("task") if isinstance(payload.get("task"), dict) else {}
        if fact["of"] == "task" and _text(task.get("title")):
            fact["label"] = f'task "{_text(task["title"])[:100]}" ' + \
                ("marked complete" if fact["state"] == "done" else fact["state"])
        return fact
    change = payload.get("property") if isinstance(payload.get("property"), dict) else {}
    counter = _ATTEMPT_EVENT.fullmatch(kind)
    if counter and f"{counter[1]}_attempts" in _ATTEMPTS:
        of, family = _ATTEMPTS[f"{counter[1]}_attempts"]
        if counter[2] == "increased":
            fact.update(of=family, many=family + "s", label=f"{of} count went up")
        elif counter[2] != "decreased":
            fact["unsure"] = True
        return fact
    if kind.startswith("property.offer"):
        # A pair of values has no guaranteed order, so only a single value is read.
        status = _OFFERS.get(_text(change.get("status")).casefold(), "")
        amount = datasets.number(change.get("offer_amount")) if not isinstance(
            change.get("offer_amount"), list) else None
        amount = amount if amount and math.isfinite(amount) and amount > 0 else None
        fact.update(of="offer", many="offers", state=status, states=sorted(set(_OFFERS.values())),
                    label=" ".join(p for p in ("offer", status or kind.rsplit(".", 1)[-1],
                                               f"for ${amount:,.0f}" if amount else "") if p))
        if amount:
            fact["amount"] = int(amount) if amount == int(amount) else amount
    elif kind == "property.updated" and any(k in change for k in _ATTEMPTS):
        for key, (of, family) in _ATTEMPTS.items():
            if key not in change:
                continue
            c = change[key]
            pair = [_whole(v) for v in c] if isinstance(c, list) and len(c) == 2 else [None]
            if None in pair:
                fact["unsure"] = True
            elif pair[1] > pair[0] and fact["of"] == "activity":
                fact.update(of=family, many=family + "s", label=f"{of} count went up")
            elif pair[1] > pair[0]:
                fact["unsure"] = True  # A second channel moved in the same change.
    elif kind == "property.status.updated":
        status = change.get("status")
        if isinstance(status, list) and len(status) == 2 and any(map(_text, status)):
            fact["label"] = "status changed between " + " and ".join(_text(s) or "none" for s in status)
    else:
        about = evidence.concepts(label, _TERMS)
        for concept, of in (("@call", "call"), ("@text", "text"), ("@voicemail", "voicemail"),
                            ("@mail", "mail"), ("@followup", "follow up")):
            if concept in about:
                fact.update(of=of, many=of + "s")
                break
        else:
            if _CHANNELS.search(kind.casefold()):
                fact["unsure"] = True
    return fact


def _whole(value):
    """A counter in a change pair. DataSift writes null before the first attempt."""
    if value is None or value == "":
        return 0
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return _int(value)


def _log_seen(rows, cover, bare=False):
    """`bare` says each event arrived without its details."""
    events = [e for e in map(_event, rows) if e]
    for e in events if bare else ():
        if e["key"] == "property.updated":
            e["unsure"] = True  # The details may hold an attempt counter.
        elif e["key"] == "owner.call.made":
            e.update(state="", label="call logged, direction unknown")
    unread = len(rows) - len(events)
    if unread and cover["complete"]:
        cover = {**evidence.coverage(len(events), total=cover.get("total"), dropped=unread),
                 "of": "activity", "many": "activities"}
    full = cover["complete"]
    facts = [_tally("activity", len(events), exact=full, many="activities", where=_LOG)]
    counts = {}
    for e in events:
        if e["of"] in ("call", "text") and e["state"]:
            counts[(e["of"], e["state"])] = counts.get((e["of"], e["state"]), 0) + 1
    unsure = any(e.get("unsure") for e in events)
    loose = {e["of"] for e in events if e["of"] in _IMPLIED and not e["state"]}
    floors = {}
    for of, (attempt, results) in _IMPLIED.items():
        implied = sum(counts.get((of, s), 0) for s in results)
        if implied > counts.get((of, attempt), 0):
            floors[(of, attempt)] = implied  # More outcomes than attempts were logged.
    facts += [_tally(of, floors.get((of, state), n), state, exact=full and (of, state) not in floors,
                     where=_LOG, states=_LOG_STATES[of]) for (of, state), n in counts.items()]
    facts += [_tally(of, n, state, exact=False, where=_LOG, states=_LOG_STATES[of])
              for (of, state), n in floors.items() if (of, state) not in counts]
    for of in ("call", "text"):
        # One dial can log several events, so an unqualified count is only a lower bound.
        if any(o == of for o, _ in counts):
            facts.append(_tally(of, max(n for (o, _), n in counts.items() if o == of), exact=False, where=_LOG,
                                states=_LOG_STATES[of]))
    # Contact in either direction, or a failed try, rules out saying there was none.
    if full and not unsure and not any(e["of"] in _CONTACT for e in events):
        facts.append(_tally("follow up", 0, where=_LOG, key="no follow up in the activity log",
                            says="No follow-up is recorded in the activity log"))
    for of in ("call", "text") if not unsure else ():
        if full and not any(e["of"] == of for e in events):
            facts.append(_tally(of, 0, where=_LOG, states=_LOG_STATES[of]))
        elif full and of not in loose:
            facts += [_tally(of, 0, state, where=_LOG, states=_LOG_STATES[of])
                      for state in _LOG_STATES[of] if (of, state) not in counts and (of, state) not in floors]
    return {"typed": facts + events, "cover": cover, "clear": None}


def _list_seen(action, rows, cover):
    of, many = _LISTS[action][:2]
    facts, unread = [], 0
    for r in rows:
        if action == "record-fields":
            name, value = _label(r.get("custom_field")) or _label(r), r.get("value")
            if value in (None, "", []):
                continue
            if isinstance(value, list):
                value = ", ".join(filter(None, map(_label, value)))
            if not name or not isinstance(value, (str, int, float)) or isinstance(value, str) \
                    and re.fullmatch(rf"{origin._UUID}(?:, {origin._UUID})*", value, re.I):
                unread += 1
                continue
            facts.append({"t": "flag", "field": name, "on": value, "raw": str(value).lower(),
                          "says": f"{name}: {'yes' if value else 'no'}"} if isinstance(value, bool) else
                         {"t": "value", "field": name, "value": value if not isinstance(value, str) else value[:160]})
            continue
        if action == "record-cards":
            board, column = _label(r.get("board")), _label(r.get("column"))
            title = " / ".join(p for p in (board, column) if p)
            says = f"On the {board or 'pipeline'} board" + (f" in {column}" if column else "")
        else:
            title = _label(r) or _text(r.get("filename") or r.get("file_name") or r.get("original_name"))
            says = f'Document on file: "{title[:120]}"' if title else "A document is on file"
        facts.append({"t": "item", "of": of, "many": many, "state": "", "title": title[:120], "says": says})
    if unread and cover["complete"]:
        cover = {**evidence.coverage(len(facts), dropped=unread), "of": of, "many": many}
    return {"typed": [_tally(of, len(facts), exact=cover["complete"], many=many, where=_HERE), *facts],
            "cover": cover, "clear": None}


def _body(facts):
    return facts.get("result", facts) if isinstance(facts, dict) else facts


def _flag(value):
    """(understood, filter) for the completed argument, read the way the client reads it."""
    if value is None or value == "":
        return True, None
    if isinstance(value, bool):
        return True, value
    if value in (0, 1):
        return True, bool(value)
    return False, None


def _page(action, body, target=None, came=None):
    """One list read in a single shape, or None when the shape isn't supported.

    {rows, cover, only, envelope}. `came` is what the runtime saw the client fetch.
    """
    target, came = target or {}, came or {}
    _, _, default, cap, narrows = _LISTS[action]
    envelope = {}
    if isinstance(body, list):
        rows = body
    elif isinstance(body, dict):
        envelope = body
        if not any(isinstance(body.get(k), list) for k in ("results", "data", "items")):
            return None
        rows = _rows_in(body)
    else:
        return None
    if came.get("unreadable"):
        return None
    try:
        limit = int(came.get("limit") or target.get("limit") or default)
        offset = int(came.get("offset") or target.get("offset") or envelope.get("offset") or 0)
    except (TypeError, ValueError):
        return None
    if cap:
        limit = min(limit, cap)
    total = came.get("total", envelope.get("count", envelope.get("total")))
    more = bool(came.get("more") or envelope.get("next") or envelope.get("next_cursor")
                or envelope.get("has_more") or envelope.get("truncated"))
    why = came.get("why", "")
    understood, only = _flag(target.get("completed")) if "completed" in narrows else (True, None)
    if not understood or any(k not in _PAGING and k not in narrows and v not in (None, "")
                             for k, v in target.items()):
        why = why or "the read used a filter that isn't understood"
    good, ids = [], set()
    for r in rows:
        if not (isinstance(r, dict) or action == "record-notes" and isinstance(r, str)):
            continue
        ident = _text(r.get("uuid") or r.get("id")) if isinstance(r, dict) else ""
        if ident and ident in ids:
            continue  # The same row twice is one row, and the list is short by one.
        ids.add(ident)
        good.append(r)
    cover = evidence.coverage(len(rows), total=total, limit=limit, offset=offset, more=more, why=why)
    return {"rows": good, "cover": cover, "only": only, "envelope": envelope, "dropped": len(rows) - len(good),
            "offset": offset, "total": total, "more": more, "why": why}


def _judge_rows(action, page, rows=None, dropped=0):
    rows = page["rows"] if rows is None else rows
    cover, lost = page["cover"], page["dropped"] + dropped
    if lost:
        cover = evidence.coverage(len(rows), total=cover.get("total"), dropped=lost)
    if action == "record-tasks":
        return _tasks_seen(rows, cover["complete"], page["only"], cover)
    if action == "record-notes":
        return _notes_seen(rows, cover["complete"], cover)
    of, many = _LISTS[action][:2]
    cover = {**cover, "of": of, "many": many}
    return _log_seen(rows, cover) if action == "record-log" else _list_seen(action, rows, cover)


def _seen(action, body, target=None):
    """What one read of a record shows, in the terms evidence.settle checks."""
    if action == "record":
        return _facts_of(body) if isinstance(body, dict) else _nothing()
    page = _page(action, body, target) if action in _LISTS else None
    return _judge_rows(action, page) if page else _nothing()


_PARTS = {"open_tasks": "open_tasks", "messages": "messages", "recent_activity": "activity"}
_FETCHED = {"open_tasks": "task", "messages": "message", "recent_activity": "logs"}


def _dossier(body, purpose, fetched=None):
    errors = body.get("errors") if isinstance(body.get("errors"), dict) else {}
    fetched = fetched or {}
    skip = {*_PARTS, "pipeline_cards", "custom_fields", "insights", "last_contact", "message_count"}
    seen = _facts_of({k: v for k, v in body.items() if k not in skip})
    head = list(seen["typed"])
    for key, error in _PARTS.items():
        rows = body.get(key)
        if error in errors or not isinstance(rows, list):
            continue
        good = [r for r in rows if isinstance(r, dict)]
        real = fetched.get(_FETCHED[key]) or {}
        if real.get("unreadable") or real.get("stray"):
            continue  # The lookup drops each row's record, so a mixed list can't be split here.
        lost, more = len(rows) - len(good), bool(real.get("more"))
        if key == "open_tasks":
            cover = evidence.coverage(len(good), total=real.get("total"), limit=100, more=more, dropped=lost)
            part = _tasks_seen(good, cover["complete"], False, cover)
        elif key == "messages":
            total = real.get("total", _int(body.get("message_count")))
            cover = evidence.coverage(len(good), total=total, limit=999, more=more, dropped=lost)
            part = _notes_seen(good, cover["complete"], cover)
        else:  # The lookup keeps only the latest events and doesn't say how many there were.
            full = real.get("rows") if isinstance(real.get("rows"), list) else None
            if full is not None:
                good = [r for r in full if isinstance(r, dict)]
                lost = len(full) - len(good)
            part = _log_seen(good, evidence.coverage(len(good), total=real.get("total"), more=more or
                                                     "total" not in real, dropped=lost),
                             bare=full is None and not any("payload" in r for r in good))
        seen["typed"] = part["typed"] + seen["typed"]
        if part.get("clear") is False:
            seen["clear"] = False
        if part.get("unjudged"):
            seen["unjudged"] = True
        if part.get("observed"):
            seen.setdefault("observed", part["observed"])
            if not part["cover"]["complete"]:
                seen["cover"] = part["cover"]
    if re.search(r"\bowner", purpose or "", re.I):
        owner = next((f["value"] for f in head if f.get("field") == "owner type"), "")
        seen.pop("observed", None)
        seen.pop("cover", None)
        if owner:
            seen["observed"] = f"The owner on file is a {owner}."
    return seen


# ── whose rows these are ─────────────────────────────────────────────────────

_PARENTS = ("prop", "property", "record", "prop_uuid", "property_uuid", "record_uuid", "record_id",
            "assigned_to_property")
_CLASH = {"clash": True}


def _ref(value):
    if isinstance(value, dict):
        ident = _identity(value)
        return ident if evidence.known(ident) else None
    value = _text(value)
    if not value:
        return None
    return _asked_for(value) if _ADDRESS.match(value) else evidence.identity({"record": value})


def _join_ids(a, b):
    return {"ids": {**b["ids"], **a["ids"]}, "key": a["key"] or b["key"],
            "parts": {**b["parts"], **a["parts"]}, "exact": a.get("exact") or b.get("exact") or []}


def _parent_refs(action, r):
    refs = [r[k] for k in _PARENTS if r.get(k)]
    if action == "record-log":
        kind = _text(r.get("event_type"))
        payload = r.get("payload") if isinstance(r.get("payload"), dict) else {}
        if kind in ("property.status.updated", "property.updated") and isinstance(r.get("resource"), str):
            refs.append(r["resource"])
        for part, key in (("task", "assigned_to_property"), ("card", "prop")):
            inner = payload.get(part)
            if isinstance(inner, dict) and isinstance(inner.get(key), (str, dict)):
                refs.append(inner[key])
    return refs


def _parent(action, r):
    """The record one row says it belongs to: an identity, None, or _CLASH."""
    if not isinstance(r, dict):
        return None
    found_ = None
    for value in _parent_refs(action, r):
        ident = _ref(value)
        if ident is None:
            continue
        if found_ is None:
            found_ = ident
        elif evidence.same(found_, ident) is False:
            return _CLASH
        else:
            found_ = _join_ids(found_, ident)
    return found_


def _rows_in(body):
    if isinstance(body, list):
        return body
    if isinstance(body, dict):
        lists = [body[k] for k in ("results", "data", "items") if isinstance(body.get(k), list)]
        return next((r for r in lists if r), [])
    return []


def _came(read):
    return read.get("origin") if isinstance(read.get("origin"), dict) else {}


def _content(read):
    """What a read returned. A result clipped for the model is read from the rows the runtime kept."""
    body = _body(read.get("facts"))
    if isinstance(body, str) and (kept := origin.kept(_came(read))) is not None:
        return kept
    return body


def _trusted(reads, tables, payload, scope, sealed):
    """False when any read, row or table belongs to someone else."""
    owners = origin.owners(payload)

    def stamped(came):
        held_ = came.get("scope") if isinstance(came, dict) else ""
        return held_ == scope if held_ or sealed else True
    for read in reads:
        came = _came(read)
        if read.get("withheld"):
            return False
        if not stamped(came):
            if read.get("ok") or came:
                return False
            continue  # A read that never ran carries nothing.
        origin.check(owners, came.get("owners") or [])
        origin.check(owners, read.get("facts"))
    for t in tables:
        if not stamped(t.get("origin")):
            return False
        origin.check(owners, t)
        origin.check(owners, t.get("rows") or [])
    return not owners.conflict


def _choice(row):
    """How one candidate record is offered to the operator."""
    fields = address_match.record_fields(row)
    address = row.get("address")
    label = _text(address) if isinstance(address, str) else ", ".join(
        p for p in (fields["street"], fields["unit"] and f"Unit {fields['unit']}", fields["city"],
                    " ".join(p for p in (fields["state"], fields["zip"]) if p)) if p)
    return {"id": (_text(row.get("uuid")) or _text(row.get("record"))).casefold(),
            "label": label or _text(row.get("full_address")), "status": _label(row.get("status"))}


def _offered(fits):
    """Choices an operator can tell apart, or none."""
    fits = [dict(c) for c in fits[:5] if c["id"] and c["label"]]
    labels = [evidence.words(c["label"]) for c in fits]
    for c, label in zip(fits, labels, strict=True):
        if labels.count(label) > 1 and c["status"]:
            c["label"] = f"{c['label']} ({c['status']})"
    labels = [evidence.words(c["label"]) for c in fits]
    return fits if len(fits) > 1 and len(set(labels)) == len(labels) else []


def _record_reads(binding, reads, tables):
    """(reads ready for evidence.attribute, {subject: [candidate records]})."""
    proof = binding.get("proof") or {}
    idents = binding.get("identities") or []
    links, offered = {}, {}

    def learn(row):
        ident = _identity(row)
        if ident["ids"].get("record") and ident["key"]:
            links[ident["ids"]["record"]] = ident
            offered[ident["ids"]["record"]] = _choice(row)
        return ident

    def linked(ident):
        if ident and not ident.get("key"):
            return links.get(ident["ids"].get("record"), ident)
        return ident

    usable = []
    for read in reads:
        action, body, came = read.get("action"), _content(read), _came(read)
        if action in proof.get("reads", ()):
            for row in came.get("matches") or []:
                learn(row)
        if not read.get("ok"):
            continue
        if action == "find-record":
            for row in _rows_in(body):
                learn(row)
        elif action in proof.get("reads", ()):
            if isinstance(came.get("place"), dict):
                learn(came["place"])
            if action == "record" and isinstance(body, dict):
                learn(body)
            usable.append(read)
    out = []
    for n, t in enumerate(tables):
        if t.get("source") not in proof.get("datasets", ()) or t.get("issues"):
            continue
        for r, row in enumerate(t.get("rows") or []):
            if isinstance(row, dict):
                ident = learn(row)
                out.append({"asked": None, "got": ident, "source": t["source"], "batch": n,
                            "row": ident["ids"].get("record") or r, "data": row})

    pages = {}
    for read in usable:
        action, body, target, came = read["action"], _content(read), read.get("target") or {}, _came(read)
        target = target if isinstance(target, dict) else {}
        asked = _asked_for(target)
        if came.get("mixed"):
            out.append({"asked": linked(asked), "got": None, "source": action,
                        "refuse": "more than one returned record fits it"})
            continue
        resolved = evidence.identity({"record": came.get("record")})
        if action == "record":
            if isinstance(body, dict):
                got = _identity(body)
                if evidence.known(resolved):
                    if evidence.same(got, resolved) is False:
                        out.append({"asked": linked(asked), "got": None, "source": action, "refuse": True})
                        continue
                    got = _join_ids(got, resolved)
                out.append({"asked": linked(asked), "got": got, "source": action, **_facts_of(body)})
            continue
        page = _page(action, body, target, came) if action in _LISTS else None
        if page is None:
            continue
        outer = _parent(action, page["envelope"]) if page["envelope"] else None
        if outer is _CLASH:
            out.append({"asked": linked(asked), "got": None, "source": action, "refuse": True})
            continue
        if outer:
            if evidence.known(resolved) and evidence.same(linked(resolved), linked(outer)) is False:
                out.append({"asked": linked(asked), "got": None, "source": action, "refuse": True})
                continue
            resolved = _join_ids(resolved, outer)
        key = (action, json.dumps([came.get("record") or asked, page["only"]], sort_keys=True))
        pages.setdefault(key, []).append((asked, resolved, page))

    for (action, _), group in pages.items():
        asked, resolved, page = group[0]
        if len(group) > 1 and len({p["offset"] for _, _, p in group}) > 1 and all(
                evidence.same(resolved, r) is not False for _, r, _ in group[1:]):
            rows, cover = evidence.assemble([{"rows": p["rows"], "offset": p["offset"], "total": p["total"],
                                              "more": p["more"]} for _, _, p in group])
            why = next((p["why"] for _, _, p in group if p["why"]), "")
            if why:
                cover = evidence.coverage(len(rows), total=cover.get("total"), why=why)
            group = [(asked, resolved, {**page, "rows": rows, "cover": cover,
                                        "dropped": sum(p["dropped"] for _, _, p in group)})]
        for asked, resolved, page in group:
            out += _split(action, asked, resolved, page, idents, linked)

    choices = {}
    for i, ident in enumerate(idents):
        fits = [offered[k] for k, v in links.items() if evidence.same(ident, v)]
        if len(fits) > 1:
            choices[i] = fits
    return out, choices


def _split(action, asked, resolved, page, idents, linked):
    """One read per record its rows belong to. Each row is checked before anything is counted."""
    anchor = linked(asked)
    if evidence.known(resolved):
        real = linked(resolved)
        if evidence.known(anchor) and evidence.same(anchor, real) is False:
            return [{"asked": anchor, "got": real, "source": action, "refuse": True}]
        anchor = _join_ids(real, anchor) if evidence.known(anchor) else real
    parents = [linked(p) if p is not _CLASH else p for p in (_parent(action, r) for r in page["rows"])]
    declared = [p for p in parents if p and p is not _CLASH]

    if not evidence.known(anchor):
        # A bulk list: every row has to name its own record.
        groups = {}
        for row, p in zip(page["rows"], parents, strict=True):
            if p and p is not _CLASH:
                groups.setdefault(json.dumps(p, sort_keys=True), (p, []))[1].append(row)
        lost = len(parents) - len(declared)
        return [{"asked": None, "got": p, "source": action, **_judge_rows(action, page, rows, lost)}
                for p, rows in groups.values()]

    home = anchor
    ids = {p["ids"]["record"] for p in declared if p["ids"].get("record")}
    if not home["ids"].get("record") and len(ids) > 1:
        fitting = {p["ids"]["record"] for p in declared if p["ids"].get("record") and evidence.same(home, p)}
        if len(fitting) != 1:
            return [{"asked": home, "got": None, "source": action, "refuse": "more than one returned record fits it"}]
        home = _join_ids(home, evidence.identity({"record": fitting.pop()}))
    kept, strays = [], []
    for row, p in zip(page["rows"], parents, strict=True):
        if p is None:
            kept.append(row)
        elif p is _CLASH:
            strays.append(None)
        else:
            verdict = evidence.same(home, p)
            if verdict is None and evidence.known(p):
                mine_, theirs = evidence.candidates(idents, home), evidence.candidates(idents, p)
                verdict = not theirs or bool(set(mine_) & set(theirs))
            if verdict:
                kept.append(row)
                if p["ids"] and not home["ids"].get("record"):
                    home = _join_ids(home, p)
            else:
                strays.append(p)
    if strays and not kept:
        stray = next((s for s in strays if s), None)
        return [{"asked": anchor, "got": stray, "source": action, "refuse": True}]
    got = home if home["ids"].get("record") else None
    return [{"asked": anchor, "got": got, "source": action, **_judge_rows(action, page, kept, len(strays))}]


def _set_reads(binding, reads, tables):
    """For a set of ZIPs, lists or a county, each row or scope value that is exactly one subject."""
    proof = binding.get("proof") or {}
    index = {}
    for i, names in enumerate(binding.get("subjects") or []):
        index.setdefault(evidence.words(names[0]) if names else "", []).append(i)

    def hits(value):
        found_ = set()
        stack = [value]
        while stack:
            v = stack.pop()
            if isinstance(v, dict):
                stack += v.values()
            elif isinstance(v, list):
                stack += v
            elif _text(v):
                for key in {evidence.words(v), evidence.words(calc.county_key(v))}:
                    if key and len(index.get(key, ())) == 1:
                        found_.add(index[key][0])
        return found_
    seen = {}
    for read in reads:
        if read.get("ok") and read.get("action") in proof.get("reads", ()):
            body = _body(read.get("facts"))
            asked = hits(read.get("target"))
            if isinstance(body, dict):
                facts = _facts_of(body)["typed"]
            elif isinstance(body, (int, float)):
                facts = [{"t": "value", "field": "count", "value": body}]
            else:
                facts = []
            if len(asked) == 1:
                seen.setdefault((next(iter(asked)), read["action"]), []).extend(facts)
            for row in _rows_in(body):
                mine_ = hits(row)
                if len(mine_) == 1 and isinstance(row, dict):
                    seen.setdefault((next(iter(mine_)), read["action"]), []).extend(_facts_of(row)["typed"])
    for t in tables:
        if t.get("source") in proof.get("datasets", ()) and not t.get("issues"):
            counts = {}
            for row in t.get("rows") or []:
                for i in hits(row):
                    counts[i] = counts.get(i, 0) + 1
                    seen.setdefault((i, t["source"]), []).extend(_facts_of(row)["typed"])
            for i in hits(t.get("scope")):
                counts.setdefault(i, len(t.get("rows") or []))
            for i, n in counts.items():
                seen.setdefault((i, t["source"]), []).insert(
                    0, _tally("row", n, key=f"{t['source']} rows", also=["record", "sale", "property"]))
    return [{"subject": i, "source": s, "typed": f, "clear": None} for (i, s), f in seen.items()]


_HELD = {"proofs": [], "refused": {}, "withheld": True}


def _merge(group):
    """Several reads of one source for one subject, as one source."""
    if len(group) == 1:
        return {k: v for k, v in group[0].items() if k not in ("asked", "got", "batch", "row", "data")}
    bad = evidence.conflicts(group)
    out = {"source": group[0]["source"], "typed": [], "clear": None}
    group = sorted(group, key=lambda r: (not (r.get("cover") or {}).get("complete", True),
                                         bool((r.get("cover") or {}).get("only"))))
    seen, families = set(), set()
    for read in group:
        mine_ = set()
        for f in read["typed"]:
            if evidence._disputed(f, bad):
                continue
            mark = json.dumps(f, sort_keys=True, default=str)
            family = (f.get("of"), f.get("state", "")) if f["t"] == "count" else None
            if f["t"] in ("item", "event") and f["of"] in families or mark in seen or family in seen:
                continue
            seen.update({mark, family} - {None})
            if f["t"] in ("item", "event"):
                mine_.add(f["of"])
            out["typed"].append(f)
        families |= mine_
        if read.get("clear") is False:
            out["clear"] = False
        for k in ("observed", "summary", "unjudged", "aside"):
            if read.get(k):
                out.setdefault(k, read[k])
        if read.get("cover") and (not out.get("cover") or read["cover"]["complete"] and not read["cover"].get("only")):
            out["cover"] = read["cover"]
    if bad:
        out.pop("observed", None)
        return out
    clean = next((r for r in group if r.get("clear")), None)
    if clean and out["clear"] is None and not out.get("unjudged"):
        out.update(clear=True, basis=clean["basis"])
    return out


def live_checks(binding, reads, tables, payload=None, report=None):
    """{"proofs", "refused"}: what the receiver read for each subject, from reads the runtime recorded."""
    payload = payload or {}
    scope = _scope_of(payload)
    if scope != (binding.get("scope") or scope):
        return dict(_HELD)
    if payload.get("no_lookups"):
        return {"proofs": [], "refused": {}}
    if not _trusted(reads, tables, payload, scope, bool(binding.get("sealed"))):
        return dict(_HELD)
    wanted = evidence.wanted(report) if report is not None else []
    if (binding.get("proof") or {}).get("kind") != "records":
        found_ = _set_reads(binding, reads, tables)
        room = max(6, min(60, 1500 // max(1, len(found_))))
        return {"proofs": [{**evidence.keep(p, wanted, room), "scope": scope} for p in found_], "refused": {}}
    idents = binding.get("identities") or []
    flat, choices = _record_reads(binding, reads, tables)
    refused = {}
    ready = []
    for read in flat:
        why = read.get("refuse")
        if not why:
            ready.append(read)
            continue
        why = why if isinstance(why, str) else "the record returned isn't the one asked for"
        for i in {*evidence.candidates(idents, read.get("asked") or {}),
                  *evidence.candidates(idents, read.get("got") or {})}:
            refused[i] = why
    bound, more = evidence.attribute(idents, ready)
    refused.update(more)
    for i in choices:
        if i in bound:
            del bound[i]  # One of several fitting records isn't proof of which one was meant.
        refused[i] = "more than one returned record fits it"
    proofs = []
    room = max(8, min(80, 2000 // max(1, len(bound))))
    for i, group in sorted(bound.items()):
        by = {}
        for read in group:
            if "data" in read:
                read = {**read, **_facts_of(read["data"])}
            by.setdefault(read["source"], []).append(read)
        for reads_ in by.values():
            p = evidence.keep(_merge(reads_), wanted, room, **_READING)
            proofs.append({**p, "subject": i, "scope": scope})
    out = {"proofs": proofs, "refused": {str(i): why for i, why in refused.items() if i not in bound}}
    offer = {str(i): c for i, fits in choices.items() if (c := _offered(fits))}
    if offer:
        out["choices"] = offer
    return out


def _tool_checks(binding, finding, payload=None):
    """What a fixed tool call read. The tool has to be one declared for this task."""
    proof = binding.get("proof") or {}
    inputs = finding.get("inputs") or {}
    payload = payload or {}
    came = _came(finding)
    if finding.get("withheld"):
        return dict(_HELD)
    if finding.get("tool") == "datasift_account":
        return live_checks(binding, [{"action": inputs.get("action"), "ok": finding.get("ok"),
                                      "target": inputs.get("args") or {}, "facts": finding.get("facts"),
                                      "origin": came}], [], payload)
    body = _content(finding)
    if finding.get("tool") not in proof.get("tools", ()) or not isinstance(body, dict):
        return {"proofs": [], "refused": {}}
    unclear = bool(body.get("ambiguous")) and isinstance(body.get("candidates"), list)
    if not unclear and (not finding.get("ok") or body.get("found") is False):
        return {"proofs": [], "refused": {}}
    scope = _scope_of(payload)
    if scope != (binding.get("scope") or scope) or not _trusted(
            [{"facts": body, "origin": came, "ok": True}], [], payload, scope, bool(binding.get("sealed"))):
        return dict(_HELD)
    idents, asked = binding.get("identities") or [], _asked_for(inputs)
    if unclear:
        fits = [(_identity(c), _choice(c)) for c in body["candidates"] if isinstance(c, dict)]
        refused, offer = {}, {}
        for i in evidence.candidates(idents, asked):
            refused[str(i)] = "more than one returned record fits it"
            if c := _offered([c for ident, c in fits if evidence.same(idents[i], ident)]):
                offer[str(i)] = c
        return {"proofs": [], "refused": refused, **({"choices": offer} if offer else {})}
    got = _identity(body)
    if not evidence.known(got):
        return {"proofs": [], "refused": {}}
    if came.get("mixed") or came.get("record") and got["ids"].get("record", came["record"]) != came["record"]:
        return {"proofs": [], "refused": {str(i): "the record returned isn't the one asked for"
                                          for i in evidence.candidates(idents, asked)}}
    bound, refused = evidence.attribute(idents, [{"asked": asked, "got": got}])
    return {"proofs": [{"subject": i, "source": finding["tool"], "scope": scope,
                        **_dossier(body, binding.get("purpose"), came.get("parts"))} for i in bound],
            "refused": {str(i): why for i, why in refused.items()}}


def _tool_fits(binding, tool, inputs):
    proof = binding.get("proof") or {}
    if binding.get("mode") != evidence.VERIFY:
        return True
    return tool in proof.get("tools", ()) or tool == "datasift_account" and inputs.get("action") in proof.get(
        "reads", ())


def _values(value):
    if isinstance(value, dict):
        return [v for x in value.values() for v in _values(x)]
    if isinstance(value, (list, tuple)):
        return [v for x in value for v in _values(x)]
    return [value] if isinstance(value, str) else []


def _strangers(binding, share, value):
    """Addresses, ZIPs or counties named in a transfer that the verified result doesn't include."""
    text = value if isinstance(value, str) else json.dumps(value, default=str, ensure_ascii=False)
    out = []
    if share.get("addresses"):
        located = {**binding, "identities": share.get("identities") or []}
        for part in _values(value):
            out += [part[a:b].strip() for a, b, _, fits in _locate(located, part) if not fits]
    if share.get("criteria"):
        allowed = set(share["criteria"]["zips"])
        out += [z for z in re.findall(r"(?<![\d$.,])\d{5}(?![\d,.]\d|\d)", text) if z not in allowed]
    if share.get("county"):
        for m in re.finditer(r"\b((?:[A-Z][\w.'’-]* ){0,2}[A-Z][\w'’-]*) County\b", text):
            if not calc.county_key(m[1]).endswith(calc.county_key(share["county"])):
                out.append(m[0])
    return list(dict.fromkeys(out))


def _subjects_in(binding, share, value):
    """The subjects a transfer names, each mention counted for one subject at most."""
    if not share.get("addresses"):
        return None
    located = {**binding, "identities": share.get("identities") or []}
    hits = set()
    for part in _values(value):
        hits |= {i for _, _, i, _ in _locate(located, part) if i is not None}
        if (i := evidence.resolve(located["identities"], _asked_for(part))[0]) is not None:
            hits.add(i)
    return sorted(hits)


def _needs_read(binding):
    if (binding.get("proof") or {}).get("kind") == "records":
        return "a live read of each record (datasift_account record, record-notes, record-log or record-tasks)"
    return "a live read of the underlying data"


def _sent(binding, share, aliases, tool, request, inputs=None, expected=""):
    """Why this outgoing or recorded transfer doesn't fit. A fixed tool only sees its inputs."""
    fixed = tool not in ("", "hand_off", "analysis", "read_objective")
    given = inputs or {} if fixed else [request, inputs or {}]
    context = "\n".join([expected, *(v for v in (inputs or {}).values() if isinstance(v, str))])
    issue = evidence.mismatch(binding, request, given, aliases=aliases, by_ref=not fixed, context=context,
                              strangers=_strangers(binding, share, [request, inputs or {}]),
                              named=_subjects_in(binding, share, given))
    if issue:
        return issue
    if fixed and not _tool_fits(binding, tool, inputs or {}):
        return f"{tool} can't do this task ({binding['purpose'] or 'verify these records'})"
    if tool == "analysis" and binding.get("mode") == evidence.VERIFY:
        return f"analysis can't verify anything, and this task needs {_needs_read(binding)}"
    if tool not in ("hand_off", "analysis") and binding.get("mode") == evidence.ADVISE \
            and binding.get("purpose") != "filter":
        return f"the operator asked for advice, which doesn't allow live reads through {tool}"
    return ""


def _delivered(item, ev, done):
    """(stage, proof, reason) for the best piece of work bound to this outcome."""
    binding, aliases, share = _binding(item, done, ev.a.payload)
    who = item["to"]
    findings = [f for f in ev.findings if f.get("agent") == who
                and f.get("kind") in ("read_objective", "skill_job", "specialist", "hand_off")]
    if ev.a.handed_to == who and (sent := getattr(ev.a, "handoff", None)):
        findings.append(sent)
    best, reason = ("", {}, ""), ""
    rank = {"": 0, evidence.FAILED: 1, BLOCKED: 2, UNKNOWN: 3, PARTIAL: 4, evidence.QUEUED: 5,
            evidence.ACCEPTED: 6, evidence.COMPLETED: 7}
    reading = _reading(binding)
    for f in reversed(findings):
        fixed = f.get("kind") == "skill_job"
        # Only reads the runtime recorded prove coverage. Advice and handoffs carry none.
        if fixed:
            seen = _tool_checks(binding, f, ev.a.payload)
        elif f["kind"] == "read_objective" and not _offline(ev.a):
            seen = {"proofs": f.get("proofs") or [], "refused": f.get("refused") or {},
                    "choices": f.get("choices") or {}}
        else:
            seen = {"proofs": [], "refused": {}, "choices": {}}
        f = {**f, **seen}
        if fixed and binding["mode"] == evidence.ADVISE and f.get("facts"):
            f["report"] = f.get("report") or "The tool returned its result."
        given = f.get("inputs") or {} if fixed else [f.get("request") or "", f.get("inputs") or {}]
        stage, why = evidence.receipt(
            binding, f, aliases=aliases, by_ref=not fixed, named=_subjects_in(binding, share, given),
            strangers=_strangers(binding, share, [f.get("request") or "", f.get("inputs") or {}]), **reading)
        if not stage:
            reason = reason or why
            continue
        proof = {"to": who, "via": f["kind"], "stage": stage, "ref": binding["ref"], "mode": binding["mode"],
                 **({"as_of": f["as_of"]} if f.get("as_of") else {})}
        got = evidence.assess(binding, f, aliases=aliases, by_ref=not fixed, **reading) \
            if stage in (evidence.COMPLETED, PARTIAL, BLOCKED, UNKNOWN) else {}
        if got.get("withheld") or why == evidence.WITHHELD:
            # Ownership in doubt outweighs any other answer for this task.
            got = evidence.withheld(binding)
            return BLOCKED, {**proof, "stage": BLOCKED, "withheld": True, "verified": 0,
                             "subjects": len(got["results"]), "results": [], "missing": got["missing"]}, why
        if rank[stage] <= rank[best[0]]:
            continue
        if got and binding["mode"] == evidence.VERIFY:
            rows = got["results"]
            proof.update(verified=sum(r["status"] == DONE for r in rows), subjects=len(rows), results=rows[:20])
            if got["missing"]:
                proof["missing"] = got["missing"][:20]
            unclear = next((r for r in rows if r.get("choices")), None)
            if unclear and stage != evidence.COMPLETED:
                proof.update(awaiting="record", offer={"outcome": item["id"], "subject": unclear["subject"],
                                                       "choices": unclear["choices"]})
        elif stage == evidence.COMPLETED and item["kind"] == "handoff":
            said = f.get("report") or f.get("summary") or f.get("facts")
            proof["advice"] = " ".join(said.split())[:900] if isinstance(said, str) else ""
        best = (stage, proof, why)
    return best if best[0] else ("", {}, reason)


def _asks(proof):
    offer = proof.get("offer")
    return evidence.ask(offer["subject"], offer["choices"]) if offer else ""


def _handoff(item, ev, done):
    who = item["to"].title()
    title = f"{who} audit" if item.get("audit") else f"Handoff to {who}"
    if item.get("purpose") and not item.get("audit"):
        title += f" ({item['purpose']})"
    if held := _held_back(item, ev, done, title, f"{who} to {'audit' if item.get('audit') else 'work on'}"):
        return held
    if _mode(item) == evidence.VERIFY and _offline(ev.a):
        return _result(item, title, BLOCKED, "Nothing was sent. This needs a live read and you ruled out lookups.",
                       {"no_lookups": True})
    stage, proof, why = _delivered(item, ev, done)
    rows = proof.get("results") or []
    shown = evidence.shown(rows, who)
    if proof.get("withheld"):
        return _result(item, title, BLOCKED, evidence.WITHHELD + ".", proof)
    if stage == evidence.COMPLETED:
        if proof["mode"] == evidence.ADVISE:
            return _result(item, title, DONE, _join(f"{who} gave advice on the verified result.",
                                                    proof.pop("advice", "")), proof)
        return _result(item, title, DONE, _join(f"{who} verified {proof['verified']} of "
                                                f"{_n(proof['subjects'], 'record')}.", shown), proof)
    if stage == PARTIAL:
        left = "; ".join(f"{r['subject']} ({r['status']})" for r in rows if r["status"] != DONE)
        reasons = "; ".join(f"{r['subject']}: {r['said'].rstrip('.')}" for r in rows
                            if r["status"] != DONE and r["said"])[:600]
        return _result(item, title, PARTIAL, _join(f"{who} verified {proof['verified']} of "
                                                   f"{_n(proof['subjects'], 'record')}.", shown,
                                                   f"Still open: {left}." if left else f"{why.capitalize()}.",
                                                   f"Why: {reasons}." if reasons else "", _asks(proof)), proof)
    if stage == UNKNOWN:
        if proof.get("offer"):
            return _result(item, title, UNKNOWN, _join(shown, _asks(proof)), proof)
        return _result(item, title, UNKNOWN, _join(f"{who} replied, but nothing is verified: {why.rstrip('.')}.",
                                                   shown, _asks(proof)), proof)
    if stage == BLOCKED:
        if proof.get("offer"):
            return _result(item, title, UNKNOWN, _join(shown, _asks(proof)), proof)
        return _result(item, title, BLOCKED, _join(f"{who} was blocked: {why.rstrip('.')}.", shown), proof)
    if stage == evidence.ACCEPTED:
        return _result(item, title, PENDING, f"{who} accepted this and is still working on it.", proof)
    if stage == evidence.QUEUED:
        return _result(item, title, PENDING, f"Queued for {who}. Not picked up yet.", proof)
    if stage == evidence.FAILED:
        return _result(item, title, BLOCKED, f"{who} didn't finish this: {why.rstrip('.')}.", proof)
    return _result(item, title, PENDING, f"Not sent to {who} yet." + (
        f" Other work from {who} doesn't count: {why}." if why else ""),
        need=f"delegate the {title} again for the record the operator chose" if item.get("chosen") else "")


def chosen(items, offer, answer):
    """The outcomes after the operator picked one offered record, or None when the answer picks none."""
    pick = evidence.choose((offer or {}).get("choices") or [], answer)
    if not pick:
        return None
    return [{**i, "chosen": {**i.get("chosen", {}), offer["subject"]: pick["id"]}} if i["id"] == offer["outcome"]
            else i for i in items]


def aimed(binding, tool, args):
    """A fixed tool's inputs, pointed at the record the operator chose for its subject."""
    idents = binding.get("identities") or []
    inner = args.get("args") if tool == "datasift_account" else args
    if not isinstance(inner, dict) or not any(i.get("chosen") for i in idents):
        return args
    i, _ = evidence.resolve(idents, _asked_for(inner))
    if i is None or not idents[i].get("chosen"):
        return args
    record = idents[i]["ids"]["record"]
    if tool == "datasift_account":
        return {**args, "args": {**inner, "record": record}}
    return {**{k: v for k, v in args.items() if k != "address"}, "uuid": record}


def distrust(assignment):
    """True when anything this work holds was read for another owner, or names two owners.

    Work bound to one outcome is judged with that outcome, so the rest of the request survives.
    """
    payload = assignment.payload
    if origin.stale(payload):
        return True
    owners = origin.owners(payload)
    stack = list((payload.get("findings") or {}).values())
    while stack:
        f = stack.pop()
        came = _came(f)
        if f.get("bound") and assignment.tracked:
            continue
        if f.get("withheld") or origin.foreign(came.get("scope"), payload):
            return True
        origin.check(owners, came.get("owners") or [])
        stack += [s for s in f.get("sources") or [] if isinstance(s, dict)]
    for t in assignment.tables:
        came = t.get("origin") if isinstance(t.get("origin"), dict) else {}
        if origin.foreign(came.get("scope"), payload):
            return True
        origin.check(owners, came.get("owners") or [])
    return owners.conflict


def _filter_issue(w, share):
    if not share:
        return ""
    return calc.map_filter_mismatch(calc.map_filter(w.get("filter")), county=share.get("county", ""),
                                    state=share.get("state", ""), criteria=share.get("criteria"),
                                    exact=share.get("exact"))


def _filter(item, ev, done):
    who = item.get("to", "")
    title = "SiftMap filter" + (f" with {who.title()}" if who else "")
    if held := _held_back(item, ev, done, title, "a filter"):
        return held
    share = (_upstream(item, done) or {}).get("share") or {}
    stray = ""
    for w in reversed(_writes(ev, tools={"siftmap_filter_presets"})):
        if not w.get("ok") or w.get("action") != "create":
            continue
        if issue := _filter_issue(w, share):
            stray = stray or issue
            continue
        proof = {k: w.get(k) for k in ("tool", "action", "committed", "name")}
        if w.get("committed"):
            return _result(item, title, DONE, f"Saved {w.get('name') or 'the filter'}.", proof)
        return _result(item, title, PENDING, "Previewed only. Saving it needs your approval.", proof)
    if stray:
        return _result(item, title, PENDING, f"No matching filter was created. The one attempted doesn't count: "
                       f"{stray}.", {"mismatch": stray})
    holders = ev.holders(FILTER_SKILL)
    builder = who or ev.owner
    if builder and builder not in holders:
        others = f" {holders[0].title()} can." if holders else ""
        return _result(item, title, BLOCKED, f"Not created. {builder.title()} has no skill for SiftMap filters.{others}",
                       {"capability": False})
    if who:
        stage, proof, why = _delivered(item, ev, done)
        name = who.title()
        if proof.get("withheld"):
            return _result(item, title, BLOCKED, evidence.WITHHELD + ".", proof)
        if stage == evidence.QUEUED:
            return _result(item, title, PENDING, f"Queued for {name}. The filter isn't saved yet and needs your "
                           "approval.", proof)
        if stage == evidence.ACCEPTED:
            return _result(item, title, PENDING, f"{name} accepted this. The filter isn't saved yet.", proof)
        if stage == evidence.COMPLETED:
            return _result(item, title, PENDING, f"{name} replied, but no saved filter is confirmed.", proof)
        if stage in (evidence.FAILED, BLOCKED, UNKNOWN, PARTIAL):
            return _result(item, title, BLOCKED if stage in (evidence.FAILED, BLOCKED) else UNKNOWN,
                           f"{name} didn't finish this: {why.rstrip('.')}.", proof)
        return _result(item, title, PENDING, f"Not sent to {name} yet. No filter was created." + (
            f" Other work from {name} doesn't count: {why}." if why else ""))
    return _result(item, title, PENDING, "No filter was created.")


# ── together ─────────────────────────────────────────────────────────────────

def evaluate(assignment):
    items = assignment.goal.get("outcomes") or []
    ev = _Evidence(assignment)
    said = assignment.goal.get("objective") or assignment.payload.get("text", "")
    export = bool(re.search(r"\b(?:csv|export|spreadsheet|file|download)\b", said, re.I))
    feeds = {i.get("depends_on") for i in items}
    done = {}
    for item in items:
        kind = item["kind"]
        if kind == "combinations":
            out = _combinations(item, ev, export)
        elif kind == "overlap":
            out = _overlap(item, ev, export or "overlap" in feeds)
        elif kind == "buy_box":
            out = _buy_box(item, ev, export)
        elif kind == "map_search":
            out = _map_search(item, ev, export or bool(re.search(r"\b(?:every|all|list)\b", said, re.I)))
        elif kind == "status":
            out = _status(item, ev, done)
        elif kind == "handoff":
            out = _handoff(item, ev, done)
        elif kind == "filter":
            out = _filter(item, ev, done)
        else:
            continue
        done[item["id"]] = out
    return list(done.values())


def transfer(assignment, who, *, delegate=False, args=None):
    """(why work can't go to this teammate now, the binding to stamp on it)."""
    items = assignment.goal.get("outcomes") or []
    mine = {i["id"]: i for i in items if i.get("to") == who}
    if not mine:
        return "", None
    done = {r["id"]: r for r in evaluate(assignment)}
    ready = []
    for key, item in mine.items():
        r = done[key]
        if delegate and r["evidence"].get("waiting_on") == "combinations" \
                and done["combinations"]["status"] != PARTIAL:
            continue  # A teammate may be the one fetching those records.
        if r["status"] == NOT_NEEDED or r["evidence"].get("waiting_on") or r["evidence"].get("awaiting"):
            return f"Nothing goes to {who.title()}. {r['text']} Report the results you have.", None
        if r["evidence"].get("capability") is False or r["evidence"].get("no_lookups") \
                or r["evidence"].get("withheld"):
            return f"Nothing goes to {who.title()}. {r['text']}", None
        ready.append(item)
    args = args or {}
    request = str(args.get("request") or "").strip()
    if not ready or not request:
        return "", None
    tool = str(args.get("tool") or "analysis") if delegate else "hand_off"
    inputs = args.get("inputs") if isinstance(args.get("inputs"), dict) else {}
    refusal = ""
    for item in ready:
        binding, aliases, share = _binding(item, done, assignment.payload)
        issue = _sent(binding, share, aliases, tool, request, inputs, str(args.get("expected") or ""))
        if not issue:
            return "", evidence.stamp(binding)
        fixed = tool not in ("hand_off", "analysis", "read_objective")
        hint = ""
        if "doesn't carry" in issue:
            names = "; ".join(s[0] for s in binding["subjects"][:8] if s)
            hint = f" Put these in the inputs: {names}." if fixed else \
                f" Include the reference {binding['ref']} in the request; the verified result goes with it."
        elif "can't do this task" in issue or "analysis can't verify" in issue:
            hint = " Use read_objective." if who in _Evidence(assignment).holders("datasift-account") else \
                f" {who.title()} has no account access for that read. Tell the operator."
        elif "asked for advice" in issue:
            hint = " Use analysis."
        elif "isn't about" in issue or "contradicts" in issue or "redirects" in issue or "narrows" in issue:
            hint = f" Send exactly: {evidence.instruction(binding)}"
        refusal = refusal or f"Nothing went to {who.title()}: {issue}.{hint}"
    return refusal, None


def held_transfer(assignment, who, *, delegate=False, args=None):
    """Why work can't go to this teammate now. Empty when it can."""
    return transfer(assignment, who, delegate=delegate, args=args)[0]


def side_work(assignment):
    """Results of work added to this request while it ran."""
    lines = []
    for f in (assignment.payload.get("findings") or {}).values():
        if f.get("kind") != "assignment_add":
            continue
        asked = " ".join(str(f.get("request") or "").split())[:120]
        facts = f.get("facts")
        said = facts if isinstance(facts, str) and facts.strip() else ""
        if not f.get("ok"):
            said = f"No verified result. {str(f.get('error') or '')[:250]}".strip()
        lines.append(f"Added request ({asked}): {said[:900] or 'finished; its data is included above.'}")
    return lines


def gaps(results):
    """Only what another read or run in this turn could still fix."""
    return list(dict.fromkeys(r["need"] for r in results if r["need"]))


def proof(results):
    return [{k: v for k, v in r.items() if k not in ("need", "files", "share")} for r in results]


def overall(results):
    if all(r["status"] in SETTLED for r in results):
        return "verified"
    return "partial" if any(r["status"] in SETTLED | {PARTIAL} for r in results) else "blocked"


def render(results, extra=()):
    lines = [f"- {r['title']} [{r['status']}]: {r['text']}" for r in results]
    lines += [f"- {line}" for line in extra]
    still = [r["title"] for r in results if r["status"] not in SETTLED]
    if still:
        lines.append("Still open: " + "; ".join(still) + ".")
    return "\n".join(lines)


def write_record(tool, args, facts, failed):
    """What an inline write attempt proves. Only a committed, successful result counts as done."""
    action = str(args.get("action") or "")
    if tool.name == "datasift_account":
        if action != "set-status":
            return None
        inner = args.get("args") if isinstance(args.get("args"), dict) else args
        records = inner.get("records") or []
        if isinstance(records, str):
            parts = [p.strip() for p in records.split(",") if p.strip()]
            records = parts if parts and all(calc._ID_LIKE.fullmatch(p) for p in parts) else [records.strip()]
        sent = {"records": [str(r) for r in records] if isinstance(records, list) else [],
                "status": str(inner.get("status") or "")}
    elif jobs.preview_write_tool(tool) and tool.name == "siftmap_filter_presets" and action == "create":
        data = args.get("filter_data") or {k: args[k] for k in ("filters", "addresses") if args.get(k)}
        try:
            data = json.loads(data) if isinstance(data, str) else \
                {k: json.loads(v) if isinstance(v, str) and k in ("filters", "addresses") else v
                 for k, v in data.items()}
        except (ValueError, AttributeError):
            data = {}
        sent = {"filter": data if isinstance(data, dict) else {}}
    else:
        return None
    body = facts.get("result", facts) if isinstance(facts, dict) else {}
    body = body if isinstance(body, dict) else {}
    ok = not failed and isinstance(facts, dict) and facts.get("ok") is not False and not body.get("error")
    committed = ok and body.get("commit") is True and not body.get("failed")
    changes = body.get("changes")
    if "records" in sent:
        back = []
        for change in changes if isinstance(changes, list) else [body]:
            change = change if isinstance(change, dict) else {}
            ident = _identity(change.get("read_back"))
            if not evidence.known(ident) and (m := re.search(r"/property/([0-9a-f-]{36})/", str(change.get("path")))):
                ident = evidence.identity({"record": m[1]})
            back.append(ident)
        if any(map(evidence.known, back)):
            sent["returned"] = back
    return {"write": True, "tool": tool.name, "action": action, "ok": ok, "committed": committed,
            "changed": (len(changes) if isinstance(changes, list) else 1) if committed else 0,
            "name": str(args.get("name") or args.get("title") or "")[:80], "facts": {"commit": committed}, **sent}
