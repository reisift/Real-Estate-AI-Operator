"""Assignment contracts and their evidence. A model can add requirements, never mark them satisfied."""
from __future__ import annotations

import json
import re
from copy import deepcopy

from . import calculations, config, datasets, evidence, intent, jobs, origin, outcomes, privacy, quotes, registry, skills
from .scope import STATE_CODES, STATE_NAMES

DISCOVERY = {"help", "api-search", "map-filter-keys", "record-filter-keys"}
OPERATIONS = {"filter", "group", "aggregate", "rank", "join"}
SOURCES = set(datasets.SOURCES) | (jobs._READS - DISCOVERY)
# A requirement for one of these is satisfied by any of its forms.
EQUIVALENT = {"siftmap": {"siftmap", "siftmap-filter"}}
_AGGREGATE = re.compile(
    r"\b(?:average|avg|mean|median|sum of|total (?:value|amount|price|equity|profit|fees?|sales? (?:price|amount)|"
    r"spend|cost)|minimum|maximum|min(?:imum)? and max|percent(?:age)? (?:of|that|with|are)|share of|how much)\b", re.I,
)
_MONTHS = "zero one two three four five six seven eight nine ten eleven twelve".split()
_STATE = re.compile(r"\b(?i:" + "|".join(sorted(map(re.escape, STATE_CODES), key=len, reverse=True))
                    + r")(?!\s+(?i:county)\b)\b|\b[A-Z]{2}\b")
_NO_SPEND = re.compile(
    r"\b(?:without|don['’]?t|do not|never|avoid) (?:open(?:ing)? (?:any |a |the )?(?:paid |property |siftmap )*details?"
    r"|us(?:e|ing) (?:any |my |our )?(?:credits?|property usage))\b", re.I,
)
_NEGATIVE = re.compile(
    r"\b(?:don['’]?t|do not|never|no need to|without|avoid|stop|not to|not asking (?:you )?to)\s+(?:actually\s+)?"
    r"(?:have|ask|delegate|run|pull|read|retrieve|look|check|search|get|rank|use|collect|list|show|open|compare|"
    r"fetch|export|give|grab|group|find|count|calculate|break down)\b"
    r"|\b(?:without|stop|avoid|instead of) (?:asking|delegating|running|pulling|reading|checking|searching|opening)\b"
    r"|\b(?:don['’]?t|do not|never) want (?:you|anyone) to\b"
    r"|\b(?:what if|what would|how would|how (?:do|can|should) (?:i|we|you)|should (?:i|we)|"
    r"could we|imagine|hypothetically|explain how|if (?:i|we|you) (?:ask(?:ed)?|were|wanted))\b", re.I,
)
# "do not use bedrooms" is a filter constraint on a real ask, not a hold.
_CONSTRAINT = re.compile(
    r"\b(?:don['’]?t|do not|never|without)\s+(?:actually\s+)?use\b[^.!?\n]{0,40}", re.I,
)
# "check if I have records in Duval" is an account lookup, not a hypothetical.
_HAVE_CHECK = re.compile(
    r"\b(?:check|see|tell me|how many|count|look(?: up)?|find)\b.{0,50}\bif (?:i|we|you) have\b"
    r"|\bif (?:i|we) have\b.{0,50}\b(?:records?|leads?|properties|addresses|in (?:the |my |our )?account)\b",
    re.I,
)
_ASKS = r"(?:(?<!i )(?<!we )(?<!they )have|ask|get|consult|check with|delegate (?:(?:this|it|that) )?to)"
_AND = r"(?:\s*,\s*(?:and\s+|&\s+)?|\s+(?:and|&|plus)\s+|\s*&\s*)"
# "Have <one> run comps and <two> check the record."
_THEN = (r"(?=\s+(?:to\s+)?(?:run|check|look|pull|review|find|get|read|count|compare|audit|rank|search|tell|"
         r"give|weigh|share|analy[sz]e|estimate|verify|confirm|handle|take|do|say)\b)")


def _known() -> dict[str, str]:
    return registry.team()


def _anyone(known: dict[str, str]) -> str:
    return rf"@?{registry._pattern(tuple(known))}(?![\w-])"


def _who(said: str, known: dict[str, str]) -> str:
    return known.get(" ".join(said.strip().lstrip("@").casefold().replace("’", "'").split()), "")


def helpers(text: str) -> list[tuple[int, int, str]]:
    """(start, end, agent) for every teammate the words put to work, including each name in a list."""
    known = _known()
    if not known or not text:
        return []
    text = _own(text)
    one = _anyone(known)
    found = []
    for match in re.finditer(rf"\b{_ASKS}\s+({one}(?:{_AND}{one})*)", text, re.I):
        for name in re.finditer(one, match[1], re.I):
            found.append((match.start(), match.start(1) + name.end(), _who(name[0], known)))
        clause = re.match(r"[^.!?;\n]*", text[match.end():])[0]
        for more in re.finditer(rf"{_AND}({one}){_THEN}", clause, re.I):
            found.append((match.start(), match.end() + more.end(1), _who(more[1], known)))
    return [f for f in found if f[2]]


# ── Asking teammates for their view ───────────────────────────────────────────

_OPINION = (r"(?:advice|opinions?|input|take|takes|thoughts?|views?|viewpoints?|perspectives?|feedback|"
            r"recommendations?|suggestions?|insights?|guidance|judgment|judgement)")
_LEAD_IN = (r"(?:(?:please|pls|just|now|so|then|and|also|ok|okay|hey|hi|alright|go ahead and|go|"
            r"(?:can|could|would|will) you|i (?:want|need|would like) you to|i['’]d like you to)[\s,]+)*")
_CONSULTS = (r"(?:ask|have|get|consult(?: with)?|check with|check in with|confer with|loop in|bring in|"
             r"run (?:this|it|that) (?:by|past)|delegate (?:(?:this|it|that) )?to)")
_OPENS = re.compile(rf"(?:^|[.!?;:\n,]|\b(?:actually|instead|but|i meant|scratch that|never ?mind)\b)\s*{_LEAD_IN}$", re.I)
_WEIGHING = re.compile(
    r"\b(?:what if|what happens|if (?:i|we|you)|should (?:i|we)|whether|how (?:do|can|could|should|would) (?:i|we|you)|"
    r"explain how|wonder\w*|curious|thinking (?:about|of)|don['’]?t|do not|never|not|no need)\b", re.I)
_REFUSES = (r"(?:don['’]?t|do not|never|no need to|without|avoid|stop|instead of|rather than|not)\s+(?:actually\s+)?"
            r"(?:ask(?:ing)?|consult(?:ing)?(?: with)?|delegat\w*(?: (?:this |it |that )?to)?|involv\w*|loop(?:ing)?(?: in)?|"
            r"bring(?:ing)?(?: in)?|check(?:ing)? with|confer(?:ring)? with)")
from . import lookups  # noqa: E402

_TAKES_BACK = r"(?:actually|wait|no|nope|nah|sorry|hmm+|oh|oops|hold on|hang on|on second thought|you know what|scratch that|never ?mind|instead|correction)"
_NO_CONSULT = re.compile(
    r"\b(?:no|without)\s+(?:any\s+)?delegation\b|\b(?:answer|handle|do) (?:this |it |that )?(?:by )?yourself\b"
    r"|\bkeep (?:this|it|that) (?:between us|to yourself)\b"
    r"|(?:^|[.!?;,\n])\s*(?:(?:actually|wait|no|please)[\s,]+)*(?:never ?mind|forget (?:it|that|about it)|cancel(?: that| it| this)?|"
    r"scratch that|stop(?: that| it)?)\s*(?=$|[.!?;,\n])", re.I)
_SWAPS = re.compile(r"\b(?:instead|rather than|in place of|not)\b", re.I)
_ADVICE = re.compile(
    rf"^\W*(?:(?:for|to (?:give|share|offer|provide))\s+(?:me\s+|us\s+)?(?:\w+\s+){{0,2}}?{_OPINION}\b"
    r"|(?:to\s+)?(?:weigh in|chime in|advise|recommend|suggest)\b"
    r"|(?:to\s+)?(?:tell|say|share|explain)?\s*(?:me\s+|us\s+)?(?:what|how|whether|why|which|if)\b[^.!?\n]{0,40}?"
    r"\b(?:think|thinks|would|should|recommend\w*|suggest\w*|feel)\b)", re.I)
# Where a change of mind can start: a new clause, or right after "actually" / "no wait".
_CLAUSE = r"(?:^|[.!?;:,\n—–(]|\s-\s|\b(?:but|and|or|so|then)\s)\s*"
_RETHINKS = rf"(?:(?:{_TAKES_BACK}|please|let['’]?s|lets|make (?:it|that)|i (?:mean|meant)|i guess|maybe|can you|could you)[\s,]+)"
_ONLY = r"(?:just|only|simply|solely|stick (?:with|to)|go with|keep it to|limit (?:it|this|that) to)"
_ASK_VERB = r"(?:ask|have|get|consult(?: with)?|check with|use|include|involve|talk to|go to|hear from|need|want)"
_PICK_ENDS = (r"(?=\s*(?:$|[.!?;:,\n)—–]|\s-\s)|\s+(?:please|pls|then|instead|for now|this time|on this|for this|here|today|"
              r"thanks|is fine|is enough|will do|for (?:advice|input|their|his|her|an?|some)|about|on|regarding|"
              r"and (?:not|leave|skip|no)|but|not)\b)")


def no_lookups(text: str) -> bool:
    """The operator ruled out live data for this request, or said the case is made up."""
    return lookups.refused(text)


_SELF_QUOTED = re.compile(
    r"""\bI (?:(?:just|already|literally|specifically)\s+)?(?:said|asked(?: you)?|told you|wrote)(?: earlier| before)?[\s,:]*"""
    r"""["“]([^"“”]+)["”]""", re.I)


def _own(text: str) -> str:
    """Only the operator's own words choose, drop or swap anyone. Quoted and pasted text is blanked in place.
    A teammate's name on its own in quotes is still that name, and so is the operator repeating their own ask."""
    text = str(text or "")
    if not re.search(r"""[>`~"“”„«'‘’]|&gt;""", text, re.I):
        return text
    known = _known()
    outer = quotes.masked(text)
    # Inside somebody else's quote, "I said" is theirs too.
    text = _SELF_QUOTED.sub(lambda m: m[0][:m.start(1) - m.start() - 1] + " " + m[1] + " "
                            if outer[m.start()] == m[0][0] else m[0], text)
    return quotes.masked(text, keep=lambda inside: bool(_who(inside, known)))


own_words = _own


def _named(said: str, known: dict[str, str]) -> list[str]:
    return [n for m in re.finditer(_anyone(known), said, re.I) if (n := _who(m[0], known))]


def _events(text: str, known: dict[str, str]) -> list[tuple[int, str, list[str]]]:
    """Everything these words say about who's consulted, in the order said: (where, what, who).
    what: ask, only (these and nobody else), swap (these instead), drop, stop."""
    text = own = _own(text)
    one = _anyone(known)
    names = rf"(?P<names>{one}(?:(?:{_AND}|\s+(?:or|nor)\s+){one})*)"
    picks = rf"(?P<names>{one}(?:{_AND}{one})*)"
    found: list[tuple[int, str, list[str]]] = []
    taken: list[tuple[int, int]] = []

    def add(match, what, who=(), at=None):
        if any(s < match.end() and match.start() < e for s, e in taken):
            return
        taken.append((match.start(), match.end()))
        found.append((match.start() if at is None else at, what, list(who)))

    for match in re.finditer(rf"\b{_REFUSES}\b(?:\s+(?:both\s+)?{names})?", text, re.I):
        if match["names"]:
            add(match, "drop", _named(match["names"], known))
        elif not re.match(r"not\b", match[0], re.I):
            add(match, "stop")
    for form in (rf"\b(?:instead of|rather than|in place of|except(?: for)?|excluding|skip|but not|, not|not)\s+{names}",
                 rf"\b(?:leave|keep)\s+{names}\s+out\b", rf"\b(?:leave|keep) out\s+{names}",
                 rf"(?:{_CLAUSE}|\b{_TAKES_BACK}[\s,]+){_RETHINKS}*(?:please\s+)?(?:drop|remove|forget(?: about)?|exclude|"
                 rf"ditch|lose|scratch|without|no need for|(?:we |i )?(?:don['’]?t|do not) need)\s+{names}(?!['’]s\s+(?!{_OPINION}))"):
        for match in re.finditer(form, text, re.I):
            add(match, "drop", _named(match["names"], known))
    for match in _NO_CONSULT.finditer(text):
        found.append((match.start(), "stop", []))

    # "Actually, just <one>.", "only ask <one>", "<one> only", "make it <two>", "<two> instead".
    for form, what in (
        (rf"(?:{_CLAUSE}|\b{_TAKES_BACK}[\s,]+){_RETHINKS}*{_ONLY}\s+{_ASK_VERB}\s+(?:both\s+)?{picks}", "only"),
        (rf"(?:{_CLAUSE}|\b{_TAKES_BACK}[\s,]+){_RETHINKS}*{_ONLY}\s+(?:both\s+)?{picks}"
         rf"(?:['’]s?\s+(?:\w+\s+)?{_OPINION})?{_PICK_ENDS}", "only"),
        (rf"(?:{_CLAUSE}|\b{_TAKES_BACK}[\s,]+){_RETHINKS}*{_ASK_VERB}\s+(?:just|only)\s+{picks}", "only"),
        (rf"(?:{_CLAUSE}|\b{_TAKES_BACK}[\s,]+){_RETHINKS}*(?:{_ASK_VERB}\s+)?{picks}\s+(?:only|alone)\b", "only"),
        (rf"(?:{_CLAUSE}|\b{_TAKES_BACK}[\s,]+){_RETHINKS}*(?:make (?:it|that)|i (?:mean|meant)|switch to|change (?:it |that )?to|"
         rf"replace (?:them |him |her |both )?with)\s+(?:{_ONLY}\s+)?{picks}{_PICK_ENDS}", "only"),
        (rf"(?:{_CLAUSE}){_RETHINKS}*{picks}\s+instead\b", "only"),
        (rf"\b(?:actually|no|nope|nah|wait|sorry|i mean|instead)[\s,]+{_RETHINKS}*{picks}"
         r"(?=\s*(?:$|[.!?;\n])|\s+(?:please|pls|then|for now)\b)", "only"),
    ):
        for match in re.finditer(form, own, re.I):
            clause = re.split(r"[.!?;\n]", own[:match.start("names")])[-1]
            if re.search(r"\b(?:what if|should (?:i|we)|whether|if (?:i|we))\b", clause, re.I):
                continue
            add(match, what, _named(match["names"], known), at=match.start("names"))

    forms = (
        rf"\b{_CONSULTS}\s+(?:both\s+)?{picks}",
        rf"\b(?:get|gather|collect|bring me|give me)\s+(?:me\s+)?(?:some\s+|an?\s+)?{_OPINION}\s+from\s+(?:both\s+)?{picks}",
        rf"\b(?:get|gather|collect|bring me|give me|i (?:want|need))\s+(?:me\s+)?{picks}(?=['’]s?\s+(?:\w+\s+)?{_OPINION}\b)",
    )
    for form in forms:
        for match in re.finditer(form, own, re.I):
            before = own[:match.start()]
            sentence = re.split(r"[.!?;\n]", before)[-1]
            if _WEIGHING.search(re.sub(rf"\b{_TAKES_BACK}\b", " ", sentence, flags=re.I)):
                continue
            lead = re.sub(rf"^\s*(?:(?:hey|hi|hello|ok|okay)[\s,]+)?{one}\s*", "", sentence, flags=re.I)
            lead = re.sub(rf"^\s*(?:{_TAKES_BACK}[\s,]+)+", "", lead, flags=re.I)
            if not (_OPENS.search(before) or re.fullmatch(rf"\s*{_LEAD_IN}", lead, re.I)):
                continue
            after = re.split(r"[.!?;\n]", own[match.end():])[0]
            swaps = re.search(rf"\b(?:{_TAKES_BACK})\b", sentence, re.I) or re.search(r"\binstead\b", after, re.I)
            adds = re.search(r"\b(?:also|too|as well|in addition)\b", sentence + " " + after, re.I)
            add(match, "swap" if swaps and not adds else "ask", _named(match["names"], known))
    return sorted(found, key=lambda e: e[0])


def _settle(text: str, owner: str = "") -> tuple[list[str], set[str], bool]:
    """(who's consulted once every change of mind is applied in order, who was taken off, whether anyone was asked)."""
    known = _known()
    if not known or not text:
        return [], set(), False
    chosen: list[str] = []
    dropped: set[str] = set()
    ever = False
    for _, what, who in _events(text, known):
        who = [n for n in dict.fromkeys(who) if n != owner]
        if what == "stop":
            chosen = []
        elif what == "drop":
            chosen = [n for n in chosen if n not in who]
            dropped |= set(who)
        elif what == "ask":
            chosen += [n for n in who if n not in chosen]
            dropped -= set(who)
            ever = ever or bool(who)
        else:
            if what == "swap" and not chosen:
                chosen = list(who)
            else:
                dropped |= set(chosen) - set(who)
                chosen = list(who)
            dropped -= set(who)
            ever = ever or bool(who)
    return chosen, dropped, ever


def excluded(text: str) -> set[str]:
    """Teammates the operator left out of this request, by name or by narrowing it to someone else."""
    return _settle(text)[1]


def consulted(text: str, owner: str = "") -> list[str]:
    """Teammates the operator plainly told this agent to consult, after any correction in the same words.
    A question about doing it isn't one."""
    return _settle(text, owner)[0]


def corrected(original: str, correction: str, owner: str = "") -> list[str]:
    """Who is still consulted after a correction. Naming someone instead replaces the earlier picks."""
    now = consulted(correction, owner)
    said = _own(correction)
    if now and _SWAPS.search(said) and not re.search(r"\b(?:also|too|as well)\b", said, re.I):
        return now
    return consulted(quotes.joined(original, correction), owner)


def repicks(text: str) -> bool:
    """These words change who's consulted on work already asked for."""
    known = _known()
    if not known or not text:
        return False
    events = _events(text, known)
    return any(what in ("only", "swap", "drop") for _, what, _ in events) or bool(
        consulted(text) and re.search(r"\b(?:instead|rather than|in place of)\b", _own(text), re.I))


def calls_off(text: str) -> bool:
    """A bare 'never mind' or 'cancel that'."""
    said = _own(text or "")
    return bool(_NO_CONSULT.search(said)) and len(said.split()) <= 8


# ── Advice or live work ───────────────────────────────────────────────────────
# Only the operator's own words can ask for live work. A model reaching for a live tool proves nothing.

_DOES = (r"(?:run|rerun|re-run|execute|perform|kick off|start|launch|generate|produce|prepare|compile|build|create|"
         r"make|save|set up|setup|add|update|edit|rename|delete|remove|merge|apply|configure|install|import|upload|"
         r"pull|fetch|retrieve|get|grab|gather|collect|query|access|check|double[- ]check|verify|validate|confirm|"
         r"look (?:up|at|into|through|over|for)|lookup|search|find|locate|identify|read|scan|inspect|review|audit|"
         r"analy[sz]e|evaluate|assess|measure|calculate|compute|count|tally|total|summari[sz]e|compare|rank|score|"
         r"sort|filter|group|break down|list|show|display|export|download|send|bring|return|provide|give|report|"
         r"research|investigate|dig into|go through|trace|skip[- ]trace|track|monitor|estimate|price|underwrite|comp|"
         r"overlay|map|load|open|sync|refresh|process|complete|finish|handle|do|take care of|work on|figure out|"
         r"work out|determine|see|tell (?:me|us)|let (?:me|us) know)")
_STRONG = (r"(?:run|rerun|re-run|execute|pull|fetch|retrieve|query|look up|lookup|search|count|tally|audit|export|"
           r"generate|calculate|compute|rank|compare|scan|inspect|investigate|underwrite|skip[- ]trace|grab|"
           r"check|find|list|show|read|review|analy[sz]e|get|build|create|make|save|set up|update|add)")
_TALKS = (r"(?:advise|recommend|suggest|weigh in|chime in|opine|brainstorm|explain|describe|discuss|talk|think|"
          r"consider|comment|critique|coach|teach|help|guide|walk|share|offer|say|answer|respond|reply|react|"
          r"weigh|ponder|imagine|draft|write|outline|propose|pitch|role ?play|practice|pretend|judge|weigh up|"
          r"come up with|spitball|ideate|clarify|elaborate|weigh)")
_DATA = (r"(?:reports?|reporting|lists?|listing|counts?|totals?|numbers?|figures?|stats|statistics|metrics?|kpis?|"
         r"data|dataset|records?|address(?:es)?|leads?|contacts?|comps?|comparables?|arv|estimates?|audits?|"
         r"analysis|analyses|breakdowns?|summar(?:y|ies)|exports?|csv|spreadsheets?|files?|results?|rankings?|"
         r"scores?|status(?:es)?|history|logs?|details?|info|information|brief|briefing|scorecard|dashboard|"
         r"snapshot|inventory|pipeline|tasks?|deals?|sales|transactions?|prices?|pricing|values?|valuation|"
         r"buyers?|owners?|properties|tags?|presets?|filters?|sequences?|fields?|boards?|usage|activity|"
         r"averages?|medians?|percentages?|rates?|trends?|overview|rundown|update|lookup|search|pull|scan|check|"
         r"findings|names|phone numbers?|emails?|notes|documents?|calls?|appointments?|offers?|contracts?)")
_MUSES = re.compile(
    r"\b(?:what|how|when|where|which|who|whether|why)\b(?:\s+(?!(?:has|have|had|is|are|was|were|need|needs|want|wants|going|got|used)\b)[\w'’-]+){0,4}?\s+(?:not\s+)?to\s+[a-z]+\b"
    r"|\b(?:should|shouldn['’]?t|ought|would|wouldn['’]?t|could|might|thinks?|thought|feels?|believes?|prefers?|"
    r"recommends?|suggests?|advises?|best (?:way|practice|approach)|better|ideal|matters?|important|"
    r"makes? sense|worth|wise|smart|in general|generally|typically|usually|normally)\b", re.I)
_FACTS = re.compile(
    r"^(?:how (?:many|much|long|often|far|old)\b"
    r"|(?:what|which|who|whose|where|when)\b.{0,80}?\b(?:is|are|was|were|do|does|did|has|have|had)\b"
    r"|(?:what|which|who|whose)(?:['’]s|['’]re)\b"
    r"|(?:what|which)\s+(?:[\w'’-]+\s+){0,3}?(?:we|i|they|it)\s+(?:have|had|got|own|use|ran|closed|bought|sold)\b"
    r"|(?:what|which)\s+(?:[\w'’-]+\s+){1,3}?(?:exist|remain|contain|match|need|have|has|are|is|changed|happened)\b"
    r"|what happened\b|who (?:owns|bought|sold|called|closed|has|had|owns)\b"
    r"|(?:if|whether)\s+(?:we|i|there|it|the|our|my|that|this)\b.{0,60}?\b(?:have|has|had|is|are|was|were|exists?|"
    r"owns?|closed|sold|called|replied|responded)\b)", re.I)
_ABSTRACT = re.compile(
    r"\b(?:best|worst|good|bad|right|wrong|purpose|point|goal|meaning|difference|definition|strategy|approach|"
    r"process|policy|rule|rules|principle|reason|benefit|risk|risks|pros|cons|downside|upside|idea|ideas|plan|"
    r"way|ways|steps?|tips?|mistakes?|pitfalls?|priorit(?:y|ies)|options?|alternatives?|means?|mean)\b"
    r"|^what(?:['’]s| is| are)\s+(?:an?\s+)?[\w-]+\s*$", re.I)
_LIVE_HINT = re.compile(
    r"\b(?:(?:from|in|inside|using|with|against|based on|off(?: of)?|across)\s+(?:(?:the|my|our|your)\s+)?"
    r"(?:(?:live|real|actual|current)\s+)?(?:account|crm|datasift|siftmap|database|live data|real data|actual data|"
    r"current data|live numbers|actual numbers|real numbers)|"
    r"(?:use|using|check|pull|with)\s+(?:(?:the|my|our)\s+)?(?:live|real|actual|current)\s+(?:data|numbers|records|account)|"
    r"(?:you|they|he|she) (?:can|may) (?:look|check|pull|query|access|search|run))\b", re.I)
_SPLIT = re.compile(r"[.!?;\n]+|,?\s+(?:and then|then|and also|after that|afterwards?|but first|first)\s+|,\s*(?:and\s+)?|\s+and\s+(?=(?:" + _STRONG + r")\b)", re.I)


_skills_seen: list = [None, set()]


def _skill_words() -> set[str]:
    """Words from the names of the skills this team has, so a new skill counts as something to ask for."""
    team = registry.roster()
    if _skills_seen[0] is not team:
        _skills_seen[:] = [team, {w for agent in team.values() for skill in agent.installed_skills()
                                  for w in lookups.topics(skill)}]
    return _skills_seen[1]


def _deliverable(what: str) -> bool:
    what = re.split(r"\b(?:about|regarding|on how|on what|on whether)\b", what, maxsplit=1, flags=re.I)[0]
    if re.search(rf"\b(?:{_OPINION}|help|assistance|ideas?|tips?|pointers?|second opinion|sanity check|gut check|"
                 r"strategy|plan|approach|explanation|guidance|direction|thoughts?|blessing|approval|permission)\b", what, re.I):
        return False
    return bool(re.search(rf"\b{_DATA}\b", what, re.I) or lookups.topics(what) & _skill_words())


def _factual(question: str) -> bool:
    question = question.strip(" ,:")
    if not question or _MUSES.search(question):
        return False
    if re.match(r"how (?:many|much)\b", question, re.I):
        return True
    return bool(_FACTS.search(question)) and not _ABSTRACT.search(question)


def _acts(rest: str, *, assigned: bool) -> bool:
    """Whether what a teammate is told to do is live work. `assigned` is "have <name> ..." or "get <name> to ..."."""
    rest = re.sub(r"^(?:(?:please|also|just|quickly|go|go ahead and|both|each|first|now|actually)\s+)+", "", rest.strip(), flags=re.I)
    if not rest:
        return assigned
    if re.match(rf"{_TALKS}\b", rest, re.I):
        return bool(_LIVE_HINT.search(rest))
    told = re.match(r"(?:tell|show|give|send|bring|provide|get|share with|let)\s+(?:(?:me|us|you)\s+)?(?:know\s+)?(.*)", rest, re.I)
    if told:
        what = told[1]
        if re.match(r"(?:what|how|when|where|which|who|whether|why|if)\b", what, re.I):
            return _factual(what) or bool(_LIVE_HINT.search(what))
        if re.search(rf"\b(?:{_OPINION}|ideas?|tips?|help)\b", what, re.I):
            return False
        return assigned or _deliverable(what)
    if re.match(r"(?:look|take a look|have a look|see|check)\s*(?:$|(?:at )?(?:this|that|it)\s*$)", rest, re.I):
        return assigned
    if re.match(rf"{_DOES}\b", rest, re.I):
        return True
    return assigned


def _wants_live(verb: str, rest: str) -> bool:
    """Whether one "ask/have/get <teammate> ..." asks that teammate for live work."""
    verb = " ".join(verb.casefold().split())
    rest = rest.strip(" ,:")
    if re.match(r"['’]s?\b", rest):
        return _deliverable(re.sub(r"^['’]s?\s*", "", rest))
    if _LIVE_HINT.search(rest) and not re.match(r"(?:what|how|when|where|which|whether)\s+to\b", rest, re.I):
        return True
    if verb in ("have",) or verb.startswith("delegate"):
        return _acts(re.sub(r"^(?:to\s+)", "", rest, flags=re.I), assigned=True)
    if verb == "get":
        if not rest or re.match(r"(?:on|onto|involved|in on|working|started|going|over here|in here)\b", rest, re.I):
            return True
        if told := re.match(r"to\s+(.*)", rest, re.I):
            return _acts(told[1], assigned=True)
        return _acts(rest, assigned=False)
    if told := re.match(r"to\s+(.*)", rest, re.I):
        return _acts(told[1], assigned=False)
    if asked := re.match(r"for\s+(.*)", rest, re.I):
        return _deliverable(asked[1])
    if re.match(r"(?:if|whether)\s+(?:they|he|she|it)\s+(?:can|could|will|would)\s+", rest, re.I):
        return _acts(re.sub(r"^(?:if|whether)\s+\w+\s+\w+\s+", "", rest, flags=re.I), assigned=False)
    if verb == "ask" or verb.startswith(("check", "confer")):
        return _factual(re.sub(r"^(?:about|on|regarding)\s+", "", rest, flags=re.I))
    return False


def _orders(text: str, known: dict[str, str] | None = None) -> bool:
    """Whether some clause of these words plainly orders live work or asks for a live fact."""
    for clause in _SPLIT.split(text):
        clause = (clause or "").strip(" ,:-—–")
        if known:
            clause = re.sub(rf"^(?:(?:hey|hi|hello|ok|okay)[\s,]+)?{_anyone(known)}[\s,:]*", "", clause, flags=re.I)
        clause = re.sub(rf"^(?:(?:{_TAKES_BACK}|first|also|then|and|but|next|um|uh|yeah)[\s,]+)*{_LEAD_IN}"
                        r"(?:(?:also|first|quickly|actually)\s+)*", "", clause, flags=re.I)
        if not clause:
            continue
        if _LIVE_HINT.search(clause) and not _MUSES.search(clause):
            return True
        if re.match(r"how (?:many|much)\b", clause, re.I) and not _MUSES.search(clause):
            return True
        if re.match(r"(?:i|we) (?:want|need|would like)\s+|i['’]d like\s+", clause, re.I):
            if _deliverable(re.sub(r"^\S+ \S+(?: like)?\s+", "", clause, flags=re.I)):
                return True
            continue
        order = re.match(rf"({_STRONG}|tell|give|send|bring|do|look at|look into|open|load|collect|gather)\b\s*(.*)", clause, re.I)
        if not order:
            continue
        verb, what = order[1].casefold(), order[2]
        if verb in ("tell", "give", "send", "bring", "get", "show"):
            what = re.sub(r"^(?:(?:me|us|back)\s+)*", "", what, flags=re.I)
            if re.match(r"(?:what|how|when|where|which|who|whether|why|if)\b", what, re.I):
                if _factual(what):
                    return True
            elif _deliverable(what) and not re.match(r"(?:one |a |an |the )?(?:\w+ )?(?:answer|response|reply)\b", what, re.I):
                return True
            continue
        if verb in ("make", "do", "add", "update", "save", "build", "create", "set up", "read", "review", "check",
                    "find", "list", "compare", "look at", "look into", "open", "load", "collect", "gather"):
            if re.match(r"(?:sure|certain|it|this|that|sense|up|out|with|in)\b", what, re.I) or not what:
                continue
            if _deliverable(what) or _ONE_ADDRESS.search(what):
                return True
            continue
        if what and not _MUSES.search(what):
            return True
    return False


def advice_only(text: str) -> bool:
    """A request to consult teammates that doesn't ask, in the operator's own words, for live work."""
    text = str(text or "")
    if not _settle(text)[2]:
        return False
    scope = lookups.targeted(text)
    if no_lookups(text) or held(text) or scope and not scope.get("allowed"):
        return True
    known = _known()
    one = _anyone(known)
    own = _own(text)
    for match in re.finditer(rf"{one}(?:{_AND}{one})*", own, re.I):
        rest = own[match.end():]
        if _ADVICE.search(rest) or re.match(rf"['’]s?\s+(?:\w+\s+)?{_OPINION}\b", rest, re.I):
            return True
    if re.search(rf"\b{_OPINION}\s+from\s+(?:both\s+)?{one}|\bconsult(?: with)?\s+{one}", own, re.I):
        return True
    outside = list(own)
    picked = False
    for match in re.finditer(rf"\b(?P<verb>{_CONSULTS}|{_ASK_VERB})\s+(?:(?:just|only|both)\s+)?(?P<names>{one}(?:{_AND}{one})*)",
                             own, re.I):
        before = re.split(r"[.!?;\n]", own[:match.start()])[-1]
        if re.search(r"(?:don['’]?t|do not|never|not|without|no need to|\bi|\bwe|\bthey)\s*$", before, re.I):
            continue
        tail = re.match(r"[^.!?;\n]*", own[match.end():])[0]
        tail = re.split(r",?\s+(?:and then|then|after that|afterwards?)\s+", tail, maxsplit=1, flags=re.I)[0]
        outside[match.start():match.end() + len(tail)] = " " * (match.end() - match.start() + len(tail))
        picked = True
        parts = re.split(rf"{_AND}{one}(?=\s)", tail, flags=re.I)
        verb = match["verb"] if re.fullmatch(_CONSULTS, match["verb"], re.I) else "have"
        if any(_wants_live(verb, part) for part in parts):
            return False
    if not picked:
        # "<name> only" or "<name> instead" on its own changes who's asked and says nothing new about the work.
        return False
    return not _orders("".join(outside), known)


_GUIDES = re.compile(
    r"^(?:(?:please|so|and|ok|okay|hey|quick question)[\s,]+)*"
    r"(?:(?:(?:can|could|would|will) you\s+)?(?:please\s+)?(?:tell|show|teach|remind|explain(?: to)?|help)\s+(?:me|us)\s+"
    r"(?:(?:understand|know|figure out|decide|learn)\s+)?|(?:i|we) (?:want|need|would like) to know\s+|"
    r"(?:i['’]m|i am|we['’]re|we are) (?:wondering|not sure|unsure)\s+|(?:any )?(?:ideas?|thoughts?|suggestions?) (?:on|for|about)\s+)?"
    r"(?:what|how|when|where|which|who|whether)(?:\s+(?!(?:has|have|had|is|are|was|were|need|needs|want|wants|going|got|used)\b)[\w'’-]+){0,3}?\s+(?:not\s+)?to\s+[a-z]+"
    r"|^(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:give|send|offer|share|provide)(?:\s+(?:me|us))?\s+"
    r"(?:(?:some|any|a few|your|a|an|general|quick)\s+)*(?:advice|guidance|tips?|pointers?|best practices?|suggestions?|"
    r"ideas?|coaching)\b"
    r"|^(?:(?:i|we) (?:need|want|could use|would like)|i['’]d like|(?:i['’]m|i am) looking for|any|got any|have any|"
    r"do you have any)\s+(?:(?:some|any|a few|your|general|quick)\s+)*(?:advice|guidance|tips?|pointers?|best practices?)\b"
    r"|^(?:please\s+)?(?:advise|coach|teach|guide)\s+(?:me|us)\b"
    r"|^(?:what(?:['’]s| is| are)\s+)?(?:(?:the|some|a|your)\s+)?(?:best|better|right|proper|ideal|smartest|recommended)\s+"
    r"(?:ways?|practices?|approach(?:es)?|strateg(?:y|ies)|methods?)\b"
    r"|^what (?:should|would|do) (?:i|we|you) (?:check|look (?:at|for)|watch(?: for)?|focus on|prioriti[sz]e|consider|"
    r"keep in mind|ask|say|avoid|know)\b", re.I)


def guidance(text: str) -> bool:
    """A direct request for how-to guidance, with nothing in it that orders live work."""
    own = _own(text)
    if not own.strip():
        return False
    known = _known()
    if _settle(own)[2] or _ONE_ADDRESS.search(own) or _LIVE_HINT.search(own):
        return False
    asks = False
    for clause in re.split(r"[.!?;\n]+", own):
        clause = clause.strip(" ,:")
        if known:
            clause = re.sub(rf"^(?:(?:hey|hi|hello|ok|okay)[\s,]+)?{_anyone(known)}[\s,:]*", "", clause, flags=re.I)
        if _GUIDES.search(clause):
            asks = True
            rest = re.split(r",?\s+(?:and then|then|and also|and)\s+", clause, maxsplit=1, flags=re.I)
            if len(rest) > 1 and _orders(rest[1], known):
                return False
        elif clause and (_orders(clause, known) or _factual(clause) and re.search(rf"\b{_DATA}\b", clause, re.I)):
            return False
    return asks


_ONE_ADDRESS = re.compile(
    r"\b\d{1,6}[a-z]?\s+(?:(?!(?:the|from|on|in|of|my|our|your|and|to|by|that|with|for|cards?|leads?|zips?)\b)"
    r"[\w'’.-]+\s+){1,4}?(?:st|street|rd|road|ave|avenue|dr|drive|ln|lane|ct|court|cir|circle|"
    r"blvd|boulevard|way|pl|place|ter|terrace|trl|trail|pkwy|parkway|hwy|highway|loop|run|cv|cove|pt|point)\b", re.I,
)


def clear_request(text: str, teammate="") -> bool:
    """Only a positive request. A later aside ('and I'm curious …') doesn't undo it."""
    if held(text):
        return False
    wanted = (_who(teammate, _known()) or teammate.casefold()) if teammate else ""
    explicit = next((start for start, _, name in helpers(text) if not wanted or name == wanted), None)
    if not teammate:
        request = re.search(
            r"\b(?:ask|get|delegate|retrieve|read|fetch|search|pull|check|find|rank|compare|calculate|count|list|show|give|export|"
            r"look up|look at|collect|grab|group|break down|filter|sort|figure out|work out|tell me (?:the|how|what|which)|"
            r"how many|how much|which|where (?:does|do)|"
            r"what(?:'s| is| are| was| were) (?:the |our |my |all )*(?:addresses|leads|records|properties|tasks|top zips|"
            r"average|avg|mean|median|total|sum|number|count|percent(?:age)?|share|highest|lowest|biggest|smallest|"
            r"most|least|min(?:imum)?|max(?:imum)?))\b", text, re.I,
        )
        if request and (explicit is None or request.start() < explicit):
            explicit = request.start()
    if explicit is None:
        return False
    prefix = text[:explicit]
    return not re.search(r"\b(?:thinking|curious|wondering|what do you think|tell me about)\b", prefix, re.I) or bool(
        re.search(r"\b(?:can you|please|i want you to|i need you to)\s*$", prefix, re.I)
    )


def open_goal(text: str) -> dict:
    """A teammate's handoff note is context. Its wording never becomes required reads or a set answer."""
    return {"objective": text, "required_data": [], "operations": [], "status": "open",
            "completion_criteria": "Resolve the request from verified findings. State any gaps."}


def held(text):
    # "Get every address without opening details" still asks for a free CRM read.
    cleaned = _NO_SPEND.sub("", lookups.unscoped(text))
    if cleaned and re.search(_REFUSES, cleaned, re.I) and (known := _known()) and consulted(cleaned):
        # "Have <one> run comps. Don't ask <two>." refuses one teammate, and _transfer_refused holds that.
        one = _anyone(known)
        cleaned = re.sub(rf"\b{_REFUSES}\s+{one}(?:(?:{_AND}|\s+(?:or|nor)\s+){one})*", " ", cleaned, flags=re.I)
    cleaned = _CONSTRAINT.sub(" ", cleaned)
    if _HAVE_CHECK.search(text or ""):
        cleaned = re.sub(r"\bif (?:i|we|you) have\b", " ", cleaned, flags=re.I)
    if not _NEGATIVE.search(cleaned):
        return False
    # A question that is the work itself is not a hold. Advice-shaped "should we" still is.
    if intent.work_question(cleaned) and not re.search(
            r"\b(?:don['’]?t|do not|never|no need to|without|avoid|stop|not to)\b", cleaned, re.I):
        return False
    return True


def _name_before(text, noun):
    """Only bind literal names. 'That board' and 'our county' must be resolved from context."""
    matches = re.findall(rf"([\w'’.-]+(?: +[\w'’.-]+){{0,5}}) +{noun}\b", text, re.I)
    for match in reversed(matches):
        name = re.split(r"\b(?:the|our|my|every|whole|entire|all|any|from|in|on|of|across|under|for|"
                        r"this|that|your|which|a|an|with|use|at|by|siftline|check|pull|list|"
                        r"rank|compare|search|to|and|instead|actually|uh|um|against|within|throughout|"
                        r"using|same|get|give|grab|show|read|retrieve)\b", match.casefold())[-1].strip()
        if name and name not in {"one", "each", "another", "which", "named"} and len(name.split()) <= 4:
            return name
    return ""


def _geography(text):
    county = _name_before(text, "county")
    hints = {"county": county} if county else {}
    for match in _STATE.finditer(text):
        if match[0] in {"IN", "OR", "ME", "HI", "OK", "ID"} and not re.search(
            r"(?:,|\bcounty|\bstate)\s*$", text[:match.start()], re.I
        ):
            continue
        state = STATE_CODES.get(match[0].casefold(), match[0])
        if state in STATE_NAMES:
            hints["state"] = state
    return hints


def _outcome_geography(text):
    """_geography, without the verbs that run into a county name ('cross-check Wake County')."""
    cleaned = re.sub(r"\b(?:cross[- ]?(?:check|referenc)\w*|filter(?:ed)?|only|just|about|over|into|match\w*|"
                     r"scan|analy[sz]e|review|run|build|create|make|find|count|look|see|now|is|are|was|then|"
                     r"also|please|specifically|limited|scoped?|restricted|focus(?:ed)?|through)\b", ",", text, flags=re.I)
    return _geography(cleaned)


def _tracked(goal, text):
    """A request for list combinations or Sold Properties overlap is judged outcome by outcome."""
    items = outcomes.requested(quotes.own_words(text), _outcome_geography)
    if not items:
        return goal
    for item in items:
        for field in ("county", "state"):
            if item.get(field):
                goal.setdefault(field, item[field])
        if item["kind"] == "overlap" and item.get("last_months"):
            goal["last_months"] = item["last_months"]
    goal.update(outcomes=items, required_data=outcomes.needs(items), operations=[],
                completion_criteria=outcomes.guidance(items), summary_only=False, include_rows=False)
    return goal


def contract(text: str, *, expected="", private=False, track=True) -> dict:
    """Start with the operator's words and high-confidence coverage constraints, not a script of API calls."""
    goal = open_goal(text)
    if expected:
        goal["completion_criteria"] = expected
    words = f"{text} {expected}".casefold()
    if not private and not clear_request(text):
        return goal
    if not private and no_lookups(text):
        # Limits stop live reads. They do not erase the outcomes the operator still asked to track.
        if track:
            _tracked(goal, text)
        goal["required_data"] = []
        return goal
    if not private and lookups.targeted(text):
        return goal
    every_phase = re.search(r"\b(?:each|every|any|all) (?:phase|column)s?\b", words)
    records_filter = re.search(
        r"\b(?:records? page|filter(?:ing)? (?:the |my |our )?records|records filters?)\b",
        words,
    )
    # "Audit 12 Main St, board and record" is about that property, not every card on the board.
    one_record = _ONE_ADDRESS.search(text) and not re.search(r"\b(?:every|each|all|whole|entire|across)\b", words)
    board = ((re.search(r"\bboard\b", words) or every_phase) and "message board" not in words
             and not records_filter and not one_record
             and re.search(r"\b(?:address(?:es)?|cards?|properties|leads?|records?|zip codes?|entire|whole)\b", words)
             and (every_phase or re.search(r"\b(?:whole|entire|across|underneath)\b", words)
                  or not re.search(r"\b(?:column|phase|hot|cold|warm)\b", words)))
    ranking = (
        re.search(r"\bzips?\b", words)
        and (
            re.search(r"\b(?:rank\w*|top|position)\b", words)
            or (re.search(r"\bmost\b", words) and re.search(r"\b(?:investor|transactions?)\b", words))
        )
        and re.search(r"\b(?:investor|transactions?|market finder|sold properties)\b", words)
    )
    sold_profile = bool(re.search(
        r"\b(?:buy box|buy block|list combination|prominent list|most (?:common|prominent) list)\b", words
    ))
    price_history = bool(re.search(
        r"\b(?:price history|wholesale (?:buy |purchase )?price|purchase price|"
        r"what (?:the |a )?flippers? (?:paid|bought)|bought (?:it|those|them) for)\b",
        words,
    ))
    groupings = re.findall(r"\b(?:group(?:ed)?|break(?:down| down))\b[^.!?\n]{0,65}?\bby (\w+)", words)
    grouping = groupings[-1] if groupings else None
    # A ZIP named for the buy box doesn't turn an overlap request into a ranking.
    if track and not (private or board or ranking and re.search(r"\b(?:rank\w*|position)\b", words)):
        _tracked(goal, text)
        if goal.get("outcomes"):
            return goal
    if board:
        goal["required_data"].append("board")
        goal["completion_criteria"] = expected or "Every phase and page checked; unique properties and explicit gaps."
        if name := _name_before(text, "board"):
            goal["board"] = name
        if not ranking and re.search(r"\b(?:in|within|from|for) (?:[\w'’.-]+ ){1,4}county\b", words):
            geography = _geography(text)
            if geography.get("county"):
                goal.update(where=geography, operations=["filter"])
    if ranking:
        # A question about the operator's leads needs a match, not just a market leaderboard.
        match_leads = board or re.search(r"\b(?:leads|(?:our|my|these|those) (?:records|addresses|properties))\b", words)
        if match_leads and not board:
            if re.search(r"\bpreset\b", words):
                goal["required_data"].append("preset-records")
            elif re.search(r"\b(?:tags?|lists?|records?)\b", words) and "list of" not in words:
                goal["required_data"].append("records")
        source = "sold-zips" if "sold properties" in words else "market-zips"
        if "\nCorrection:" in text:
            change = text.rsplit("\nCorrection:", 1)[1].casefold()
            if "market finder" in change and "sold properties" not in change:
                source = "market-zips"
        goal["required_data"].append(source)
        goal["market_source"] = source
        goal["operations"] = ["rank", "join"] if match_leads else ["rank"]
        goal.update(_geography(text))
        goal["completion_criteria"] = expected or (
            "Rank the entire comparison market. Account for every qualifying record or explain its gap."
        )
        if "investor" in words:
            goal["metric"] = "investor_transactions"
        spans = re.findall(r"\b(\d{1,3}|" + "|".join(_MONTHS[1:]) + r")[ -]months?\b", words)
        if spans:
            goal["last_months"] = int(spans[-1]) if spans[-1].isdigit() else _MONTHS.index(spans[-1])
        if (re.search(r"distress", words) or sold_profile) and "sold-properties" not in goal["required_data"]:
            goal["required_data"].append("sold-properties")
        if re.search(r"\bsystem lists?\b", words):
            goal["details"] = True
    aggregate = bool(_AGGREGATE.search(words))
    searched = outcomes.without_filter_builds(words)
    if not goal["required_data"]:
        if (re.search(r"\b(?:every|all)\s+(?:open |completed )?tasks?\b", words)
                or (grouping or aggregate) and re.search(r"\btasks?\b", words)):
            goal["required_data"].append("tasks")
            if status := re.search(r"\b(open|completed) tasks?\b", words):
                goal["where"] = {"completed": status[1] == "completed"}
                goal["operations"].append("filter")
        elif re.search(r"\bsift ?map\b|\bmap search\b", searched) and (grouping or aggregate or re.search(
                r"\b(?:all|every|each|results?|properties|how many)\b", words)
              ) and not re.search(
                r"\b(?:make|create|save|build)\b.{0,80}\bsift ?map\b.{0,40}\b(?:filter )?presets?"
                r"|\b(?:make|create|save|build)\b.{0,40}\b(?:filter )?presets?\b.{0,40}\bsift ?map",
                words,
              ):
            goal["required_data"].append("siftmap")
        elif "sold properties" in words and (grouping or aggregate or sold_profile or re.search(
                r"\b(?:address(?:es)?|sales? (?:price|amount|rows?|table)|sold (?:price|for)|distress\w*|"
                r"(?:investor|off[- ]market|on[- ]market|ai) scores?|each sale|every sale|all (?:the )?sales)\b", words)):
            goal["required_data"].append("sold-properties")
            spans = re.findall(r"\b(\d{1,3}|" + "|".join(_MONTHS[1:]) + r")[ -]months?\b", words)
            if spans:
                goal["last_months"] = int(spans[-1]) if spans[-1].isdigit() else _MONTHS.index(spans[-1])
            goal.update(_geography(text))
        elif "market finder" in words and re.search(r"\bneighbou?rhoods?\b", words):
            goal["required_data"].append("market-neighborhoods")
            goal.update(_geography(text))
        elif re.search(r"\bdeals?\b", words) and (grouping or aggregate or re.search(r"\b(?:all|every|each)\b", words)):
            goal["required_data"].append("deals")
        elif re.search(r"\b(?:usage history|property usage (?:history|log)|who (?:used|spent))\b", words):
            goal["required_data"].append("usage-history")
        elif re.search(r"\b(?:list|tag) (?:counts|sizes)\b|\b(?:biggest|largest|smallest) (?:lists|tags)\b"
                       r"|\b(?:records|properties) (?:are )?on each (?:list|tag)\b", words):
            goal["required_data"].append("tags" if re.search(r"\btags?\b", words) and "list" not in words else "lists")
        elif grouping and re.search(r"\b(?:preset|list|tag|records)\b", words):
            goal["required_data"].append("preset-records" if "preset" in words else "records")
        elif re.search(r"\b(?:all|every)\b.*\b(?:records?|properties)\b.*\bpreset\b", words):
            goal["required_data"].append("preset-records")
        elif (re.search(r"\b(?:all|every)\b.*\b(?:records?|properties)\b", words) and "sold properties" not in words
              and re.search(r"\b(?:tags?|lists?|filters?)\b", words)):
            goal["required_data"].append("records")
        elif (re.search(r"\b(?:average|avg|mean|median|sum of|total|percent(?:age)?|share of|minimum|maximum)\b", words)
              and re.search(r"\b(?:all|every|each|my|our|these|those|filtered|matching)\b[^.?!]*\b(?:records|properties|leads)\b"
                            r"|\brecords page\b", words) and "sold properties" not in words):
            goal["required_data"].append("preset-records" if re.search(r"\bpreset\b", words) else "records")
    if price_history:
        goal["price_history"] = True
        if "siftmap" not in goal["required_data"] and re.search(r"\b(?:sift ?map|flips?)\b", words):
            goal["required_data"].append("siftmap")
    if re.search(r"\bcustom fields?\b", words) and set(goal["required_data"]) & datasets.LOCATIONS:
        goal["custom_fields"] = True
    if goal["required_data"] and grouping and not ranking:
        goal["operations"].append("group")
        if grouping in {"title", "zip", "city", "county", "state", "status", "phase", "neighborhood"}:
            goal["group_by"] = grouping
        if re.search(r"\brank\w*\b", words):
            goal["operations"].append("rank")
    if goal["required_data"] and aggregate and not ranking:
        goal["operations"].append("aggregate")
    if not goal["required_data"] and private:
        goal["required_data"] = ["live-read"]
    if goal["required_data"]:
        if goal["required_data"][0] in set(datasets.SOURCES) - {"siftmap"}:
            goal["base"] = goal["required_data"][0]
        goal["summary_only"] = bool(re.search(
            r"\b(?:how many|no (?:file|list|csv|export)|(?:just|only) (?:a |the )?(?:count|total)|"
            r"(?:count|total) only|count (?:all|the|our|every))\b", words,
        ))
        goal["include_rows"] = not goal["summary_only"] and bool("join" in goal["operations"] or re.search(
            r"\b(?:addresses|(?:all|each|every|our) (?:leads?|address|property|records?|cards?|zips?)|"
            r"csv|export|list (?:of|all|every|the)|(?:show|give|return|retrieve|get|pull) (?:me )?(?:all|every))\b",
            words,
        ))
        if not private and (helper := next(iter(helpers(words)), None)):
            goal["helper"] = helper[2]
            first_part = re.split(r"\b(?:then|while|once|after)\b", words[helper[1]:], maxsplit=1)[0]
            if board and re.search(r"\b(?:board|phases?|columns?)\b", first_part):
                goal["helper_source"] = "board"
    return goal


def compact(facts):
    """Evidence for a follow-up is distinct from an earlier assistant's spoken answer."""
    if isinstance(facts, dict) and "result" in facts:
        facts = facts["result"]
    if isinstance(facts, list):
        facts = {"returned": len(facts), "sample_only": facts[:3]}
    if isinstance(facts, dict):
        keys = ("source", "product", "count", "total", "shown", "market", "window", "months", "totals",
                "summary", "zip_count", "sale_count", "applied", "warning", "address", "county", "state",
                "zip", "status", "arv", "dataset", "row_count", "scope", "coverage", "complete", "gaps")
        cut = {k: facts[k] for k in keys if k in facts}
        for key in ("zips", "sales", "cards", "records", "properties", "tasks", "deals", "events", "neighborhoods"):
            if isinstance(facts.get(key), list):
                cut[key + "_sample_only"] = facts[key][:3]
        facts = cut or facts
    raw = json.dumps(facts, ensure_ascii=False, default=str)
    return facts if len(raw) <= 1500 else {"excerpt_only": raw[:1400]}


def read_ok(facts):
    """A preview, clipped response, ambiguous autocomplete or ignored filter is not live evidence."""
    if isinstance(facts, dict):
        facts = facts.get("result", facts)
    if isinstance(facts, dict):
        return bool(facts) and not (
            facts.get("warning") or facts.get("error") or facts.get("excerpt_only")
            or facts.get("commit") is False or facts.get("ok") is False
            or "typed" in facts and "neighborhoods" in facts and "total" not in facts
        )
    return isinstance(facts, list) or type(facts) in (int, float)


def _normalized(value):
    return " ".join(re.findall(r"\w+", str(value).casefold()))


def _place_token(value):
    text = _normalized(value).removesuffix(" county")
    if not text or text in STATE_CODES or text.upper() in STATE_NAMES:
        return ""
    return text


def _table_places(table):
    """Geography and saved-set names that identify this pull."""
    places = set()
    scope = table.get("scope") or {}
    for field in ("county", "city", "neighborhood", "preset", "board", "filter"):
        if token := _place_token(scope.get(field)):
            places.add(token)
    applied = scope.get("applied") if isinstance(scope.get("applied"), dict) else {}
    for addr in applied.get("addresses") or []:
        if isinstance(addr, dict):
            for key in ("search", "name"):
                if token := _place_token(addr.get(key)):
                    places.add(token[:5] if str(addr.get("type") or "").casefold() == "zip" else token)
    filters = applied.get("filters") if isinstance(applied.get("filters"), dict) else scope.get("filters")
    if isinstance(filters, dict):
        for key in ("neighborhoods", "neighborhood", "zip_codes", "zips", "any_zip5", "city", "county"):
            value = filters.get(key)
            items = value if isinstance(value, list) else [value]
            for item in items:
                if token := _place_token(item):
                    places.add(token)
    query = scope.get("query") if isinstance(scope.get("query"), dict) else {}
    for key in ("zip", "city", "county", "neighborhood"):
        if token := _place_token(query.get(key)):
            places.add(token)
    for row in table.get("rows") or []:
        for field in ("zip", "city", "county", "neighborhood"):
            if token := _place_token(row.get(field)):
                places.add(token)
    return places


def _named_slice(goal, tables, calc):
    """True when the ask names one slice and the calculation used that slice's table."""
    text = f" {_normalized(goal.get('objective') or '')} "
    distinctive = []
    shared = set.intersection(*(_table_places(t) for t in tables)) if tables else set()
    for table in tables:
        unique = _table_places(table) - shared
        if any(f" {place} " in text for place in unique):
            distinctive.append(table)
    if len(distinctive) != 1:
        named_zips = set(re.findall(r"\b\d{5}\b", goal.get("objective") or ""))
        if len(named_zips) == 1:
            distinctive = [t for t in tables if named_zips <= _table_places(t)]
    used_id = calc.get("dataset")
    return len(distinctive) == 1 and distinctive[0]["id"] == used_id


def _needs_combine(goal, tables, calc, forms):
    """Compatible slices of one question must be combined unless the ask named one slice."""
    if not calc or calculations.compare_ask(goal.get("objective") or ""):
        return False
    complete = [t for t in tables if t.get("source") in forms and not t.get("issues")]
    if len(complete) < 2:
        return False
    combined = any(str(calc.get(key) or "").startswith(f"{form}+")
                   for form in forms for key in ("dataset", "comparison"))
    if combined:
        return False
    used = next((t for t in complete if t["id"] in (calc.get("dataset"), calc.get("comparison"))), None)
    if used is None:
        return False
    group = calculations.compatible_group(complete, used)
    if len(group) < 2:
        return False
    return not _named_slice(goal, group, calc)


def _scope_error(goal, source, scope):
    if goal.get("outcomes"):
        return outcomes.scope_error(goal["outcomes"], source, scope)
    if source == "board" and goal.get("board"):
        name = _normalized(goal["board"])
        title = _normalized(scope.get("board", ""))
        if title != name and _normalized(scope.get("requested_board", "")) != name:
            return f"the requested {goal['board']} board"
    if source not in datasets.COUNTY_SETS:
        return ""
    for field in ("county", "state"):
        if goal.get(field) and _normalized(scope.get(field, "")).removesuffix(" county") != _normalized(goal[field]):
            return f"the requested {field}: {goal[field]}"
    if goal.get("last_months") and scope.get("last_months") != goal["last_months"]:
        return f"the latest {goal['last_months']} available months"
    if scope.get("filters") and not re.search(
        r"\b(?:filter|only|neighborhood|single[- ]family|sfr|condo|distressors?|equity|years?|"
        r"beds?|baths?|vacant|absentee|price|value|lot|in (?:my|our) records)\b", goal["objective"], re.I,
    ):
        return "the full county without extra sales filters"
    return ""


def snapshot(task):
    """Carry scope and source numbers separately from prose. Never copy an entire dataset into history."""
    goal = task["payload"].get("objective") or {}
    proof = task["result"]["evidence"].get("facts") or {}
    if not isinstance(proof, dict):
        proof = {}
    calc = proof.get("calculation", {})
    return {
        "as_of": str(task["finished_at"]), "status": goal.get("status"), "gaps": goal.get("gaps", []),
        "reads": proof.get("reads", []),
        "datasets": [{k: t[k] for k in ("scope", "source", "row_count", "complete", "gaps")}
                     for t in proof.get("datasets", [])],
        "calculation": {k: v for k, v in calc.items() if k != "preview_only"},
        **({"outcomes": [{k: o[k] for k in ("title", "status", "text")} for o in proof["outcomes"]]}
           if proof.get("outcomes") else {}),
        **({"other_calculations": proof["other_calculations"]} if proof.get("other_calculations") else {}),
    }


def _separate(old, new, objective):
    """True when an earlier calculation answers something the new one doesn't replace."""
    def family(source):
        return "siftmap" if source in EQUIVALENT["siftmap"] else source
    before = {family(s) for s in (old.get("base"), old.get("join")) if s}
    after = {family(s) for s in (new.get("base"), new.get("join")) if s}
    if not before & after:
        return True
    return (calculations.compare_ask(objective) and not old.get("join") and not new.get("join")
            and old["dataset"] != new["dataset"] and "+" not in str(old["dataset"]) + str(new["dataset"]))


def _tool(name, description, properties, required, run):
    schema = {"type": "object", "properties": properties, "required": required, "additionalProperties": False}
    return skills.Tool(name, "", dict(name=name, description=description, input_schema=schema), run)


class Assignment:
    def __init__(self, payload):
        self.payload = payload
        self.private = payload.get("kind") == "read_objective" or bool(payload.get("read_only"))
        self.tables = payload.get("datasets") or []
        self.goal = deepcopy(payload.get("objective") or {})
        if not self.goal and (self.private or payload.get("assignment")):
            self.goal = contract(payload["text"], private=self.private, expected=payload.get("expected", ""))
        saved = payload.get("checkpoint") or {}
        self.reads = list(saved.get("inline_reads", []))
        if self.goal.get("helper") == payload.get("owner") and not self.private:
            self.goal.pop("helper", None)
        self.calculation, self.rows, self.spec = {}, [], {}
        self.earlier = []  # (facts, rows, spec) for other datasets, oldest first
        self.agent, self.handed_to, self.handoff = None, "", {}
        if self.goal.get("outcomes") and self._relayed():
            self.goal = contract(self.goal.get("objective") or payload.get("text", ""), track=False)
        self.connected = origin.connection()
        # A correction can drop the tracked outcomes and keep sealed reads. Those stay checked.
        kept = saved.get("seal") or any(isinstance(f, dict) and (f.get("origin") or f.get("withheld"))
                                        for f in (payload.get("findings") or {}).values())
        self.distrusted = bool(self.sealing or kept) and (
            origin.foreign(saved.get("seal"), payload) or outcomes.distrust(self))
        if self.distrusted:  # Nothing from a doubtful owner reaches a calculation, a model or an answer.
            self.tables, self.reads = [], []
            self.payload = {**payload, "datasets": [], "findings": {}}
            saved = {}
        self._sync_steps()
        for spec in [*saved.get("earlier", []), *([saved["calculation"]] if saved.get("calculation") else [])]:
            try:
                self.calculate(spec)
            except ValueError:
                # The inputs may have been retired by a correction. Require new proof.
                pass

    def _relayed(self):
        return bool(self.private or any(self.payload.get(k) for k in (
            "handed_off_by", "internal", "delegated", "practice_id", "status_only", "feedback_only")))

    @property
    def tracked(self):
        return bool(self.goal.get("outcomes"))

    @property
    def sealing(self):
        """Whether reads made for this work are stamped with their owner."""
        return bool(self.goal.get("outcomes") or self.payload.get("seal")
                    or isinstance(self.payload.get("bound"), dict) and self.payload["bound"].get("sealed"))

    @property
    def began(self):
        """The owner this turn started for."""
        return origin.held(self.payload) or origin.scope(self.payload, self.connected)

    @property
    def moved(self):
        return self.sealing and origin.connection() != self.connected

    def seal(self, children):
        for job in children:
            job["payload"].update({**origin.seal(self.payload), "seal": self.began})

    def calculations(self):
        """Every calculation still standing, the latest last."""
        return [*self.earlier, *([(self.calculation, self.rows, self.spec)] if self.calculation else [])]

    def kept(self):
        """Specs to carry across a pause, beside the latest one."""
        return [spec for _, _, spec in self.earlier]

    def _sync_steps(self):
        """Mark planned steps done when a verified dataset for their source is already in self.tables."""
        steps = self.goal.get("steps")
        if not isinstance(steps, list):
            return
        verified = [t for t in self.tables if not t.get("issues")]
        for step in steps:
            if step.get("status") == "done":
                continue
            match = next((t for t in verified if t.get("source") == step.get("source")), None)
            if match:
                step["status"] = "done"
                step["dataset_id"] = match.get("id")
                step["row_count"] = len(match.get("rows") or [])

    @property
    def managed(self):
        return self.private or bool(self.goal.get("required_data") or self.tables) or any(
            f.get("kind") in ("read_objective", "dataset_read") for f in (self.payload.get("findings") or {}).values()
        )

    def plan(self, args):
        needs, ops = args.get("required_data"), args.get("operations", [])
        if (not isinstance(needs, list) or not needs or not all(isinstance(n, str) and n in SOURCES for n in needs)
                or not isinstance(ops, list) or not all(isinstance(s, str) and s in OPERATIONS for s in ops)
                or not all(isinstance(args.get(k), str) and args[k].strip() for k in ("objective", "completion_criteria"))):
            raise ValueError("Give the objective, actual source names and the result that will satisfy the request.")
        raw_steps = args.get("steps")
        planned_steps = []
        if raw_steps is not None:
            if not isinstance(raw_steps, list) or not raw_steps:
                raise ValueError("steps must be a non-empty list of ordered read steps.")
            seen_ids: set[str] = set()
            for item in raw_steps:
                if not isinstance(item, dict):
                    raise ValueError("Each step must be an object with id, source and args.")
                sid = item.get("id")
                if not isinstance(sid, str) or not sid.strip() or sid in seen_ids:
                    raise ValueError(f"Each step needs a unique id (problem with {sid!r}).")
                deps = item.get("depends_on") or []
                if not isinstance(deps, list) or not all(isinstance(d, str) and d in seen_ids for d in deps):
                    raise ValueError(f"Step '{sid}' depends_on must reference earlier step ids.")
                source = item.get("source")
                step_args = item.get("args") if isinstance(item.get("args"), dict) else {}
                normalized_args = datasets.validate_step(
                    source, step_args,
                    needs_columns=item.get("needs_columns"),
                    needs_filters=item.get("needs_filters"),
                    deferred=bool(deps),
                )
                seen_ids.add(sid)
                planned_steps.append({
                    "id": sid, "source": source, "args": normalized_args,
                    "depends_on": list(deps),
                    "needs_columns": list(item.get("needs_columns") or []),
                    "needs_filters": list(item.get("needs_filters") or []),
                    "status": "pending",
                })
                if source not in needs:
                    needs = [*needs, source]
        self.goal.setdefault("objective", self.payload["text"])
        ordered_needs = list(dict.fromkeys([*self.goal.get("required_data", []), *needs]))
        self.goal.update(
            plan=args["objective"][:600], plan_criteria=args["completion_criteria"][:600], status="open",
            required_data=ordered_needs,
            operations=sorted(set(self.goal.get("operations", [])) | set(ops)),
        )
        if planned_steps:
            self.goal["steps"] = planned_steps
            self._sync_steps()
        return {"ok": True, "requirements": self.goal, "note": "The plan is not a result. Run the first ready step now."}

    def calculate(self, spec):
        before = self.calculations()
        self.calculation, self.rows, self.spec = {}, [], {}
        objective = self.goal.get("objective") or self.payload.get("text", "")
        asked = self.payload.get("text") or objective
        if (self.payload.get("reuse_saved") and self.tables
                and not intent.saved_covers(asked, self.tables, spec, self.payload.get("original") or "")):
            raise ValueError(
                "Those saved rows don't match this request. Run a new search for the requested scope, "
                "or name a filter the saved rows can verify."
            )
        try:
            facts, rows = calculations.analyze(self.tables, spec, objective=objective)
        except ValueError:
            if self.tracked:
                self.earlier = before
            raise
        if self.tracked or not (self.private or self.payload.get("handed_off_by") or self.payload.get("internal")
                                or self.goal.get("market_source") or "board" in self.goal.get("required_data", [])):
            self.earlier = [c for c in before if _separate(c[0], facts, objective)][-4:]
        self.calculation, self.rows, self.spec = facts, rows, spec
        return {"ok": True, "verified": facts}

    def _primary(self):
        """The calculation the contract is about. A later one on another dataset doesn't displace it."""
        if not self.earlier or self.tracked or not self.calculation:
            return
        every = self.calculations()
        for pick in reversed(every):
            self.calculation, self.rows, self.spec = pick
            if not self._gaps():
                self.earlier = [c for c in every if c is not pick]
                return
        self.calculation, self.rows, self.spec = every[-1]

    def tools(self, agent, children):
        self.agent = agent

        def collect(request):
            if request.get("source") in datasets.SOLD_SETS and self.goal.get("last_months"):
                args = request.get("args") or {}
                if isinstance(args, dict) and "months" not in args and "last_months" not in args:
                    request = {**request, "args": {**args, "last_months": self.goal["last_months"]}}
            job = datasets.branch(agent, request, self.payload["text"])
            if not self.goal:
                self.goal.update(contract(self.payload["text"], track=not self._relayed()))
            source = request["source"]
            args = job["payload"]["args"]["args"]
            if self.tracked and (refused := outcomes.unasked_read(self.goal, source)):
                raise ValueError(refused)
            if source in datasets.COUNTY_SETS:
                # Explicit date lists are checked against the available window on return.
                check = dict(args, last_months=self.goal.get("last_months")) if "months" in args else args
                if source not in datasets.SOLD_SETS:
                    check = dict(check, last_months=6)
                if issue := _scope_error(self.goal, source, check):
                    raise ValueError(f"This assignment needs {issue}.")
            steps = self.goal.get("steps")
            if isinstance(steps, list) and steps:
                self._sync_steps()
                by_id = {s["id"]: s for s in steps}
                pending_for_source = [s for s in steps if s.get("source") == source and s.get("status") != "done"]
                if pending_for_source:
                    ready = [s for s in pending_for_source
                             if all(by_id[d].get("status") == "done" for d in s.get("depends_on", []))]
                    if not ready:
                        blocked = pending_for_source[0]
                        dep_id = next(d for d in blocked["depends_on"] if by_id[d].get("status") != "done")
                        dep = by_id[dep_id]
                        raise ValueError(
                            f"Step '{blocked['id']}' cannot run yet; complete '{dep['id']}' ({dep['source']}) first."
                        )
            needs = self.goal.setdefault("required_data", [])
            if source not in needs:
                needs.append(source)
            if not any(j["retry_key"] == job["retry_key"] for j in children):
                children.append(job)
            return {"ok": True, "pending": job["retry_key"]}

        def reference(_):
            page = config.REPO_ROOT / "reference" / "datasift-api.md"
            return {"ok": True, "source": "Local DataSift API reference; use api-search for the published catalog",
                    "text": page.read_text(encoding="utf-8")}

        string = {"type": "string"}
        return [
            _tool("plan_reads", "Define the evidence, ordered steps, filters, columns and operations needed for any "
                  "multi-step account question. Use alongside the first ready read. Pass steps in execution order "
                  "with depends_on, needs_columns and needs_filters so dependencies, details/custom_fields flags "
                  "and valid filters are verified upfront. Never substitute a sample.",
                  {"objective": string, "required_data": {"type": "array", "items": {"type": "string", "enum": sorted(SOURCES)}},
                   "operations": {"type": "array", "items": {"type": "string", "enum": sorted(OPERATIONS)}},
                   "steps": {"type": "array", "items": {"type": "object", "properties": {
                       "id": string,
                       "source": {"type": "string", "enum": sorted(datasets.SOURCES)},
                       "args": {"type": "object"},
                       "depends_on": {"type": "array", "items": string},
                       "needs_columns": {"type": "array", "items": string},
                       "needs_filters": {"type": "array", "items": string},
                   }, "required": ["id", "source", "args"]}},
                   "completion_criteria": string}, ["objective", "required_data", "completion_criteria"], self.plan),
            _tool("datasift_reference", "Read the team's API reference: routes, filters, pagination and usage rules.",
                  {}, [], reference),
            _tool("read_dataset", "Collect every page of one free, read-only source privately, for any question "
                  "about a whole set: averages, totals, breakdowns, rankings, matches or lists. Sources and args: "
                  + "; ".join(f"{name}: {text}" for name, text in datasets.GUIDE.items())
                  + ". Several ZIPs, cities or neighborhoods of the same search belong in one query "
                  "(siftmap zips, or sold-properties filters.zips / neighborhoods). Split only when the API "
                  "needs a separate county. Never pass top, limit, a subset or paging. Only coverage, the "
                  "column list with types, and a preview come back; analyze_data uses the stored rows. "
                  "Over 5,000 rows, narrow the filter.",
                  {"source": {"type": "string", "enum": sorted(datasets.SOURCES)}, "args": {"type": "object"}},
                  ["source", "args"], collect),
            _tool("analyze_data", "Compute over returned dataset IDs, or a source name. A source name unions "
                  "every compatible slice of that source (same filters and window, different ZIP, city, county, "
                  "state or neighborhood). A compare of places uses one dataset ID per side. County ZIP and "
                  "neighborhood universes stay one county. On any column "
                  "listed in the manifest, including custom.<label> fields. "
                  "where: {column: value | [any of] | {eq|ne|in|not_in|gt|gte|lt|lte|between|contains|exists: v}}; "
                  "a row missing a filtered value is reported as unverified, never dropped silently. "
                  "group_by: a column or up to three, a date as column:month or :year. "
                  "metrics: [{op: count|count_distinct|sum|avg|median|min|max|share, field}] for the whole set, "
                  "or per group. Lists: use <column>_count (e.g. avg of list_count). share is the percent true. "
                  "rank_by: any numeric column of the result (count or a metric name like avg_sale_amount after "
                  "grouping). limit: top N output rows. join + on: left-join another dataset; with rank_by the "
                  "entire right side is ranked first (e.g. dataset=board, join=sold-zips, on=zip, "
                  "rank_by=investor_transactions; county and state are checked automatically). "
                  "include_rows only for an explicitly requested list or file. No model-supplied rows.",
                  {"dataset": string, "where": {"type": "object"},
                   "group_by": {"type": ["string", "array"], "items": string},
                   "metrics": {"type": "array", "items": {"type": "object", "properties": {
                       "op": {"type": "string", "enum": sorted(calculations.METRICS)}, "field": string},
                       "required": ["op"]}},
                   "rank_by": string, "descending": {"type": "boolean"}, "limit": {"type": "integer"},
                   "join": string, "on": string, "include_rows": {"type": "boolean"}},
                  ["dataset"], self.calculate),
        ]

    def record(self, tool, args, result, failed):
        if self.tracked and tool.skill:
            try:
                wrote = outcomes.write_record(tool, args, json.loads(result), failed)
            except ValueError:
                wrote = None
            if wrote:
                self.reads.append(wrote)
                return
        if tool.name != "datasift_account" or args.get("action") not in (jobs._READS - DISCOVERY) | {"map-detail"}:
            return
        try:
            facts = json.loads(result)
        except ValueError:
            facts = {"excerpt_only": result[:500]}
            failed = True
        self.reads.append({"action": args["action"], "ok": not failed and read_ok(facts), "facts": compact(facts)})
        if self.payload.get("bound") and isinstance(args.get("args"), dict):
            self.reads[-1].update(target=args["args"], raw=privacy.mask_phones(facts))
            if self.sealing:
                self.reads[-1]["origin"] = origin.stamp(self.payload)

    def _live_checks(self, report=None):
        """What this bound investigation really read for each subject, from reads the runtime recorded."""
        reads = [{**r, "facts": r["raw"]} for r in self.reads if "raw" in r]
        for finding in (self.payload.get("findings") or {}).values():
            if finding.get("action"):
                reads.append({"action": finding["action"], "ok": finding["ok"] and not finding.get("unverified"),
                              "facts": finding.get("facts"), "target": finding.get("target"),
                              "origin": finding.get("origin"), "withheld": finding.get("withheld")})
        return outcomes.live_checks(self.payload["bound"], reads, self.tables, self.payload, report)

    def _withhold(self):
        self.goal = {k: v for k, v in self.goal.items() if k not in ("awaiting", "offer", "errors")}
        if self.goal.get("outcomes"):
            self.goal["outcomes"] = [{k: v for k, v in i.items() if k != "chosen"} for i in self.goal["outcomes"]]
        self.goal.update(status="blocked", gaps=["a verified account connection"])
        return evidence.WITHHELD + ".", origin.stop(self.payload), []

    def sources(self):
        reads = [{k: v for k, v in r.items() if k != "raw"} for r in self.reads]
        for finding in (self.payload.get("findings") or {}).values():
            action = finding.get("action")
            if action and action not in DISCOVERY:
                reads.append({"action": action, "ok": finding["ok"] and not finding.get("unverified"),
                              "agent": finding["agent"],
                              "facts": compact(finding.get("facts")), "error": finding.get("error")})
            elif finding.get("kind") in ("read_objective", "assignment_add") and finding["ok"]:
                facts = finding.get("facts")
                if isinstance(facts, dict):
                    reads.extend(facts.get("reads", []))
        return reads

    def gaps(self):
        """Check sources, coverage and computation, never a claim in prose."""
        if not self.managed or self.distrusted:
            return []
        if self.tracked:
            return outcomes.gaps(outcomes.evaluate(self))
        self._primary()
        return self._gaps()

    def _gaps(self):
        reads = {r["action"] for r in self.sources() if r["ok"]}
        missing = []
        calc = self.calculation
        tables = [t for t in self.tables if not t["issues"]]
        available = {t["source"] for t in tables}
        findings = list((self.payload.get("findings") or {}).values())
        helper = self.goal.get("helper")
        helpers = [f for f in findings if f.get("kind") == "read_objective"]
        if helper:
            actual = [f for f in helpers if f["agent"] == helper and f["ok"]]
            if not actual and not any(f["agent"] == helper and f.get("action") in reads
                                      and f.get("ok") and not f.get("unverified") for f in findings):
                missing.append(f"verified findings from {registry.label(helper)}")
            if self.goal.get("helper_source") == "board":
                verified = {
                    d["dataset"] for f in actual if isinstance(f.get("facts"), dict)
                    for d in f["facts"].get("datasets", [])
                    if d.get("source") == "board" and d.get("complete") and not _scope_error(self.goal, "board", d["scope"])
                }
                if not verified or calc.get("base") == "board" and calc["dataset"] not in verified:
                    missing.append(f"the complete board from {registry.label(helper)} via read_objective")
        # A second, unrelated answer from the same employee never repairs a failed branch.
        for finding in helpers:
            if not finding["ok"] and not any(
                other["ok"] and all(other.get(k) == finding.get(k) for k in ("agent", "request", "expected"))
                for other in helpers
            ):
                missing.append("the delegated finding")
        if not self.goal.get("required_data") and not (reads or available):
            missing.append("a verified result")
        for source in self.goal.get("required_data", []):
            forms = EQUIVALENT.get(source, {source})
            if source == "live-read":
                if not reads and not available:
                    missing.append("a verified account read")
            elif not forms & (available if source in datasets.SOURCES else reads):
                missing.append(f"complete {source} data")
            elif source in datasets.SOURCES:
                candidates = [t for t in tables if t["source"] in forms]
                combined = any(str(calc.get(key) or "").startswith(f"{form}+")
                               for form in forms for key in ("dataset", "comparison"))
                if source in (calc.get("base"), calc.get("join")) and not combined:
                    candidates = [t for t in candidates if t["id"] in (calc["dataset"], calc.get("comparison"))]
                errors = [_scope_error(self.goal, source, t["scope"]) for t in candidates]
                if errors and all(errors):
                    missing.append(errors[0])
                if (calc and (calc.get("base") in forms or calc.get("join") in forms)
                        and _needs_combine(self.goal, tables, calc, forms)):
                    missing.append(f"combine every compatible {source} dataset")
        if calc:
            for source in {calc.get("base"), calc.get("join")} - {None}:
                forms = EQUIVALENT.get(source, {source})
                if source not in self.goal.get("required_data", []) and _needs_combine(self.goal, tables, calc, forms):
                    missing.append(f"combine every compatible {source} dataset")
        if not self.goal.get("required_data") and any(t["issues"] for t in self.tables):
            missing.append("complete collection coverage")
        for step in self.goal.get("operations", []):
            if step not in calc.get("operations", []):
                missing.append(f"analyze_data: {step}")
        if self.goal.get("custom_fields"):
            used = [t for t in tables if t["source"] in datasets.LOCATIONS
                    and (not calc or t["id"] == calc.get("dataset"))]
            if not any("custom_fields" in t.get("coverage", {}) for t in used):
                missing.append("read the records with custom_fields: true")
        if self.goal.get("details"):
            used = [t for t in tables if t["source"] in datasets.LOCATIONS
                    and (not calc or t["id"] == calc.get("dataset"))]
            if used and not all(t.get("coverage", {}).get("details") for t in used):
                missing.append("read the records with details: true")
        if calc:
            if (base := self.goal.get("base")) and calc["base"] != base:
                missing.append(f"use {base} as the base dataset")
            if (group := self.goal.get("group_by")) and calc.get("group_by") != group:
                missing.append(f"group by {group}")
            if (market := self.goal.get("market_source")) and (calc.get("join") or calc["base"]) != market:
                missing.append(f"use {market} for the ranking")
            if ("rank" in self.goal.get("operations", []) and datasets.ZIP_SETS.intersection(self.goal["required_data"])
                    and not calc.get("market")):
                missing.append("rank the county ZIP dataset")
            if self.goal.get("include_rows") and calc.get("group_by") and "group" not in self.goal.get("operations", []):
                missing.append("return individual rows, not just group counts")
            filters = set(self.goal.get("where", {}))
            if calc.get("join") in datasets.ZIP_SETS:
                filters.update(("county", "state"))
            if (calc["base"] == "board" or calc.get("join") in datasets.ZIP_SETS) and set(calc["where"]) - filters:
                if not re.search(r"\b(?:only|filter|status|hot|cold|warm|named phase|city|with zip|in zip)\b",
                                 self.goal["objective"], re.I):
                    missing.append("match every qualifying property, without extra filters")
            if not calculations.matches_filters(calc["where"], self.goal.get("where", {})):
                missing.append(f"apply the requested filters: {self.goal['where']}")
            if self.goal.get("metric") and (calc["rank_by"] != self.goal["metric"] or not calc["descending"]):
                missing.append("rank by investor_transactions descending")
            if calc.get("coverage_gaps"):
                missing.append("complete base dataset")
        if self.goal.get("price_history"):
            if "map-detail" not in reads:
                missing.append("open map-detail for price history")
            metrics = (calc or {}).get("metrics") or {}
            if any("estimated" in name.casefold() and "value" in name.casefold() for name in metrics):
                missing.append("purchase price is not estimated value")
        self._sync_steps()
        for step in self.goal.get("steps") or []:
            if step.get("status") != "done":
                missing.append(f"step '{step['id']}' ({step['source']})")
        return list(dict.fromkeys(missing))

    def problems(self):
        errors = [f["error"] for f in (self.payload.get("findings") or {}).values() if f.get("error")]
        errors.extend(issue for t in self.tables for issue in t["issues"])
        return list(dict.fromkeys(errors))

    def _kept_others(self, calcs=None):
        """Earlier calculations on other datasets that are in scope."""
        for facts, _, _ in self.earlier if calcs is None else calcs:
            used = [t for t in self.tables if t["id"] in str(facts["dataset"])]
            if not any(_scope_error(self.goal, t["source"], t["scope"]) for t in used):
                yield facts

    def _others(self, calcs=None):
        lines = []
        for facts in self._kept_others(calcs):
            noun = datasets.NOUNS.get(facts["base"], "rows")
            if facts.get("market") and facts.get("rank_by"):
                line = calculations.rank_summary(facts, tables=self.tables, objective="")
            elif facts.get("join"):
                line = f"I matched {facts['matched']} of {facts['selected']} qualifying {noun} by {facts['on']}."
            else:
                line = calculations.summary(facts, noun)
            if facts.get("reasons"):
                line += " Exceptions: " + "; ".join(f"{n} {r.lower()}" for r, n in facts["reasons"].items()) + "."
            lines.append(f"{facts['base'].replace('-', ' ').capitalize()}: {line}")
        return lines

    def _finish_tracked(self, text, facts):
        results = outcomes.evaluate(self)
        covered = {"records", "preset-records", "sold-properties", *outcomes.MAP_SOURCES}
        extra = self._others([c for c in self.calculations() if c[0]["base"] not in covered])
        answer = outcomes.render(results, [*extra, *outcomes.side_work(self)])
        target = self.handed_to
        if target and not any(i.get("to") == target for i in self.goal["outcomes"]):
            answer += f"\nPassing this to {target.title()}."
        status = outcomes.overall(results)
        still = [f"{r['title']}: {r['status']}" for r in results if r["status"] not in outcomes.SETTLED]
        if str(text).startswith("I stopped because"):
            answer = f"{text}\n{answer}"
        asked = clarification(text, self.goal) if still else ""
        waiting = asked or next((r["evidence"]["awaiting"] for r in results
                                 if r["evidence"].get("awaiting") == "state"), "")
        offer = next((r["evidence"]["offer"] for r in results if r["evidence"].get("offer")), None)
        self.goal.pop("offer", None)
        if self.goal.get("awaiting") == "record":
            del self.goal["awaiting"]
        if offer:
            self.goal.update(awaiting="record", offer=offer)
            status = "blocked"
        elif waiting in ("county", "state", "last_months", "market"):
            if asked and text.strip() not in answer:
                answer += "\n" + text.strip()
            self.goal["awaiting"] = waiting
            status = "blocked"  # answer_input resumes only from here.
        elif not asked and any(r["evidence"].get("awaiting") == "condition" for r in results):
            self.goal["awaiting"] = "condition"
            status = "blocked"
        elif still and not asked and (question := outcomes.question(text)):
            answer += "\n" + question
        self.goal.update(status=status, gaps=still)
        if errors := self.problems():
            self.goal["errors"] = errors[:4]
        facts["outcomes"] = outcomes.proof(results)
        files = [f for r in results for f in r["files"]]
        ok = status == "verified"
        return answer, {"ok": ok, "source": "assignment", "facts": privacy.mask_phones(facts),
                        "error": "" if ok else "Still open: " + "; ".join(still),
                        "origin": origin.stamp(self.payload)}, files

    def held_transfer(self, tool, args):
        """Why a tracked request's work can't go to that teammate yet."""
        if not self.tracked or tool not in ("hand_off", "delegate"):
            return ""
        if self.distrusted:
            return evidence.WITHHELD + "."
        who = str(args.get("teammate") or "").strip().casefold()
        return outcomes.held_transfer(self, who, delegate=tool == "delegate", args=args)

    def bind_transfer(self, job, args):
        """Stamp the outcome and exact result a delegated job was created for."""
        if self.tracked:
            who = str(args.get("teammate") or "").strip().casefold()
            if bound := outcomes.transfer(self, who, delegate=True, args=args)[1]:
                data = job["payload"]
                if "bound" in data:
                    return
                # The receiver gets the validated task. The model's wording only had to agree with it.
                data.update(bound=privacy.mask_phones(bound), text=bound["instruction"],
                            expected=bound["expected"], **origin.carry(self.payload))
                if "inputs" in data:
                    data["inputs"] = {}
                if job.get("task_type") == "skill_job" and isinstance(data.get("args"), dict):
                    data["args"] = outcomes.aimed(bound, data.get("tool"), data["args"])
                if job.get("task_type") == "read_objective":
                    data["objective"] = {**open_goal(bound["instruction"]), "required_data": ["live-read"],
                                         "completion_criteria": bound["expected"]}

    def hand_over(self, target, text, request=""):
        """(answer, evidence, files) for a turn that ends in a handoff. The summary survives the transfer."""
        if not self.tracked:
            return self._withhold() if self.distrusted or self.moved else (text, {}, [])
        if self.distrusted:
            return self._withhold()
        self.handed_to = target
        if bound := outcomes.transfer(self, target, args={"request": request})[1]:
            self.handoff = {"kind": "hand_off", "agent": target, "request": bound["instruction"], "stage": "queued",
                            "bound": privacy.mask_phones(bound)}
        return self.finish("", [])

    def _answer(self, text, files):
        """Use verified numbers for tabular requests. Only the owner can export the requested projection."""
        answer = self._main_answer(text, files)
        if others := self._others():
            answer = "\n".join([answer, *others])
            reasons = [r for facts in self._kept_others() for r in facts.get("reasons", {})]
            if reasons and self.goal.get("status") == "verified":
                self.goal.update(status="partial", gaps=list(dict.fromkeys(reasons)))
        return answer

    def _main_answer(self, text, files):
        calc = self.calculation
        tables = [t for t in self.tables if not t["issues"] and not _scope_error(self.goal, t["source"], t["scope"])]
        base = next((t for t in tables if t["id"] == calc.get("dataset")), None)
        if not base and calc.get("base"):
            members = [t for t in tables if t["source"] == calc["base"]]
            if members:
                base = {"source": calc["base"], "id": calc.get("dataset"), "rows": self.rows,
                        "coverage": {}, "scope": members[0].get("scope") or {}}
        if not calc:
            primary = [t for t in tables if not self.goal.get("base") or t["source"] == self.goal["base"]]
            if len(primary) == 1:
                base = primary[0]
        rows = self.rows if calc else base["rows"] if base else []
        reasons = dict(calc.get("reasons", {}))
        noun = datasets.NOUNS.get(base["source"], "rows") if base else "rows"
        metrics = "; ".join(calculations.metric_text(n, r) for n, r in calc.get("metrics", {}).items())
        if calc.get("market") and calc.get("rank_by"):
            text = calculations.rank_summary(calc, tables=tables, objective=self.goal.get("objective", ""))
        elif calc.get("join"):
            text = f"I matched {calc['matched']} of {calc['selected']} qualifying {noun} by {calc['on']}."
            if metrics:
                text += f" {metrics[0].upper()}{metrics[1:]}."
        elif base and base["source"] == "board" and not calc.get("group_by"):
            count = calc.get("selected", len(rows))
            cards = base["coverage"]["fetched"]
            checked = f"I checked {cards} cards across {base['scope']['phases']} phases of {base['scope']['board']}."
            if calc or self.goal.get("summary_only") or self.goal.get("include_rows"):
                text = f"{checked} I found {count} matching unique properties."
            elif self.goal.get("base") == "board" and f"{cards} cards" not in text:
                # An audit or a judgement of the board keeps what the agent wrote. This is its coverage.
                text = f"{text.rstrip()} {checked}"
            if metrics:
                text += f" {metrics[0].upper()}{metrics[1:]}."
        elif calc:
            text = calculations.summary(calc, noun)
        elif base and (self.goal.get("base") or self.goal.get("include_rows") or self.goal.get("summary_only")):
            text = f"I found {len(rows)} {noun}."
        if (base and base["source"] in datasets.LOCATIONS and not calc.get("group_by")
                and not calc.get("metrics")):
            fields = {"address": "Missing address"}
            if not calc.get("join") and re.search(r"\bzips?\b", self.goal["objective"], re.I):
                fields["zip"] = "Missing ZIP"
            for field, reason in fields.items():
                if missing := sum(not r.get(field) for r in rows):
                    reasons[reason] = missing
                    rows = [r if r.get(field) else {**r, "reason": "; ".join(filter(None, (r.get("reason"), reason)))}
                            for r in rows]
        if reasons:
            text += " Exceptions: " + "; ".join(f"{n} {reason.lower()}" for reason, n in reasons.items()) + "."
        profile = calculations.sold_profile(tables, self.goal.get("objective", ""))
        if profile and profile not in text:
            text = text.rstrip() + " " + profile
        if self.managed:
            self.goal.update(status="partial" if reasons else "verified", gaps=list(reasons))
        if self.private or self.payload.get("internal") or not base or not rows or self.goal.get("summary_only"):
            return text
        if self.goal.get("include_rows") or (
            self.spec.get("include_rows") and re.search(r"\b(?:list|addresses|file|export|csv|rows)\b", self.payload["text"], re.I)
        ):
            if market := calc.get("market"):
                source = "Sold Properties" if "sold-zips" in (calc["base"], calc.get("join")) else "Market Finder"
                rows = [{**r, "source": source, "window": calculations.window(market),
                         "ranked_against": calc.get("ranked_against")} for r in rows]
            files.append(calculations.report(rows, base["source"]))
        return text

    def _keep_partial(self, text) -> bool:
        """Keep a partial answer only when a live read already verified something."""
        if not (text and str(text).strip()) or str(text).startswith("I couldn't verify"):
            return False
        verified = [r.get("facts") for r in self.sources() if r.get("ok")]
        verified.extend(len(t["rows"]) for t in self.tables if t.get("rows") and not t.get("issues"))
        blob = json.dumps(verified, default=str)
        return any(n in blob for n in re.findall(r"\d+", str(text)))

    def finish(self, text, gaps):
        """Return compact proof and, for the owner only, a deterministic full result when requested."""
        if self.distrusted or self.moved:
            return self._withhold()
        reads = self.sources()
        if not self.managed and not reads:
            return text, {}, []
        facts = {"reads": reads, "datasets": [datasets.manifest(t) for t in self.tables]}
        if self.tracked:
            return self._finish_tracked(text, facts)
        if self.private and isinstance(self.payload.get("bound"), dict):
            checked = self._live_checks(str(text or ""))
            if checked.get("withheld"):
                return self._withhold()
            facts.update(**checked, report=str(text or "")[:24000])
        if self.calculation:
            facts["calculation"] = self.calculation
        if self.earlier:
            facts["other_calculations"] = [{k: v for k, v in c.items() if k != "preview_only"}
                                           for c, _, _ in self.earlier]
        files = []
        if gaps:
            errors = self.problems()
            keep = self._keep_partial(text)
            if errors:
                detail = errors[0][:280]
                if "Which board" in detail and "board" in self.goal.get("required_data", []):
                    self.goal["awaiting"] = "board"
                if not detail.startswith("I couldn't verify"):
                    detail = "I couldn't verify the full result. " + detail
                text = text.rstrip() + " " + detail if keep and text.strip() != detail else detail
            elif field := clarification(text, self.goal):
                self.goal["awaiting"] = field
            else:
                items = ", ".join(gaps).replace("analyze_data: ", "").replace(" via read_objective", "")
                detail = "I couldn't verify the full result. Still missing: " + items + "."
                if keep and text.strip() != detail:
                    text = text.rstrip() + " " + detail
                elif str(text).startswith("I stopped because"):
                    text = text + " " + detail
                else:
                    text = detail
            self.goal.update(status="blocked", gaps=gaps, errors=errors[:4])
        else:
            text = self._answer(text, files)
        evidence = {"ok": not gaps, "source": "read objective" if self.private else "assignment",
                    "facts": privacy.mask_phones(facts), "error": text if gaps else ""}
        if self.sealing:
            evidence["origin"] = origin.stamp(self.payload)
        return text, evidence, files


def clarification(text, goal):
    """A short question about a genuinely missing input can pause the investigation."""
    match = re.fullmatch(
        r"(?:which|what|whose|where|how many|can you (?:name|specify|clarify))\b"
        r"[^.!?]{0,150}?\b(board|county|state|phase|address|preset|filter|list|months?|dates?|window|market)\b[^.!?]{0,80}\?",
        text.strip(), re.I,
    )
    if not match:
        return ""
    field = match[1].casefold()
    if field.startswith("month") or field in {"date", "dates", "window"}:
        field = "last_months"
    if field == "county" and goal.get("county") and "state" in text.casefold():
        field = "state"
    return "" if goal.get(field) else field


def answer_input(previous, text):
    """Bind a short answer to the one field we just asked for, never to an approval."""
    field = previous.get("awaiting")
    if not field or previous.get("status") != "blocked" or not previous.get("required_data"):
        return None
    if field == "record":
        items = outcomes.chosen(previous.get("outcomes") or [], previous.get("offer"), text)
        if items is None or held(text):
            return None
        goal = {k: v for k, v in previous.items() if k not in {"awaiting", "offer", "errors", "gaps"}}
        goal.update(outcomes=items, completion_criteria=outcomes.guidance(items), status="open")
        return goal
    if field == "condition":
        items = outcomes.settled(previous.get("outcomes") or [], text)
        if items is None or held(text):
            return None
        goal = {k: v for k, v in previous.items() if k not in {"awaiting", "errors", "gaps", "last_months"}}
        goal.update(outcomes=items, completion_criteria=outcomes.guidance(items), status="open",
                    objective=f"{previous['objective']}\n{field}: {text.strip()}")
        goal.update({k: i[k] for i in items if i["kind"] == "overlap" for k in ("last_months",) if i.get(k)})
        return goal
    answer = re.sub(r"^(?:actually[, ]+|use |the )+", "", text.strip(), flags=re.I).rstrip(".! ")
    answer = re.sub(r" (?:please|instead)$", "", answer, flags=re.I)
    if (not answer or len(answer.split()) > 7 or held(answer)
            or re.search(r"\b(?:yes|no|ok|go ahead|stop|cancel|never mind|later|not|don['’]?t|skip)\b", answer, re.I)):
        return None
    goal = {k: v for k, v in previous.items() if k not in {"awaiting", "errors", "gaps"}}
    if field == "board":
        goal["board"] = re.sub(r" board$", "", answer, flags=re.I).casefold()
    elif field == "last_months":
        value = re.fullmatch(r"(?:last )?(\w+)(?: months?)?", answer.casefold())
        if not value:
            return None
        count = value[1]
        if count in _MONTHS[1:]:
            goal[field] = _MONTHS.index(count)
        elif re.fullmatch(r"[1-9]\d{0,2}", count):
            goal[field] = int(count)
        else:
            return None
    elif field in {"county", "state", "market"}:
        place = _geography(answer)
        if field == "state":
            code = STATE_CODES.get(answer.casefold(), answer.upper())
            if code not in STATE_NAMES:
                return None
            place = {"state": code}
        elif not place.get("county"):
            name, _, state = answer.partition(",")
            if state:
                code = STATE_CODES.get(state.strip().casefold(), state.strip().upper())
                if code not in STATE_NAMES:
                    return None
                place["state"] = code
            place["county"] = name.strip().casefold()
        goal.update(place)
    else:
        return None
    if goal.get("outcomes"):
        goal["outcomes"] = outcomes.answered(goal["outcomes"], field, goal)
        goal["completion_criteria"] = outcomes.guidance(goal["outcomes"])
    goal.update(status="open", objective=f"{previous['objective']}\n{field}: {answer}")
    return goal
