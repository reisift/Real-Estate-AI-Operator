"""The operator's "no lookups" limit on one request: no account access, live data or other outside reads.

Intake, the agent's turn, the queue and the worker all decide through here. The limit is saved on the task as
`no_lookups` and copied to every job that task starts, so a teammate's rewording, a correction or a resumed turn
can't drop it. It counts wherever it appears in the message, quotes included.

It sits beside the limits on spending and on changes. "Don't spend credits", "free data only", "no paid pulls",
"don't touch the CRM" and "no changes" still allow free reads, so they aren't read here.
"""
from __future__ import annotations

import re
import time
from functools import lru_cache

from . import intent, quotes

FIELD = "no_lookups"
REFUSED = ("Not run. The operator ruled out live data and changes for this request. "
           "Work only from what they gave you and the brain.")
# Jobs that read outside data. Everything else a limited task starts is advice or more of the same turn.
LIVE_JOBS = {"skill_job", "dataset_read", "read_objective", "batch_chunk", "scheduled_skill"}
# Tools a limited turn may still use: the team's own notes, its cost ledger, and asking a teammate's judgment.
OFFLINE_TOOLS = {"brain_search", "brain_read", "brain_list", "datasift_reference", "spend", "delegate"}

_NO = (r"(?:don['’]?t|do not|never|without|avoid|skip|refrain from|hold off on|no need to|"
       r"(?:can['’]?t|cannot|can not|shouldn['’]?t|should not|mustn['’]?t|must not|may not|won['’]?t|not to|"
       r"(?:not|aren['’]?t|isn['’]?t) (?:allowed|permitted|supposed) to|nobody (?:should|can|may)|"
       r"no ?one (?:should|can|may)|(?:don['’]?t|do not) want (?:you|anyone|anybody|them|\w+) to))")
_KIND = r"(?:live|real|actual|external|outside|account|crm|datasift|siftmap|sift|data|api|online|web|internet|new)"
_PLACE = r"(?:account|crm|datasift|siftmap|sift|api|database)"
_OURS = r"(?:(?:the|my|our|your|this|that|any|their)\s+)?(?:(?:live|real|actual)\s+)?(?:(?:datasift|sift|crm)\s+)?"
_ENDS = r"(?=\s*(?:$|[.,;:!?)\n—–-])|\s+(?:for (?:this|now|it)|on this|here|please|pls|at all|right now|this time|today|yet|or|and|needed|required|allowed|necessary|though|thanks)\b)"
_READS = (r"(?:access(?:ing)?|pull(?:ing)?|fetch(?:ing)?|search(?:ing)?|query(?:ing)?|check(?:ing)?|read(?:ing)?|"
          r"us(?:e|ing)|open(?:ing)?|hit(?:ting)?|call(?:ing)?|consult(?:ing)?|look(?:ing)? (?:at|in|into|up)|"
          r"go(?:ing)? (?:in|into)|log(?:ging)? (?:in|into)|connect(?:ing)? to|reach(?:ing)? out to|dig(?:ging)? into)")

_LIMIT = re.compile(
    # "no lookups", "without doing any live searches", "skip the API calls"
    rf"\b(?:no|zero|without|skip|avoid|{_NO})\s+(?:(?:do|doing|run|running|make|making|perform|performing|use|using|"
    rf"need|needing)\s+)?(?:(?:any|more|further|additional|the)\s+)*(?:{_KIND}\s+)*"
    r"(?:look[- ]?ups?|pulls?|searches|queries|api (?:calls?|requests?)|tool calls?|data pulls?|live reads?|"
    r"external calls?|outside calls?|web search(?:es)?)\b"
    # "no account access", "no access to the CRM", "no CRM"
    rf"|\b(?:no|zero|without)\s+(?:any\s+)?(?:(?:live|real|actual|outside|external)\s+)*{_PLACE}[- ]"
    r"(?:access|reads?|checks?|calls?|requests?|use|usage|connections?)\b"
    rf"|\b(?:no|zero|without)\s+(?:any\s+)?(?:access(?:ing)?|reads?|calls?|requests?)\s+(?:to|from|of|into|on)\s+{_OURS}{_PLACE}\b"
    rf"|\b(?:no|without)\s+(?:any\s+)?(?:{_OURS})?(?:crm|datasift|siftmap|api)(?:\s+account)?{_ENDS}"
    rf"|\b(?:no|without)\s+(?:my|our|the)\s+account{_ENDS}"
    # "no live data", "don't use account records"
    rf"|\b(?:no|without|(?:{_NO})\s+(?:us(?:e|ing)|pull(?:ing)?|read(?:ing)?|access(?:ing)?|fetch(?:ing)?|get(?:ting)?|"
    r"look(?:ing)? at|check(?:ing)?))\s+(?:any\s+)?(?:(?:my|our|the)\s+)?"
    r"(?:(?:live|real|actual|account|crm|datasift|external|outside)\s+(?:data|reads?|account|info|information)|"
    r"(?:live|real|actual|account)\s+records?)\b"
    # "don't access the account", "without looking anything up"
    rf"|\b{_NO}\s+(?:actually\s+|even\s+)?(?:look(?:ing)? (?:up )?anything|look(?:ing)? (?:it |them |this |that )?up|"
    r"(?:pull|fetch|search|query|access|check|read)(?:ing)? (?:anything|any (?:data|records?|info\w*)|"
    r"(?:the|my|our) (?:data|records)|data)\b"
    rf"|(?:{_READS})\s+(?:from\s+|anything (?:from|in)\s+|data from\s+)?{_OURS}{_PLACE}\b)"
    # "stay out of the account", "the CRM is off limits", "account access is off"
    rf"|\b(?:stay|keep|staying|keeping)\s+(?:(?:everyone|everybody|them|it|this)\s+)?(?:out of|away from|off(?: of)?)\s+{_OURS}{_PLACE}\b"
    rf"|\b{_PLACE}(?:\s+(?:access|data|lookups?))?\s+(?:is|are|stays?)\s+(?:off[- ]limits|off|disabled|not allowed|forbidden|prohibited)\b"
    rf"|\b{_PLACE} access (?:off|disabled|denied)\b"
    # The case is made up, or only what they gave counts.
    r"|\b(?:fictional|fictitious|made[- ]up|hypothetical|imaginary|pretend)\s+"
    r"(?:example|scenario|lead|case|deal|situation|seller|property|exercise)\b"
    r"|\b(?:this|it)(?:['’]s| is) (?:just |only |purely )?(?:a |an )?(?:fictional|fictitious|made[- ]up|hypothetical)\b"
    r"|\b(?:use|using|stick to|work (?:from|with)|based)\s+(?:only|just|solely)\s+(?:on\s+)?"
    r"(?:this|these|what i|the (?:facts|details|info\w*|example|scenario))\b"
    r"|\b(?:only|just) (?:use|work (?:from|with))\s+(?:what i|the (?:facts|details|info\w*) (?:i|above|here|provided|given))\b",
    re.I,
)
# "I have no account access", "leads without an API", "records with no lookups" describe something else.
_DESCRIBES = re.compile(
    r"\b(?:i|we|he|she|they|it|who|that|which|users?|callers?|team|sellers?|owners?|leads?|records?|properties|"
    r"contacts?|accounts?|deals?|lists?|tags?|cards?|ones|those|anyone|everyone)\s+"
    r"(?:(?:still|currently|also|now|really|just)\s+)?(?:have|has|had|having|got|get|gets|with|showing|shows?|show|"
    r"there(?:['’]s| is| are)|there (?:was|were)|was|were|is|are|been|made|did|ran)\s*$"
    r"|\b(?:there(?:['’]s| is| are| was| were| have been| has been)|(?:leads?|records?|properties|contacts?|deals?|lists?|"
    r"tags?|cards?|users?|callers?|ones|those|anyone|everyone|people|sellers?|owners?|zips?|counties|markets?) with)\s*$",
    re.I)
_FILTERS = re.compile(
    r"\b(?:leads?|records?|properties|contacts?|deals?|lists?|tags?|cards?|ones|those|anyone|everyone|people|sellers?|"
    r"owners?|zips?|counties|markets?|accounts?|users?)\s*$", re.I)
_ABOUT_THEM = re.compile(
    r"\b(?:i|we|he|she|they|sellers?|owners?|buyers?|callers?|users?|tenants?|customers?)\s+(?:\w+\s+)?$", re.I)
_MODAL = re.compile(r"(?:can|should|must|may|won|not|aren|isn)", re.I)
_ONLY_FREE = re.compile(r"\b(?:paid|metered|charged|costly|expensive)\b", re.I)

_GIVEN = (r"(?:facts?|details?|info|information|notes?|text|context|data|numbers|figures|examples?|scenarios?|"
          r"descriptions?|messages?|summary|summaries|inputs?|material|content|contents|snippets?|excerpts?|transcripts?|"
          r"screenshots?|attachments?|files?|cases?|situation|background|prompt|words|stuff|things?|knowledge|memory|"
          r"brain|docs|documentation|sops?|playbooks?)")
_MINE = (r"(?:below|above|here|provided|given|supplied|shared|pasted|attached|included|listed|shown|following|"
         r"(?:that |which )?(?:i|we)(?:['’]ve| have)? (?:gave|give|given|provided|provide|pasted|shared|sent|send|"
         r"included|wrote|written|typed|attached|supplied|listed|told|mentioned|said)|"
         r"in (?:this|my|the) (?:message|chat|prompt|thread|request|question)|from me)")
_SOURCE = (rf"(?:(?:this|these|that|those)(?: (?:\w+ ){{0,2}}?{_GIVEN})?(?=\s*(?:$|[.,;:!?\n)—–])|\s+(?:and|to|for|alone|only|please)\b)"
           rf"|(?:this|these|that|those|the|my|our|your)?\s*(?:(?:provided|given|supplied|shared|pasted|attached|"
           rf"following|above|below|included)\s+(?:\w+\s+)?{_GIVEN}|{_GIVEN}\s+{_MINE}|(?:this|these|my)\s+(?:\w+\s+)?{_GIVEN})"
           r"|(?:what|whatever|everything|anything)(?:['’]s| is)? (?:(?:i|we)(?:['’]ve| have| am|['’]m)?\b|below|above|here|"
           r"given|provided|pasted|shared|in (?:this|my|the) (?:message|chat|prompt|thread|brain)|you (?:already )?know)"
           r"|(?:the )?(?:above|below|following)(?=\s*(?:$|[.,;:!?\n]))"
           r"|(?:your|their|his|her) (?:own )?(?:memory|knowledge|head|brain|judg(?:e)?ment|experience|expertise)|"
           r"(?:general|existing) knowledge|(?:the )?(?:team )?brain)")
_USES = (r"(?:use|using|work(?:ing)? (?:from|with|off(?: of)?)|go(?:ing)? (?:off(?: of)?|by|on)|rely(?:ing)? on|"
         r"stick(?:ing)? (?:to|with)|base (?:it|this|that|your answer|the answer) on|based (?:up)?on|"
         r"answer(?:ing)? (?:from|with|using|based on)|draw(?:ing)? (?:on|from)|refer(?:ring)? to|"
         r"consider(?:ing)?|look(?:ing)? at|read(?:ing)?|limit (?:it|this|yourself|yourselves) to)")
_SOLELY = r"(?:only|just|solely|strictly|purely|exclusively|simply)"
_VIEW = r"(?:advice|guidance|opinions?|suggestions?|recommendations?|thoughts|input|feedback|ideas|tips|judg(?:e)?ment|brainstorm\w*|perspective)"
_WANTS = (r"(?:(?:i['’]?m|i am|we['’]?re|we are|i|we)\s+(?:(?:just|only|simply|really|merely)\s+)?"
          r"(?:looking for|asking for|after|want|need|seeking|would like)|i['’]d (?:just |only )?like|"
          r"(?:this|it|that)(?:['’]s| is)|(?:just |only )?(?:give|send|offer|provide)(?: me| us)?|looking for|asking for)")

_MORE = re.compile(
    # "keep it offline", "stay offline", "offline only"
    r"\b(?:keep|keeping|stay|staying|remain|make|do|doing|handle|answer|run|work|working|go)\s+"
    r"(?:(?:it|this|that|everything|things|them|all of (?:it|this)|(?:this|that|the) (?:\w+ )?\w+)\s+)?"
    r"(?:(?:completely|fully|strictly|totally|purely|entirely)\s+)?off[- ]?line\b"
    r"|\boff[- ]?line (?:only|mode)\b|(?:^|[.!?;:,\n])\s*(?:(?:please|just|strictly|purely)\s+)*off[- ]?line\s*(?=$|[.!?;,\n])"
    rf"|\b{_NO}\s+go(?:ing)? online\b|\b(?:no|without)\s+(?:any\s+)?(?:internet|web|online|network|external|outside)\s+"
    r"(?:access|use|usage|calls?|requests?|connections?|sources?|tools?|services?)\b"
    # "no data access", "no access to data", "no tools"
    r"|\b(?:no|zero|without)\s+(?:any\s+)?(?:(?:live|real|actual|outside|external|account|crm|customer|client)\s+)*"
    r"(?:data|records?|system|systems|tool|tools|backend)[- ](?:access|retrieval|fetching|gathering|collection|reads?|queries|querying)\b"
    r"|\b(?:no|zero|without)\s+(?:any\s+)?access(?:ing)?\s+(?:to\s+)?(?:(?:any|my|our|the|live|real|actual|outside|external)\s+)*"
    r"(?:data|records|systems?|tools?|internet|web)\b"
    rf"|\b(?:no|zero|without)\s+(?:any\s+)?(?:(?:live|new|fresh|extra|outside|external|additional)\s+)?(?:data|research|tools?|skills?){_ENDS}"
    rf"|\b{_NO}\s+(?:us(?:e|ing)|run(?:ning)?|call(?:ing)?|execut\w+)\s+(?:any\s+)?(?:(?:of )?(?:your|the|their)\s+)?(?:tools?|skills?){_ENDS}"
    rf"|\b{_NO}\s+(?:access|query|retrieve|fetch|pull|gather|collect|load|request|inspect|scan)(?:ing|ning)?\s+"
    r"(?:(?:any|my|our|the|live|real|actual|new|outside|external)\s+)*(?:data|anything|info|information|systems?)\b"
    r"|\b(?:data|live data) access (?:is )?(?:off|disabled|not allowed|forbidden|prohibited)\b"
    # "only use the notes below", "use only what I pasted", "stick to the facts given"
    rf"|\b{_SOLELY}\s+{_USES}\s+{_SOURCE}"
    rf"|\b{_USES}\s+{_SOLELY}\s+(?:(?:up)?on\s+)?{_SOURCE}"
    rf"|\b(?:based|base (?:it|this|that|your answer|the answer)|rely(?:ing)?|work(?:ing)?|answer(?:ing)?)\s+{_SOLELY}\s+"
    rf"(?:(?:up)?on|from|with|off(?: of)?)\s+{_SOURCE}"
    rf"|\b(?:stick(?:ing)? (?:to|with)|limit (?:it|this|that|yourself|yourselves) to|confine (?:it|this|yourself) to)\s+{_SOURCE}"
    rf"|\b{_USES}\s+{_SOURCE}\s+(?:only|alone|and nothing else)\b"
    r"|\b(?:answer|respond|reply|work|go|speak)(?:ing)?\s+(?:(?:it|this|that)\s+)?(?:(?:just|only|purely|solely)\s+)?"
    r"(?:from|off(?: of)?|out of)\s+(?:(?:your|their|his|her|own|general)\s+)*(?:memory|knowledge|head|experience)\b"
    # "advice only", "I'm just looking for advice", "only want your opinion"
    rf"|\b{_VIEW}\s+only\b|\b(?:advisory|advice)[- ]only\b"
    rf"|\b(?:i['’]?m|i am|we['’]?re|we are|i|we)\s+(?:just|only|simply|merely|purely)\s+"
    rf"(?:looking for|asking for|after|want|need|seeking|would like)\s+(?:(?:some|an?|your|their|his|her|general|quick)\s+)*{_VIEW}\b"
    rf"|\b{_WANTS}\s+(?:just|only|simply|merely|purely)\s+(?:(?:some|an?|your|their|his|her|general|quick)\s+)*{_VIEW}\b"
    rf"|(?:^|[.!?;:,\n—–])\s*(?:(?:please|actually|no)[\s,]+)*(?:just|only|purely|strictly)\s+"
    rf"(?:(?:some|an?|your|their|his|her|general|quick)\s+)*{_VIEW}\s*(?=$|[.,;!?\n]|\s+(?:please|for|on|here|from|thanks)\b)",
    re.I,
)


def _counts(text: str, match: re.Match) -> bool:
    said, before = match[0], text[max(0, match.start() - 60):match.start()]
    if _ONLY_FREE.search(said):
        return False
    if re.match(r"(?:no|zero)\b", said, re.I) and not said.casefold().startswith("no need"):
        return not _DESCRIBES.search(before)
    if re.match(r"without\b", said, re.I):
        return not _FILTERS.search(before)
    if _MODAL.match(said):
        return not _ABOUT_THEM.search(before)
    return True


def _more(text: str):
    for m in _MORE.finditer(text):
        said = m[0].strip()
        before = text[max(0, m.start() - 60):m.start()]
        if not _counts(text, m):
            continue
        # "we only use this", "they just want advice" describe someone else.
        if re.match(rf"{_SOLELY}|{_USES}|answer|respond|reply|work|go|speak|keep|stay|remain|make|do|handle|run", said, re.I) \
                and re.search(r"\b(?:i|we|he|she|they|it|who|sellers?|owners?|buyers?|callers?|users?|customers?|people)\s+"
                              r"(?:(?:can|could|will|would|should|usually|always|normally|currently|still|to)\s+)?$", before, re.I) \
                and not re.search(r"\b(?:want|need|like|have|let|ask|tell|told|asked)\s+\w+\s+(?:to\s+)?$", before, re.I):
            continue
        # "just use that" mid-sentence picks an option. Alone as an instruction it limits the source.
        if re.fullmatch(r"(?:just|simply)\s+\w+(?:\s+\w+)?\s+(?:this|that|these|those)", said, re.I) and not re.search(
                r"(?:^|[.!?;:,\n—–]|\b(?:and|but|please|actually|so)\s)\s*$", before, re.I):
            continue
        if re.search(r"\b(?:don['’]?t|do not|not|never)\s+$", before, re.I):
            continue
        yield m


def refused(text: str | None) -> bool:
    """These words rule out live data for the request, or say the case is made up."""
    text = str(text or "")
    return any(_counts(text, m) for m in _LIMIT.finditer(text)) or any(True for _ in _more(text))


def without(text: str | None) -> str:
    """The same words with the limit taken out, to read what they still ask for."""
    text = str(text or "")
    spans = [m.span() for m in _LIMIT.finditer(text) if _counts(text, m)] + [m.span() for m in _more(text)]
    chars = list(text)
    for start, end in spans:
        for i in range(start, end):
            if chars[i] not in ".,;:!?\n":
                chars[i] = " "
    return "".join(chars)


# ── One thing ruled out: "don't query our tags" ──────────────────────────────

SCOPE = "lookup_scope"
SCOPED = ("Not run. The operator ruled out part of this request, so only the other reads they named can run. "
          "No other reads, changes or spend.")
# Verbs that only ever mean reading. A bare "don't query our tags" leaves nothing live to run.
_READ_VERBS = (r"(?:quer(?:y|ying)|access(?:ing)?|inspect(?:ing)?|scan(?:ning)?|brows(?:e|ing)|scrap(?:e|ing)|"
               r"examin(?:e|ing)|audit(?:ing)?|review(?:ing)?|research(?:ing)?|investigat(?:e|ing)|prob(?:e|ing)|"
               r"download(?:ing)?|retriev(?:e|ing)|fetch(?:ing)?|dig(?:ging)? (?:in|into|through)|"
               r"go(?:ing)? (?:through|into)|pok(?:e|ing) (?:around|into|in)|snoop\w*(?: (?:in|into|through|around))?|"
               r"peek(?:ing)? (?:at|in|into)|view(?:ing)?|load(?:ing)?|analy[sz](?:e|ing)|consult(?:ing)?)")
# Verbs objectives.held() already stops. They narrow instead of stopping everything only beside another named read.
_HELD_VERBS = (r"(?:run(?:ning)?|pull(?:ing)?|read(?:ing)?|look(?:ing)? (?:at|in|into|up|through)|check(?:ing)?|"
               r"search(?:ing)?|count(?:ing)?|compar(?:e|ing)|rank(?:ing)?|collect(?:ing)?|export(?:ing)?|"
               r"grab(?:bing)?|calculat(?:e|ing))")
_DONT = (r"(?:don['’]?t|do not|never|without|avoid|refrain from|hold off on|no need to|not to|"
         r"(?:don['’]?t|do not) want (?:you|anyone|anybody|them|\w+) to|"
         r"(?:shouldn['’]?t|should not|mustn['’]?t|must not|can['’]?t|cannot|may not))")
_OBJECT = r"(?P<what>[^.,;:!?\n—–()]*?)(?=\s*(?:$|[.,;:!?\n—–()]|\s-\s)|\s+(?:but|and then|then|instead|just|only|while|unless|except|so|because|please|yet|today|right now|for now|for this|on this|this time|at all|here)\b)"
_TARGET = re.compile(rf"\b{_DONT}\s+(?:(?:actually|even|ever|go and|bother)\s+)?(?:(?P<read>{_READ_VERBS})|(?P<held>{_HELD_VERBS}))\b{_OBJECT}", re.I)
_ORDER = (r"(?:run|rerun|execute|pull|fetch|retrieve|get|grab|query|check|read|search|look (?:up|at|into)|count|list|"
          r"show|give|find|audit|review|inspect|scan|analy[sz]e|compare|rank|calculate|compute|generate|export|"
          r"collect|gather|load|open|tell me|bring me|send me|report on|summari[sz]e|how many|how much|"
          r"what(?:['’]s| is| are)|which)")
_ASKED = re.compile(
    r"(?:^|[.!?;:,\n—–]|\b(?:and|but|then|also|instead|just|only|please|pls|now|first|you|to)\s|"
    r"\b(?:have|get|let|ask)\s+(?:[\w@'’-]+\s+){1,2}?)\s*"
    rf"(?P<verb>{_ORDER})\b(?P<what>[^.!?;:\n—–]*)", re.I)
_STOP = set("""a an the my our your their his her its this that these those any all some every each of in on at for
    from to with about into through up me us i we you it them they is are was were be do does did have has had
    and or but not no now please pls just only also again actually instead then first can could would will should
    there here what which how many much more other another same new old current latest recent one ones thing things
    stuff anything everything something else data info information account accounts crm datasift sift api system
    report reports reporting lookup lookups look tool tools skill skills job task run pull check search query read
    result results number numbers count counts total totals summary list analysis review audit details detail
    today yesterday week month live real actual whole full quick big biggest top best get give show tell find
    let ask have want need""".split())
_KEEP = {"list": "list", "lists": "list", "task": "task", "tasks": "task", "count": "", "detail": "detail",
         "details": "detail"}
_SAME = {"lead": "record", "property": "record", "address": "record", "contact": "record", "home": "record",
         "house": "record", "siftline": "board", "card": "board", "phase": "board", "column": "board",
         "pipeline": "board", "siftmap": "map", "comping": "comp", "comparable": "comp", "arv": "comp",
         "filter": "preset", "note": "note", "log": "activity", "sale": "sold", "automation": "sequence"}


def _stem(word: str) -> str:
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith(("sses", "shes", "ches", "xes", "uses")):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith(("ss", "us", "is")):
        return word[:-1]
    return word


def topics(text: str) -> set[str]:
    """The words in a phrase that say which data or skill it's about."""
    out = set()
    for word in re.findall(r"[a-z0-9]+", str(text or "").casefold()):
        if word in _KEEP:
            word = _KEEP[word]
        elif word in _STOP or _stem(word) in _STOP or len(word) < 3:
            continue
        word = _stem(word)
        out.add(_SAME.get(word, word))
    return out


def _targets(text: str) -> list[re.Match]:
    found = []
    for m in _TARGET.finditer(text):
        before = text[max(0, m.start() - 40):m.start()]
        if _ABOUT_THEM.search(before) or re.search(r"\b(?:who|that|which|why|if)\s+$", before, re.I):
            continue
        if _ONLY_FREE.search(m[0]) or re.search(r"\b(?:credits?|usage|spend\w*|charg\w*|cost\w*|money|fees?)\b", m["what"], re.I):
            continue
        if m["read"] and re.match(r"consult|view|load|review|analy", m["read"], re.I) and not re.search(
                r"\b(?:my|our|the|any)\b", m["what"], re.I):
            continue  # "don't consult <teammate>" is about who's asked.
        if re.match(r"\s*(?:with|in with|on with|out|back|off|up on|over it)\b", m["what"], re.I):
            continue
        if intent.skill_only_limit(m["what"]):
            continue  # "don't run the buy box" declines a skill; it does not narrow lookups.
        found.append(m)
    return found


@lru_cache(maxsize=512)
def _scope(text: str) -> tuple[tuple[str, ...], tuple[str, ...], bool, tuple[tuple[int, int], ...]]:
    """(ruled out, still asked for, whether that leaves nothing live, where the prohibitions are)."""
    found = _targets(text) if text else []
    if not found:
        return (), (), False, ()
    blocked, vague = set(), False
    for m in found:
        named = topics(m["what"])
        vague = vague or not named
        blocked |= named
    rest = list(text)
    for m in found:
        rest[m.start():m.end()] = " " * (m.end() - m.start())
    own = quotes.masked("".join(rest))
    allowed = set()
    for m in _ASKED.finditer(own):
        lead = re.split(r"[.!?;:,\n—–]", own[:m.start("verb")])[-1]
        if re.search(r"\b(?:don['’]?t|do not|never|not|without|avoid|what|how|whether|why|when|if|should|would)\b", lead, re.I):
            continue
        if m["verb"].casefold() in ("which", "list", "count", "check", "read", "search", "review", "audit") and re.search(
                r"\b(?:the|a|an|my|our|this|that|of)\s*$", lead, re.I):
            continue
        what = re.split(r"\b(?:and|but|then)\s+(?=(?:don|do not|never|not|avoid|skip)\b)", m["what"], flags=re.I)[0]
        named = topics(what)
        if named and not named & blocked:
            allowed |= named
    spans = tuple(m.span() for m in found)
    if vague or not allowed:
        # The verbs held() knows keep their old, narrower stop when nothing else is asked for.
        return tuple(sorted(blocked)), (), any(m["read"] for m in found), spans
    return tuple(sorted(blocked)), tuple(sorted(allowed)), False, spans


def targeted(text: str | None) -> dict:
    """What a prohibition on one thing leaves: {"blocked": [...], "allowed": [...]}, {"blocked": [...]} when
    nothing live is left, or {} when there's no such prohibition."""
    blocked, allowed, nothing, _ = _scope(str(text or ""))
    if allowed:
        return {"blocked": list(blocked), "allowed": list(allowed)}
    return {"blocked": list(blocked)} if nothing else {}


def unscoped(text: str | None) -> str:
    """The words without a prohibition that only narrows the request. The narrowed scope still holds."""
    text = str(text or "")
    _, allowed, _, spans = _scope(text)
    if not allowed:
        return text
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _values(value) -> list[str]:
    if isinstance(value, dict):
        return [v for item in value.values() for v in _values(item)]
    if isinstance(value, (list, tuple)):
        return [v for item in value for v in _values(item)]
    return [value] if isinstance(value, str) else []


def permits(scope: dict, names, args: dict | None = None) -> bool:
    """Whether a narrowed request allows this read: it has to be one they named and none they ruled out."""
    blocked, allowed = set(scope.get("blocked") or ()), set(scope.get("allowed") or ())
    identity = topics(" ".join(str(n or "") for n in names))
    given = topics(" ".join(_values(args or {})))
    if (identity | given) & blocked:
        return False
    return bool(identity & allowed)


# ── A limit sent after the work started ──────────────────────────────────────

_FILLER = set("""actually wait no nope oh hey ok okay sorry please pls but and or also just so then now hold on
    i we you mean meant said want need to do it this that one for on here time right at all any more from there
    thanks thank keep go ahead answer work continue proceed make sure remember btw by the way though either
    changes change edits writes outreach spend spending charges""".split())
# Words that point back at work under way, or only say how to go on with it.
_WORK = set("""report reports task tasks job jobs request requests ask asks question questions one ones thing things
    run runs pull pulls search searches lookup lookups query queries assignment assignments analysis audit review
    check checks research investigation work item items part piece stuff case order command message prompt
    consultation consult inquiry project estimate summary brief""".split())
_BACK = set("""the a an of in with about regarding re for on to as per re: applies apply applying applied goes going
    same same's both all everything each every them they their these those its it's that's thats is are be was
    were am im i'm id i'd ill i'll ive i've we're lets let's let lets can could would will should shall may might
    must dont don't do does did not never instead rather only simply purely really still already again too either
    neither nor if when while until before after during within inside outside around under over off out up down
    give gives giving tell telling share sharing send sending provide providing offer offering bring say saying
    reply respond responding reply replying use using used stick sticking rely relying base based basing go
    handle handling finish finishing complete completing carry carry-on stay staying remain leave leaving skip
    skipping stop stopping avoid avoiding limit limiting restrict restricting forget drop ignore
    me us my mine our ours your yours yourself yourselves him his he she her them themselves everyone everybody
    anyone anybody nobody someone somebody team guys folks
    advice advise opinion opinions thoughts thought input feedback guidance suggestions suggestion ideas idea
    recommendations recommendation take takes view views judgment judgement perspective insight insights
    general quick short brief simple plain basic rough high level overview best guess estimate ballpark
    memory knowledge head brain experience expertise notes note facts fact details detail info information
    context example scenario description text material content contents above below earlier previous prior last
    latest first second third current ongoing pending running queued active existing original initial recent
    what whatever which who whom how where why gave given provided pasted shared sent told mentioned asked
    included wrote written typed attached supplied said know known knows knew have has had having got get
    getting think thinks thinking feel feels believe looking look asking seeking after need needs needed
    nothing none else other others anything something some much many few little bit enough fine good great
    cool yes yeah yep sure alright anyway anyways btw btw fyi quick note heads up mind changed correction
    hang sec second moment minute whoa whoops oops um uh hmm nah nvm nevermind scratch
    well like kind sort maybe probably definitely absolutely totally completely fully strictly
    data live real actual account crm datasift api external outside online offline internet web
    today tonight later yet anymore anymore's forward moving rest remaining remainder""".split())
_POINTS = re.compile(
    r"\b(?:(?:for|on|in|with|about|regarding|re|during|to|apply (?:that |this |it )?to|applies to|goes for)\s+"
    r"(?:that|this|those|these|the|my|our|your|both|all|each|every|either)\b(?:\s+[\w'’-]+){0,4}|"
    r"(?:that|this|those|these|the (?:last|previous|earlier|current|pending|running|first|second|other))\s+"
    r"(?:[\w'’-]+\s+){0,3}?(?:reports?|tasks?|jobs?|requests?|asks?|questions?|ones?|runs?|pulls?|search(?:es)?|"
    r"assignments?|analysis|audits?|reviews?|checks?|lookups?|quer(?:y|ies)|research|investigations?|work|thing)\b|"
    r"\b(?:i|we) (?:just )?(?:asked|sent|requested|said|mentioned)\b|\bwhat you(?:['’]re| are) (?:doing|working on|running)\b|"
    r"\b(?:for|on|with) (?:it|them|both|everything|all)\b|\b(?:keep|make|do|run|handle|answer) (?:it|that|this|them)\b)", re.I)
_SEPARATE = re.compile(
    r"\b(?:(?:new|another|separate|different|unrelated|second|next|other|quick|side) (?:question|request|ask|topic|"
    r"thing|task|subject|one)|separately|unrelated|on another note|changing (?:the )?(?:subject|topic)|"
    r"switching (?:gears|topics?)|by the way,? (?:can|could|what|how|why)|meanwhile|in the meantime|"
    r"while (?:you|that|it|they)\b[^.,;]{0,30}(?:work|run|wait|going|busy|doing))\b", re.I)
_FRESH = re.compile(
    r"(?:^|[.!?;:,\n—–]|\b(?:and|also|then|please|can you|could you|would you)\s)\s*"
    r"(?:(?:please|also|now|so|hey|ok|okay)[\s,]+)*"
    r"(?:ask|have|get|consult|check with|run|pull|find|show|explain|describe|draft|write|help|compare|review|"
    r"evaluate|assess|analy[sz]e|suggest|recommend|brainstorm|walk me|teach|summari[sz]e|look|check|tell me|"
    r"give me|what|how|why|when|where|who|which|should|is|are|can|could|would|do|does|i have|we have|there(?:['’]s| is| are))\b",
    re.I)
EVERY = re.compile(r"(?<!at )\b(?:all(?: of (?:them|it|those|these|that|my|our|the))?(?=\s*(?:$|[.,;!?]|of\b|(?:the |my |our |these |those )?"
                   r"(?:tasks|jobs|requests|reports|work|runs|pulls|pending|current|running|open|active)\b))|"
                   r"both(?: of them)?|everything|each(?: of them| one)|every ?(?:one|task|job|request|report)|"
                   r"any of (?:them|those)|across the board|everywhere)\b", re.I)


def _tokens(text: str) -> list[str]:
    found = re.findall(r"[a-z0-9]+(?:'[a-z]+)?", str(text or "").casefold().replace("’", "'"))
    return [w[:-2] if w.endswith("'s") and w not in _BACK else w for w in found]


# "No lookups, because the seller is touchy about it" only says why.
_BECAUSE = re.compile(r"\b(?:because|since|cause|cuz|due to|given that|seeing as)\b[^.!?;\n]*", re.I)
_CHANGES = re.compile(r"\b(?:make (?:it|that)|change (?:it|that|the)|use|switch|i meant|instead of|not \w+,? but)\b", re.I)


def _known(names) -> set[str]:
    return {w for n in names for w in _tokens(n)}


def _rest(text: str) -> str:
    """What a follow-up says besides its limit."""
    rest = list(without(text))
    for m in _targets(text):
        rest[m.start():m.end()] = " " * (m.end() - m.start())
    return "".join(rest)


def limits(text: str | None) -> bool:
    """These words carry a limit on lookups, whole or partial."""
    text = str(text or "")
    return refused(text) or bool(_targets(text))


def alone(text: str | None, names=()) -> bool:
    """A follow-up that only adds the limit to work already under way. A new request that carries one isn't."""
    return follow_up(text, names) == "attached"


def follow_up(text: str | None, names=(), about=()) -> str:
    """How a message with a limit relates to work under way: "attached" (it's about that work), "new" (it's its own
    request), "unclear", or "" when it carries no limit. `about` is the wording of the work under way."""
    text = str(text or "")
    if not limits(text):
        return ""
    rest = _BECAUSE.sub(" ", _rest(text))
    known = _FILLER | _known(names)
    left = [w for w in _tokens(rest) if w not in known]
    if not left:
        return "attached"
    if separate(rest):
        return "new"
    seen = {_stem(w) for a in about for w in _tokens(a)}
    extra = [w for w in left if w not in _BACK and w not in _WORK and _stem(w) not in seen]
    points = bool(_POINTS.search(text))
    fresh = bool(_FRESH.search(rest))
    if not extra:
        return "attached"
    if points and len(extra) <= 3 and not (fresh and len(left) > 8):
        return "attached"
    if fresh and len(extra) >= 2 and not points:
        return "new"
    if len(extra) >= 6 and not points:
        return "new"
    return "unclear"


def separate(text: str | None) -> bool:
    """These words say they're a different subject from the work under way."""
    return bool(_SEPARATE.search(re.sub(r"\b(?:the|my|that) (?:second|other|next) ", " ", str(text or ""), flags=re.I)))


def changes(text: str | None, names=(), about=()) -> bool:
    """Whether a correction that carries a limit also changes something about the work."""
    text = str(text or "")
    rest = _BECAUSE.sub(" ", _rest(text))
    if _CHANGES.search(rest) and not re.search(r"\b(?:use|stick)\b", rest, re.I):
        return True
    seen = {_stem(w) for a in about for w in _tokens(a)}
    known = _FILLER | _known(names)
    return any(w not in known and w not in _BACK and w not in _WORK and _stem(w) not in seen for w in _tokens(rest))


def refers(text: str | None, names=()) -> set[str]:
    """The words in a follow-up that could single out one piece of work."""
    text = str(text or "")
    rest = _BECAUSE.sub(" ", without(text))
    known = _FILLER | _known(names)
    return {_stem(w) for w in _tokens(rest)
            if w not in known and w not in _BACK and (w not in _WORK or w in (
                "report", "reports", "audit", "analysis", "estimate", "summary", "brief", "review", "research"))}


def mentions(text: str) -> set[str]:
    return {_stem(w) for w in _tokens(text)}


# ── Saved on the task ────────────────────────────────────────────────────────

HOLD = "lookup_hold"
HOLD_SECONDS = 600


def words(payload: dict, heard: str | None = None) -> list[str]:
    """What the operator said about this work. A teammate's note or a model's instructions aren't theirs."""
    text = payload.get("text") if heard is None else heard
    relayed = (payload.get("handed_off_by") or payload.get("kind") in ("specialist", "read_objective")
               or payload.get("read_only") or (payload.get("tool") and payload.get("delegated")))
    later = [*(payload.get("additions") or []), *(payload.get("questions") or []), *(payload.get("feedback") or [])]
    if relayed:
        return [str(p) for p in (payload.get("asked"), *later) if p]
    return [str(p) for p in (payload.get("original"), text, payload.get("asked"), *later) if p]


def _whole(payload: dict, heard: str | None = None) -> str:
    return quotes.joined(*dict.fromkeys(words(payload, heard)))


def expired(payload: dict | None) -> bool:
    """Nobody said which work a limit was for in time, so it holds on all of it."""
    hold = (payload or {}).get(HOLD)
    return bool(hold) and time.time() >= float(hold.get("until") or 0)


def holding(payload: dict | None) -> bool:
    return bool((payload or {}).get(HOLD)) and not expired(payload)


def off(payload: dict | None, heard: str | None = None) -> bool:
    """Whether live lookups are off for this task, saved or said."""
    payload = payload or {}
    if payload.get(FIELD) or expired(payload) or any(refused(p) for p in words(payload, heard)):
        return True
    scope = targeted(_whole(payload, heard))
    return bool(scope) and not scope.get("allowed")


def scope(payload: dict | None, heard: str | None = None) -> dict:
    """The narrowed set of reads this task may run, or {}."""
    payload = payload or {}
    said = targeted(_whole(payload, heard))
    return merge(payload.get(SCOPE) or {}, said if said.get("allowed") else {})


def merge(*scopes: dict) -> dict:
    """Two narrowed scopes together: everything either rules out, and only what both allow."""
    scopes = [s for s in scopes if s]
    if not scopes:
        return {}
    blocked = set().union(*(s.get("blocked") or () for s in scopes))
    allowed = set.intersection(*(set(s.get("allowed") or ()) for s in scopes)) - blocked
    return {"blocked": sorted(blocked), "allowed": sorted(allowed)}


def carried(payload: dict, *sources: dict) -> dict:
    """The limits a task passes on to whatever it starts or becomes."""
    every = (payload, *sources)
    if any(off(s) for s in every):
        return {FIELD: True}
    out = {}
    if narrowed := merge(*(scope(s) for s in every)):
        out[SCOPE] = narrowed
    if hold := next((s[HOLD] for s in sources if s.get(HOLD)), None):
        out[HOLD] = dict(hold)
    return out


def stamp(payload: dict, *sources: dict) -> dict:
    """Save the limit on `payload` when it or any task it came from has it. Nothing here lifts it."""
    payload.update(carried(payload, *sources))
    return payload


def allows(tool: str, skill: str = "", args: dict | None = None) -> bool:
    """Whether a limited turn may call this tool."""
    if skill or tool not in OFFLINE_TOOLS:
        return False
    return tool != "delegate" or ((args or {}).get("tool") or "analysis") == "analysis"
