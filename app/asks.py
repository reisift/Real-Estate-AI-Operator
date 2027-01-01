"""What the operator asked for, turned down and limited, from their own words.

The first check, the queued job and the worker all read a request through here, so they can't disagree. A request, its
address and its permissions count only when they're the operator's: not inside a quote or quotation marks (app/quotes.py),
and not in something they said not to do. Limits work the other way and count wherever they are."""
from __future__ import annotations

import re

from clients import address_match

from . import quotes, registry, usage

_CUT = "\n\0\n"
# Has a "no" in it, but isn't one.
_SOFT = re.compile(
    r"\b(?:(?:don't|do not|never) (?:forget|hesitate|fail) to|(?:why don't|can't|couldn't|won't|wouldn't) (?:you|we)|if you don't mind"
    r"|(?:don't|do not) worry(?! about)|not (?:only|a problem)|no (?:problem|worries|rush|hurry)|no later than|keep (?:me|us) posted)\b", re.I)
_NO = re.compile(
    r"\b(?:\w+n't|dont|cant|wont|shouldnt|cannot|not|never|no|nothing|none|neither|nor|without|unless|except|skip|avoid|stop|quit(?![ -]?claim)|cancel"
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
    r"(?:no|nope|nah|not|don't|dont|do not|not (?:yet|now)|no wait|wait|stop|hold (?:on|off|up)|hang on|never ?mind|scratch that"
    r"|(?:cancel|forget|skip) (?:it|that|this|about it))\s*(?=[.!?;,\n\0—–]|$)", re.I)

_ORDER = (r"\b(?:run|rerun|do|redo|pull|get|give|need|want|make|start|build|create|show|send|let me see|finish|check|put together|work up"
          r"|rank|count|overlay|audit|analy[sz]e|kick(?:\s+off)?|launch"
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
_PAID = r"(?:spend\w*|usage|credits?|paid|charg\w*|" + usage.BILLED_US + r")"
_SPEND = (r"(?:spend(?:s|ing)?(?! \$?\d)|usage|credits|paid (?:opens?|pulls?|reads?|data|details?|usage|anything)|"
          + usage.BILLED_US + r")")
_ROOM = r"(?:in|to|on|within) (?:(?:the|this|our|my) )?(?:chat|channel|thread|room|conversation|discord|slack|dms?)"
_HERE = (rf"(?:{_ROOM}|(?:right )?here|between (?:us|you and me)|to (?:ourselves|yourself|us|me)|(?:in )?private|in-?house"
         r"|confidential|internal|secret|quiet)\b")
_IN_CHAT = re.compile(  # Where the answer stays. "Keep me posted in chat" is about them, not the result.
    rf"\b(?:keep|kept|leave|hold) (?:(?!me\b|us\b|you\b|your\b)[\w'-]+ ){{0,5}}?{_HERE}|\bstays? {_HERE}"
    rf"|\b(?:only|just|strictly) (?:(?!you\b)[\w'-]+ ){{0,5}}?(?:{_ROOM}|here)\b|\b(?:chat|here|internal|private)[- ]only\b"
    r"|\b(?:nowhere|anywhere|nobody|no one) else\b"
    r"|(?:n't|\b(?:dont|do not|not|never|cannot|nothing|without))\b[^.!?;,]{0,20}?\b(?:leav(?:e|es|ing)|outside(?: of)?|out of|beyond) (?:discord|slack|(?:the|this|our|my) (?:chat|channel|thread|room|conversation|discord|slack))\b")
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
# It has to be free, or can't cost them anything. Not "free and clear", "free of liens" or "the seller should be free Friday".
_MUST_BE_FREE = re.compile(
    r"(?:(?<!\bi )(?<!\bwe )(?<!\byou )(?<!\bhe )(?<!\bshe )(?<!\bthey )(?<!seller )(?<!owner )(?<!buyer )\b(?:must|should|(?:has|have|needs?|got|ought) to|gotta)\b"
    r"|\b(?:want|need|make sure|ensure|keep|leave)\b)[^.!?;,]{0,30}?\bfree\b"
    r"(?! and clear| of (?!charge|cost)| (?:to|on|at|by|this|next|after|before|until|up|in|today|tonight|tomorrow|(?:mon|tues|wednes|thurs|fri|satur|sun)day)\b)"
    r"|\b(?:can't|cannot|can not|mustn't|must not|shouldn't|should not|may not|won't|will not|doesn't|does not|not) (?:\w+ )?cost (?:me |us )?"
    r"(?:anything|money|extra|a (?:dime|cent|penny|thing)|(?=[.!?;,]|$))|\bcosts? (?:me |us )?(?:nothing|zero)\b"
    r"|\b(?:no|zero) (?:costs?|charges?)\b(?! (?:to|for) (?:the |my )?(?:seller|buyer|owner))"
    r"|\b(?:don't|do not|won't|can't|cannot|not|never|without) (?:\w+ ){0,2}?pay(?:ing)? (?:for (?:it|this|that|anything|data)|anything|a (?:dime|cent|penny))\b"
    r"|\b(?:i|we) (?:don't|do not|can't|cannot) (?:\w+ ){0,3}?(?:budget|money|credits|funds)\b|(?:^|[,.;:] ?|\b(?:with|on|but|there's|i have|we have|i've got|we've got) )(?:no|zero) (?:budget|money)\b")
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
    r"|\b(?:don't|dont|do not|never|not|without) (?:\w+ )?(?:touch|chang|modif|updat|alter|edit|add|log|put|putt)(?:e|y|ing|ying)?\b[^.!?;,]{0,25}"
    r"\b(?:anything|datasift|sift|crm|account|cards?|file)\b"
    r"|(?:n't|\b(?:dont|do not|never|not|without)) (?:\w+ )?(?:log|fil|attach|enter|record|add|sav|put)(?:e|ing|ting)? (?:it|this|that|them|anything)(?= (?:anywhere|yet|for now)\b|\s*(?:[.!?;,]|$))"
    r"|\bnothing (?:\w+ ){0,3}(?:changed|saved|written|added|updated|touched)\b|\bkeep (?:the |my |our )?(?:datasift|crm|account) (?:as is|the same|unchanged)\b")
_USE_WORD = re.compile(r"\b(?:usage|credits)\b")
_USE_OK = re.compile(r"\b(?:approve|approved|authorize|authorized|use|spend|ok|okay|fine|go ahead|yes)\b")

# What's still waiting on their go-ahead. Three things say so: who decides (them), a word that puts that first
# ("before", "until", "first"), and what it holds back.
_OK = (r"(?:\w+ )?(?:ok|okay|approval|permission|go-?ahead|sign-?off|say-?so|confirmation|consent|blessing|authorization"
       r"|green light|thumbs up|yes)\b")
_DECIDE = (r"(?:approv\w*|confirm\w*|ok(?:ay)?(?:ed|'d)?|authoriz\w*|sign(?:ed)? off|agree\w*|green-?light\w*"
           r"|(?:say|said) (?:so|yes|go|ok|okay|when|it's)|clear(?:ed)? (?:it|this|that)|(?:give|gave|given|tell|told|let) you)\b")
_US = r"(?:me|us|(?:my|our) [\w-]+)\b"  # "Check with my partner first" waits the same way.
_START_OF = r"(?:^|[,;:]\s*|\b(?:and|but|please|just|then|also|always|should|must|you|(?:you|need) to) )"
# A person by name: "run it by Dana first". Not a time, a place, a thing or a teammate, who can just be asked.
_NOT_A_PERSON = (r"me|us|my|our|the|a|an|it|this|that|these|those|then|now|noon|eod|end|close|next|today|tonight|tomorrow|"
                 r"(?:mon|tues|wednes|thurs|fri|satur|sun)day|morning|lunch|zip|county|city|address|hand|name|size|free|"
                 r"comps?|numbers|credits|usage|datasift|crm")
_NAME = rf"(?!(?:{_NOT_A_PERSON})\b)[a-z][\w'-]*"
_RUN_BY = rf"(?:run (?:it|this|that) (?:by|past)|clear (?:it|this|that) with) {_NAME}"
_CHECK = rf"(?:check(?: in| back)?|confirm|clear (?:it|this|that)|run (?:it|this|that)|verify|talk) (?:with|by|past|to) {_US}"
_GATE = re.compile(
    rf"\b(?:ask|tell|show|send|give|warn|alert|notify|ping|text|message|consult) (?:me|us)\b|\b(?:ask|consult|hear from) {_US}|\blet (?:me|us)\b|\b{_CHECK}"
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
    rf"(?:\b(?:ask (?:{_US}|{_NAME})|{_CHECK}|{_RUN_BY}|check(?: in)? with {_NAME})|{_START_OF}(?:ask|check|confirm)|\blet (?:me|us) know)(?P<held>(?: (?:about|if|whether|for|on|to)\b[^,;]{{0,50}})?) first\b(?P<more>(?: (?:about|if|whether|for|on)\b[^,;]*)?)"
    rf"|(?:^|[,;:]\s*|\b(?:and|but|please) )first,? (?:please )?(?:ask {_US}|{_CHECK}|get (?:my|our) {_OK})")
_LOOK = re.compile(  # Seeing it first holds the post. They can't see it until it's done.
    r"\b(?:let (?:me|us|(?:my|our) [\w-]+)|(?:i|we)(?:'d| would)? (?:want|need|have|like) to) (?:\w+ )?(?:see|review|look|read|check)\b(?P<held>[^,;]*) first\b")
_APPROVE = re.compile(
    r"\b(?:let (?:me|us|(?:my|our) [\w-]+)|(?:i|we)(?:'ll| will| must|(?:'d| would)? (?:want|need|have|like) to)) (?:\w+ )?(?:approve|authorize|sign off|ok|okay|green-?light)\b(?P<held>[^,;]*)")
_WHEN = re.compile(
    rf"\b(?:after|once|when|whenever|if|as soon as|until|till|til|unless) (?:i|we)(?:'(?:ve|ll|d|m))?(?: (?:have|had|can|could|will|get to|do|first|\w+ly))* {_DECIDE}"
    r"|\b(?:until|till|til) (?:i|we)\b|\bunless (?:i|we)(?:'ve)? (?:\w+ )?(?:ask|check|review|see|look|hear|reply|answer|verify|tell|told|want|request)\w*"
    r"|\b(?:until|unless|after|once) you(?:'ve)? (?:\w+ )?(?:ask|check|hear|talk|clear|confirm|run|get|got)\w*\b[^,;]*\b(?:me|us|my|our)\b"
    r"|\b(?:until|till|unless|once|after|when|if|upon|pending) (?:it's |it is |that's |this is |my |our )?(?:approv(?:ed|al)|confirmed|confirmation|authorized|authorization|told|further notice)\b")
_NEEDS_OK = re.compile(
    rf"\b(?:until|unless|after|once|upon|on|pending|only with|subject to|needs?|requires?|get|gets|want|for|contingent on|depend\w* on) (?:you (?:have|get|got) )?(?:my|our) {_OK}"
    rf"|\b(?:my|our) {_OK} (?:is |comes? |goes )?(?:required|needed|first)\b|\b(?:wait|hold|ask|stop)(?: (?:me|off|on))? for (?:me|us|an? |the )?\s?{_OK}")
# Somebody else's go-ahead counts the same as theirs: "only if my manager approves", "once Dana signs off".
_WHO = r"(?:(?!i\b|we\b|you\b|and\b|or\b|but\b)[\w'-]+ ){1,4}?"
_AN_OK = r"(?:approval|permission|go-?ahead|sign-?off|say-?so|consent|blessing|authorization|green light|thumbs up)\b"
_THEIR_OK = rf"(?:(?:my|our|his|her|their|the|an?|any) (?:[\w'-]+ ){{0,2}}?|[\w-]+'s? |[\w-]+ )?{_AN_OK}|(?:(?:his|her|their)|(?:my |our |the )?[\w-]+'s) (?:ok|okay)\b"
_SOMEONE_DECIDES = re.compile(
    rf"\b(?:after|once|when|whenever|if|as soon as|as long as|provided|assuming|until|till|til|unless) (?:that )?{_WHO}(?:(?:has|have|had|can|could|will|gets? to|does|first|also|\w+ly) )*"
    r"(?:approv\w*|authoriz\w*|ok(?:ay)?(?:s|ed|'s|'d)?|signs? off|signed off|agrees?|agreed|green-?light\w*|confirms?|confirmed"
    r"|(?:say|says|said) (?:so|yes|go|ok|okay|it's)|clear(?:s|ed)? (?:it|this|that)|(?:is|are) (?:ok|okay|fine|good|on board) with (?:it|this|that)"
    rf"|(?:give|gives|gave|given)(?: (?:me|us|you|it))? (?:(?:the|his|her|their|an?) )?(?:{_AN_OK}|ok\b|okay\b|nod\b))(?![\w'])"
    rf"|\b(?:until|till|unless|after|once|upon|pending|awaiting|only with|needs?|requires?|subject to|contingent on|depend\w* on|wait(?:ing)? (?:on|for)|get|want) (?:you (?:have|get|got) )?(?:{_THEIR_OK})"
    rf"|\b(?:{_THEIR_OK}) (?:is |comes? |goes )?(?:still )?(?:required|needed|pending|first)\b"
    rf"|(?:^|\b){_WHO}(?:still )?(?:needs? to|has to|have to|wants? to|must|should|gets? to|will have to) (?:\w+ )?(?:approve|authorize|sign off|okay|ok|agree|green-?light|decide|clear (?:it|this|that))\b")
# They say nobody has approved it yet, or they haven't made up their mind.
_UNAPPROVED = re.compile(
    r"(?:n't|\b(?:havent|hasnt|isnt|not|never|nobody|no one|yet to))(?: (?:has|have|been|yet|actually|even|really|fully|formally|officially|it|this|that))* "
    r"(?:approv(?:e|ed|ing)|authoriz(?:e|ed)|signed off(?: on)?|okayed|ok'd|green-?lit|agreed(?: to)?|said yes(?: to)?|(?:given|gave) (?:you )?(?:(?:my|our|the|an?|any) )?(?:approval|permission|go-?ahead|okay|ok))\b(?P<about>[^,;]*)"
    r"|\bunapproved\b(?P<rest>[^,;]*)|\b(?:no|without) approval yet\b")
_UNDECIDED = re.compile(
    r"\bstill (?:deciding|thinking (?:about|on|over|it)|undecided)\b"
    r"|(?:\blet (?:me|us)|\b(?:i|we)(?:'ll| will|'d like to|'ve got to| gotta| should|(?: \w+)? (?:need|have|want) to))(?: \w+)? (?:(?:think|sleep|pray|mull)"
    r"(?: (?:about|on|over)(?: (?:it|this|that))?| (?:it|this|that) (?:over|through))?|decide)(?= (?:first|overnight|some more|a bit)\b|\s*(?:[,;]|$))"
    r"|(?:n't|\bnot)(?: yet)? (?:decided|made up (?:my|our) minds?)(?= (?:yet|if|whether|on (?:it|this|that))\b|\s*(?:[,;]|$))"
    r"|\b(?:i'm|i am|we're|we are) not (?:sure|ready)(?: (?:yet|about (?:it|this|that)|for (?:it|this|that)|to (?:run|start|spend|post|proceed|commit)|(?:if )?(?:i|we) (?:want|should)))[^,;]*")
_ABOUT_OURS = re.compile(r"\b(?:it|this|that|these|those|any|anything|work|job|request|run|budget|costs?|charges?)\b")
# The seller, the bank or the court deciding is about the deal, not about whether we may start.
_DEAL_SIDE = re.compile(
    r"\b(?:sellers?|buyers?|(?:home)?owners?|banks?|lenders?|courts?|judge|city|county|hoa|tenants?|heirs?|executor|attorneys?|realtors?|title|insur\w+|permits?"
    r"|short sale|sale|loans?|mortgage|offers?|contracts?|zoning|appraisers?|inspectors?|estate|probate|closing|financing)\b")
_FINDING_OUT = re.compile(r"\b(?:let (?:me|us) know|tell (?:me|us)|flag|find out|see|verify)\b[^,;]*$")  # "Let me know if they agree"
_WAIT = re.compile(
    rf"{_START_OF}(?:(?:wait|hold(?: off| on| up)?|pause|stand by|sit tight|stop)(?: (?:it|that|this|there|here))? "
    r"(?=(?:until|till|til|before|for (?:me|us|now|my|our)|on (?:me|my|our|that|this|it|post\w*|spend\w*|start\w*|running|the)|to (?:run|start|post|spend|proceed))\b)|hold off\s*(?=[,;]|$))(?P<held>[^,;]*)")
_NOT_YET = re.compile(
    r"(?:n't|\b(?:dont|do not|never|not))(?: (?:to|you|want|actually|please|even|ever|just))* "
    r"(?:start|proceed|begin|go ahead|move forward|launch|kick (?:it|this) off|(?:run|do|underwrite) (?:it|this|that|anything|any of (?:it|this)))"
    r"(?: (?:it|this|that|with (?:it|this|that)|on (?:it|this|that)))?(?= (?:just )?(?:yet|now|until|till|unless|without|before|right now|for now)\b|\s*(?:[,;]|$))")
_NOT_WITHOUT = re.compile(
    r"(?:n't|\b(?:dont|do not|never|no|nothing|not|cannot|nobody))\b(?P<held>[^;]*?)\b(?:(?:without|before)(?: first)? (?:asking|checking|telling|confirming|clearing|running (?:it|this|that) by|consulting|talking|letting me)"
    rf"|without (?:(?:my|our|an?|any|the) )?{_OK}|without me\b|before (?:i|we)\b|before you(?:'ve)? (?:ask|check|clear|confirm|hear|talk))")
_FOLLOW_UP = re.compile(  # "Check with me", unless that's for afterwards.
    rf"\b(?:{_CHECK}|{_RUN_BY}|ask (?:me|us)(?= (?:about|on|if|whether|for|to)\b))(?P<held>[^,;]*)")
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
_GO_WORDS = (r"and|with|to|on|please|now|just|the|that|this|a|an|me|run|rerun|do|start|find|pull|get|put|together|"
             r"have|ask|tell|let|full|complete|whole|quick|new|fresh")
# A yes that names the work: "go ahead and underwrite ...", "approved, run the comps ...".
_GO_TO_IT = re.compile(
    r"\b(?:go ahead|go for it|approved|(?:i|we) (?:approve|authorize)|you have my \w+|(?:ok|okay|fine|good) to)\W+"
    rf"(?:(?:{_GO_WORDS})\W+)*$")
# For good, not just this time.
_ONWARD = re.compile(
    r"\b(?:from (?:now|here|this point) on(?:wards?)?(?: out)?|(?:going|moving) forward|always|(?:every|each|any) ?time|whenever|in (?:the )?future"
    r"|any ?more|no longer|permanently|for good|as a rule|by default|ever again|again)\b")
_EVERYTHING = re.compile(r"\b(?:anything|everything|any|all|every|each|ever|never|nothing|no spending|no posting)\b")
_THIS_ONE = re.compile(r"\b(?:it|this|that|these|those|here)\b|\b(?:on|for|at) \d")
_FOR_NOW = re.compile(r"\b(?:yet|for now|right now|today|tonight|tomorrow|this (?:time|one|week))\b")
_FORBIDS = re.compile(  # Telling us not to, rather than telling us about it.
    r"(?:\W|\b(?:hey|and|so|also|please|ok|okay|just|always|from now on|going forward)\b)*"
    r"(?:don't|dont|do not|no|only|keep|leave|stick|stop|quit|avoid|let's not|we (?:shouldn't|should not)|use only|(?:i|we) (?:don't|do not|never) want|nothing (?:gets|goes|should|is)"
    r"|you (?:can't|cannot|may not|must not|mustn't|shouldn't|should not)|never (?:spend|post|publish|upload|share|tag|save|write|charge|pay|open|use|touch|change)"
    r"|everything (?:stays|should|must|has))\b")
_ROSTER = {"key": None}
_NO_ASKING = re.compile(
    r"(?:\b(?:dont|do not|not|no|never|stop|quit|without|needn't|no more|no longer)|(?:\b(?:do|does|need))?n't)(?: (?:have|has|need|needing|bother|to|keep|you|any|more|always|the|ever|even))*"
    r" (?:ask(?:ing)?|check(?:ing)?(?: in)?(?: with)?|confirm(?:ing)?(?: with)?|wait(?:ing)?(?: (?:for|on))?|run(?:ning)? (?:it|this|that|things|everything) (?:by|past))\b"
    r"(?: (?:me|us)\b)?(?: for\b)?(?:(?: (?:my|our|an?|any))? (?:ok|okay|approval|permission|go-?ahead|sign-?off)\b)?")
_DROP_RULE = re.compile(
    r"\b(?:forget|ignore|drop|cancel|scrap|lift|remove|clear|end|undo) (?:what i said about |about )?(?:(?:the|that|my|our|those|all) )*(?:old |earlier |spending |posting |asking )*"
    r"(?:rules?|limits?|restrictions?|conditions?|asking(?: me)?(?: first)?)\b")
_MAY = re.compile(
    r"\b(?:go ahead|go for it|approved|you have my (?:ok|okay|approval|permission|go-?ahead|blessing)|(?:i|we) (?:approve|authorize)(?: (?:it|this|that))?"
    r"|(?:you (?:can|may|could)|(?:you're|you are) (?:free|allowed|welcome|clear|good|ok|okay|fine)|(?:it's|it is|that's) (?:ok|okay|fine|good)|feel free|(?:ok|okay|fine|good))(?: to)?(?: just)?)\b")
_GO_AHEAD = re.compile(r"\b(?:go ahead|go for it|approved|you have my (?:ok|okay|approval|permission|go-?ahead|blessing)|(?:i|we) (?:approve|authorize)(?: (?:it|this|that))?)\b")
_ASK_WORDS = (r"and|or|both|with|on|for|to|the|a|my|our|me|us|i|we|you|your|it|this|that|do|does|will|be|is|as|please|yes|yeah|yep|sure|ok|okay|so|now|just|then|also|actually|"
              r"first|before|start|starting|run|running|proceed|spend|spending|post|posting|publish|publishing|use|using|property|usage|credits?|money|anything|everything|things|all|any|each|go|want|"
              r"thanks|thank|hey|hi|team|everyone")
_ONLY_ASKING = re.compile(  # What's left when a sentence is about nothing but the asking.
    rf"(?:\W|\b(?:{_ASK_WORDS})\b)*")
_GO_SPEND = re.compile(r"\b(?:use|spend|approve|authorize|approved)\b[^.!?;]{0,25}\b(?:usage|credits)\b|\b(?:ok|okay|fine|good|free|approved|allowed|ahead and) (?:to )?spend\b|\bwith credits\b")

# What a yes can be said about without naming the work: the job itself, its result, or nothing at all.
_IT = r"(?:it|this|that|them|these|those)(?: (?:one|job|request|run|property))?|(?:the|my|your|this|that) (?:job|request|work|run|property|record|whole thing)"
_ENDS = r"\W*(?:please|thanks|too|now|also|here|there|first|when|once|today)?\W*$"
_SPENT_ON = re.compile(rf"(?:{_ENDS}|\W*(?:for|on|to do|to run)\W+(?:{_IT})\b|\W*(?:to|if) (?:start|run|proceed|you need|needed)\b)")
_POSTED = re.compile(
    rf"(?:{_ENDS}|\W*(?:{_IT})\b|\W*(?:to|on|in|when|once)\b|\W*(?:(?:the|your|its|all|any) )*(?:results?|reports?|numbers|findings|notes?|tags|pdf|package|summary)\b)")
_ASKED_FIRST = re.compile(
    rf"(?:{_ENDS}|\W*(?:about |for |on )?(?:{_IT})\b|\W*(?:first|again|before|to|for (?:my|our|an?|approval|permission|credits|usage)|about (?:credits|usage|spending|posting|the (?:spend|post|credits|usage|cost)))\b)")
_AND_ALSO = re.compile(r"(?!.*(?:[,;:]|\b(?:then|but)\b)).*\b(?:and|plus)\b.*|.*&.*")
_TOGETHER = re.compile(r"\W*(?:(?:and|plus|the|a|an|run|do|also)\W+)*")
_PART_OF_IT = re.compile(r"\b(?:with|including|includes?|using|my|our|light|heavy|medium|full)(?: (?!and\b)[\w$-]+){0,2} $")
_A_NUMBER = re.compile(r" (?:budget|number|cost|costs|figure|total|allowance)\b")
# Ends an address someone says in a sentence.
_PLACE_ENDS = re.compile(
    r"(?:and|or|but|with|without|for|from|in|on|at|to|by|of|is|are|was|has|needs?|please|pls|then|first|next|now|today|tonight|tomorrow|using|use|too|also|asap|thanks?|no|not|don|if|when|before|after|while|the|a|my|it|i|you|we|go|run|post|keep|just|only|ok|okay)")
_NOT_A_STREET = re.compile(  # "6 months", "3 comps", "150 k"
    r"(?:miles?|mi|months?|mos?|days?|weeks?|years?|yrs?|hours?|hrs?|min(?:ute)?s?|am|pm|k|m|mm|thousand|million|percent|pct|dollars?|bucks|credits?|units?|beds?|bedrooms?|br|baths?|bathrooms?|ba"
    r"|sq|sqft|feet|ft|acres?|comps?|sales|sold|buyers?|investors?|homes?|houses?|properties|records?|leads?|deals?|zips?|or|to|x|of|more|less|times?|opens?|details?|st|nd|rd|th)")
# A budget of nothing for our work. "My rehab budget is zero" is about the house.
_ZERO = (r"(?:zero|nothing|none|nil|\$ ?0(?:\.0+)?|0(?:\.0+)?|gone|used up|spent|exhausted|maxed out|empty)(?: (?:dollars|bucks|credits|usd|left))*"
         r"(?=\s*(?:[,;:!?)\n]|\.(?!\d)|$|(?:for|on|right|now|today|this|at|so|and|but|until|here|please|as|because|since)\b))")
_ZERO_BUDGET = re.compile(
    rf"\bbudget\b[^.!?;,\n]{{0,40}}?(?:\b(?:is|was|of|at|has|equals|remains|stays)\b|'s\b|[=:-])\s*(?:(?:now|still|currently|basically|exactly|about|set|at|to|down|all|completely)\s+)*{_ZERO}"
    r"|(?<![\d.,])(?:\bzero|\$ ?0|\b0|\bno)[- ](?:(?!rehab|repair)[\w-]+ ){0,2}budget\b(?! (?:limit|cap|concern|issue|problem|constraint)s?\b)"
    r"|(?<![\d.,])(?:\bzero|\$ ?0|\bnothing|\b0)(?: (?:dollars|bucks|credits|money))?(?: left)? to spend\b")
_HOUSE_MONEY = re.compile(
    r"\b(?:rehab\w*|repairs?|renovat\w*|remodel\w*|construction|contractors?|roof\w*|kitchen|bath\w*|hvac|landscap\w*|staging|holding|carrying|closing|purchase|acquisition"
    r"|down ?payment|marketing|advertising|ads?|earnest|sellers?|buyers?|owners?|tenants?|flip|materials?|labor|paint\w*|floor\w*|plumb\w*|electrical|cosmetic\w*|upgrades?|improvements?|fix\w*|reno)\b")
# A limit said in words that can only be about spending or posting, so it needs no "any" or "from now on".
_LIMITS_SPEND = re.compile(
    r"\b(?:spend(?:ing)?|us(?:e|ing)|burn(?:ing)?|touch(?:ing)?|charg(?:e|ing)|pay(?:ing)?|buy(?:ing)?)\b[^.!?;,]{0,20}\b(?:credits?|usage|money|paid)\b"
    r"|\bspend(?:ing)?\b(?!(?: \w+){0,4} (?:time|long|hours?|days?|minutes?|energy)\b)|\bno (?:more |paid |property )*(?:credits?|usage|charges?|opens|pulls|data)\b"
    r"|\b" + usage.BILLED_US + r"\b")
_LIMITS_POST = re.compile(r"\b(?:post|publish|upload|writ|sav|send|add|log)\w*(?: (?:anything|things|stuff|notes?|tags?|files?|results|reports))? (?:to|in|into|on) (?:the |my |our )?(?:datasift|sift|crm|records?|boards?|message boards?)\b")
_ONE_THING = re.compile(  # "on the buyer search", "to find buyers", "the PDF": about one piece of work, not a rule.
    r"\b(?:for|on|to|with|about|at|from) (?!(?:be|get)\b|(?:(?:the|my|our|any) )?(?:datasift|sift|crm|siftmap|account|boards?|records?|property (?:usage|details?)|usage|credits?|data|properties|message boards?|spend|post|use|me|us|now)\b)\w"
    r"|\b(?:the|that|his|her|their) (?!(?:datasift|sift|crm|siftmap|account|boards?|records?|message|credits?|usage|sellers?|buyers?|(?:home)?owners?|tenants?|heirs?|executors?)\b)\w")


def _use_roster() -> None:
    """Match whoever is on this team now: ids, display names, multi-word names and aliases."""
    key = tuple(registry.names())
    if _ROSTER.get("key") == key:
        return
    names = registry.pattern()
    teammate = rf"(?<![\w-]){names}(?![\w-])"
    global _NAME, _RUN_BY, _FIRST, _FOLLOW_UP, _GO_TO_IT, _FORBIDS, _ONLY_ASKING
    # A teammate can just be asked. An outside person named here still waits.
    _NAME = rf"(?!(?:{_NOT_A_PERSON})\b)(?!{teammate})[a-z][\w'-]*"
    _RUN_BY = rf"(?:run (?:it|this|that) (?:by|past)|clear (?:it|this|that) with) {_NAME}"
    _FIRST = re.compile(
        rf"(?:\b(?:ask (?:{_US}|{_NAME})|{_CHECK}|{_RUN_BY}|check(?: in)? with {_NAME})|{_START_OF}(?:ask|check|confirm)|\blet (?:me|us) know)(?P<held>(?: (?:about|if|whether|for|on|to)\b[^,;]{{0,50}})?) first\b(?P<more>(?: (?:about|if|whether|for|on)\b[^,;]*)?)"
        rf"|(?:^|[,;:]\s*|\b(?:and|but|please) )first,? (?:please )?(?:ask {_US}|{_CHECK}|get (?:my|our) {_OK})")
    _FOLLOW_UP = re.compile(
        rf"\b(?:{_CHECK}|{_RUN_BY}|ask (?:me|us)(?= (?:about|on|if|whether|for|to)\b))(?P<held>[^,;]*)")
    _GO_TO_IT = re.compile(
        r"\b(?:go ahead|go for it|approved|(?:i|we) (?:approve|authorize)|you have my \w+|(?:ok|okay|fine|good) to)\W+"
        rf"(?:(?:{_GO_WORDS})\W+|{teammate}\W+)*$")
    _FORBIDS = re.compile(
        rf"(?:\W|\b(?:hey|and|so|also|please|ok|okay|just|always|from now on|going forward)\b|{teammate})*"
        r"(?:don't|dont|do not|no|only|keep|leave|stick|stop|quit|avoid|let's not|we (?:shouldn't|should not)|use only|(?:i|we) (?:don't|do not|never) want|nothing (?:gets|goes|should|is)"
        r"|you (?:can't|cannot|may not|must not|mustn't|shouldn't|should not)|never (?:spend|post|publish|upload|share|tag|save|write|charge|pay|open|use|touch|change)"
        r"|everything (?:stays|should|must|has))\b")
    _ONLY_ASKING = re.compile(rf"(?:\W|\b(?:{_ASK_WORDS})\b|{teammate})*")
    _ROSTER["key"] = key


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
    _use_roster()
    out: set[str] = set()

    def ours(found: re.Match) -> bool:
        lead = re.match(r"\s*(?:(?:you|need|have) )*(?:to )?", found[0])[0]  # "No need to ask first" starts at "need to".
        return _NOT_NEEDED.search(line[:found.start()] + lead) is None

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
    for found in (*_SOMEONE_DECIDES.finditer(line), *_UNAPPROVED.finditer(line), *_UNDECIDED.finditer(line)):
        ahead, about = line[:found.start()], found.groupdict().get("about") or ""
        clause = max((cut.end() for cut in re.finditer(r"[,;]|\b(?:but|and|then)\b", ahead)), default=0)
        after = re.split(r"[;]" if not ahead.strip() else r"[,;]|\b(?:but|and|then)\b", line[found.end():])[0]
        whole = ahead[clause:] + found[0] + after
        if _DEAL_SIDE.search(whole) and not (_HOLDS_START.search(whole) or re.search(r"\bonly\b", whole)):
            continue
        if found.re is not _UNDECIDED and _THEIR_OWN.search(ahead[clause:]) or _FINDING_OUT.search(ahead[clause:]) or not ours(found):
            continue
        if re.sub(r"\byet\b", "", about).strip() and not any(ours_too.search(about) for ours_too in (_ABOUT_OURS, _HOLDS_START, _HOLDS_SPEND, _HOLDS_POST)):
            continue  # "I haven't approved the contractor yet"
        out |= _holds(" ".join([ahead[clause:], found[0] if found.re is _UNDECIDED else about, after]))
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


NAMES = ("start", "spend", "post")


def _sentences(text: str | None) -> list[str]:
    """Their own sentences, one by one. A question isn't an instruction, unless it asks us to ("Can you check with me
    first?")."""
    own = "\n".join(quotes.without_examples(_straight(piece)) for piece in quotes.pieces(text))
    own, out, at = _ON_POST_RD.sub(r"\1", _soften(own)), [], 0
    for stop in _STOP.finditer(own + "\n"):
        line = _fold(own[at:stop.start()]).strip(" .,-–—")
        if line and (stop[0] != "?" or re.match(r"(?:\W|\b(?:hey|and|so|please)\b)*(?:can|could|will|would) you\b", line)):
            out.append(line)
        at = stop.end()
    return out


def _asked_for(text: str | None, requests) -> bool:
    return any(wants(text, pattern) for pattern in requests)


def _limits(text: str | None, requests) -> tuple[set[str], set[str]]:
    """What this message leaves for them to decide from here on: (a rule for everything after it, just what's in hand).
    One that came with a request belongs to that request, unless they say it's for later ones too."""
    _use_roster()
    rules, once, with_request = set(), set(), _asked_for(text, requests)
    for line in _sentences(text):
        onward, names = _ONWARD.search(line) is not None, _waiting(line)
        # Keep a zero directive through the same lifecycle as "don't spend".
        # A historical count ("we used 0 credits") is not a standing instruction.
        zero_rule = usage.zero_spend(line) and (onward or re.search(r"\b(?:use|spend|open)\b", line))
        broke = _zero_budget(line) or zero_rule
        held = spending(line) == "no" or posting(line) == "no"
        said_no = _FORBIDS.match(line) or any(_FORBIDS.match(part.strip()) for part in re.split(r"[,;]", line)[1:])
        if (said_no or broke) and (onward or _EVERYTHING.search(line) or _whole_limit(line)) and (held or not _DEAL_SIDE.search(line)):
            names |= ({"spend"} if spending(line) == "no" else set()) | ({"post"} if posting(line) == "no" else set())
        if with_request and not onward:
            continue
        passing = not onward and (_FOR_NOW.search(line) or _UNAPPROVED.search(line) or _UNDECIDED.search(line))
        for name in names:
            lasting = onward or _EVERYTHING.search(line) or name != "start" and not _THIS_ONE.search(line)
            (rules if lasting and not passing else once).add(name)
    return rules, once


def _whole_limit(line: str) -> bool:
    """"Don't spend credits." is about all of it. "Don't post it" and "no credits on the buyer search" are about one job."""
    billed = usage.our_billing(line) and usage.refuses(line)
    if _THIS_ONE.search(line) or (_ONE_THING.search(line) and not billed):
        return False
    return (any(words.search(line) for words in (_LIMITS_SPEND, _LIMITS_POST, _POST_WORD, _IN_CHAT, _NO_CHANGES))
            or _free_only(line) or billed)


def _lifts(text: str | None, requests) -> set[str]:
    """What they no longer want to be asked about. The sentence has to be about the asking and nothing else: "Go ahead
    from now on", "You don't have to ask me before you post anymore". A yes to anything else lifts nothing."""
    _use_roster()
    out, with_request = set(), _asked_for(text, requests)
    for line in _sentences(text):
        if re.search(r"\b(?:if|unless|until|till|when|once|after|except)\b", line):
            continue
        for part in (line, *re.split(r"[,;]|\bbut\b", line)):
            left, dropped = _DROP_RULE.subn(" ", part)
            left, no_asking = _NO_ASKING.subn(" ", left)
            left, go = _MAY.subn(" ", left)
            onward = _ONWARD.search(part) is not None
            names = {name for name, words in (("spend", _HOLDS_SPEND), ("post", _POST_WORD)) if words.search(part)}
            about_asking = no_asking and (onward or names or re.search(r"\b(?:first|before|stop|quit|no more)\b", part))
            if not (dropped or about_asking or (go or names) and (onward or no_asking)) or with_request and not onward:
                continue
            if _ONWARD.sub(" ", left).split() and not _ONLY_ASKING.fullmatch(_ONWARD.sub(" ", left)):
                continue
            out |= names or set(NAMES)
            break
    return out - awaiting(text)


def _places(text: str) -> tuple[list[tuple[str, list[str]]], set[str], set[str]]:
    """(street addresses, ZIPs, counties) these words name."""
    line = address_match.canonical(text)
    streets = []
    for found in re.finditer(r"\b(\d+[a-z]?) (?=((?:[a-z0-9]+ ?){1,8}))", line):
        tail = found[2].split()
        if not (_NOT_A_STREET.fullmatch(tail[0]) or _PLACE_ENDS.fullmatch(tail[0]) or len(found[1]) == 5 and len(tail) == 1):
            streets.append((found[1], tail))
    return streets, set(re.findall(r"\b\d{5}\b", line)), set(re.findall(r"\b([a-z]+) county\b", line))


def _same_street(number: str, tail: list[str], address: str, *, strict: bool) -> bool:
    """The address they said is this one. A shorter form counts ("12 Oak"), a different street, unit or city doesn't."""
    ours = address_match.parse(address)
    name = ours["street"].split()
    if not name or name[0] != number:
        return False
    for at, word in enumerate(name[1:]):
        if at and (at >= len(tail) or _PLACE_ENDS.fullmatch(tail[at])):
            return True
        if at >= len(tail) or tail[at] != word:
            return False
    rest = tail[len(name) - 1:]
    unit = rest[1] if len(rest) > 1 and rest[0] == "unit" else ""
    if unit and ours["unit"] and unit != ours["unit"]:
        return False
    more = [word for word in rest if not _PLACE_ENDS.fullmatch(word)][:1]
    return not (strict and more and ours["words"] and rest[0] == more[0] and not unit and more[0] not in ours["words"])


def _about(text: str, place: dict, *, strict: bool = False) -> bool | None:
    """These words name this job's place, only another one, or none we can compare."""
    streets, zips, counties = _places(text)
    line, address = f" {address_match.canonical(text)} ", str(place.get("address") or "")
    zip_code = str(place.get("zip") or "") or address_match.parse(address)["zip"]
    county = re.sub(r"\bcounty\b", "", address_match.canonical(place.get("county") or "")).strip()
    if address and streets:
        return any(_same_street(*street, address, strict=strict) for street in streets)
    if any(value and f" {value} " in line for value in (
            zip_code, county, *(address_match.canonical(place.get(k) or "") for k in ("city", "neighborhood")))):
        return True
    return False if zips and zip_code or counties and county else None


def _named_work(line: str, works: dict) -> list[tuple[int, int, set[str]]]:
    """Each piece of work a sentence names, in order: (start, end, what it could be)."""
    _use_roster()
    out: list[tuple[int, int, set[str]]] = []
    for start, end, name in sorted((m.start(), m.end(), name) for name, pattern in works.items() for m in pattern.finditer(line)):
        if (_PART_OF_IT.search(line[:start]) and not _GO_TO_IT.search(line[:start])) or _A_NUMBER.match(line, end):
            continue  # "Underwrite it with a light rehab" is one job.
        if out and start < out[-1][1]:
            out[-1] = (out[-1][0], max(end, out[-1][1]), out[-1][2] | {name})
        else:
            out.append((start, end, {name}))
    return out


class _Yes:
    """Which job each yes in a message belongs to. A yes covers the work it names, or the work it's said with. One that
    names no work counts when the message asks for one job. Anything we can't place covers nothing, so we ask."""

    def __init__(self, text: str | None, work: str, works: dict, place: dict | None):
        self.work, self.works, self.place = work, works, place or {}
        self.lines = [line for part in said(text) for piece in _STOP.split(part) if (line := _fold(piece).strip())]
        self.asked = [(line, *found) for line in self.lines for found in _named_work(line, works)]
        self.often = sum(work in names for *_, names in self.asked) > 1
        self.whole = " . ".join(self.lines)

    def _here(self, *around: str) -> bool:
        """The closest words that name a place name this job's."""
        for words in around:
            found = _about(words, self.place, strict=self.often)
            if found is not None:
                return found
        return not (self.place and self.often)

    def job(self, line: str, jobs: list, at: int) -> bool:
        start, end, names = jobs[at]
        after = line[end:jobs[at + 1][0] if at + 1 < len(jobs) else len(line)]
        # Asked for twice, each one is only about the place said with it.
        return self.work in names and self._here(line[start:end] + after, line, *(() if self.often else (self.whole,)))

    def alone(self, line: str = "") -> bool:
        """The message asks for one job, and it's this one."""
        streets = {(number, tail[0]) for number, tail in _places(self.whole)[0]}
        return (all(self.work in names for *_, names in self.asked) and len(streets) < 2 and (len(streets) == 1 or not self.often)
                and self._here(line, self.whole))

    def beside(self, line: str, start: int, end: int) -> bool:
        """The work a yes is said with: what comes just before it, or else just after."""
        jobs = _named_work(line, self.works)
        before = [at for at, job in enumerate(jobs) if job[0] < end]
        if before:
            at = before[-1]
            while at and _TOGETHER.fullmatch(line[jobs[at - 1][1]:jobs[at][0]]):
                before, at = [*before, at - 1], at - 1
            return any(self.job(line, jobs, i) for i in range(at, max(before) + 1))
        return self.job(line, jobs, 0) if jobs else self.alone(line)

    def ahead(self, line: str) -> bool:
        """"Go ahead and" this work, with whatever "and" adds to it. A comma or "then" starts something else."""
        jobs = _named_work(line, self.works)
        for first, (start, *_) in enumerate(jobs):
            if not _GO_TO_IT.search(line[:start]):
                continue
            last = first
            while last + 1 < len(jobs) and _AND_ALSO.fullmatch(line[jobs[last][1]:jobs[last + 1][0]]):
                last += 1
            if any(self.job(line, jobs, at) for at in range(first, last + 1)):
                return True
        both = _GO_AHEAD.search(line)
        if both and re.match(r"\W*(?:(?:and|with|on|do|run)\W+)*(?:both|all|everything)\b", line[both.end():]):
            return any(self.job(line, jobs, at) for at in range(len(jobs))) or not jobs
        trailing = re.search(rf"[,–—-]\s*(?:{_GO_AHEAD.pattern})", line)
        return bool(trailing and jobs and jobs[-1][1] <= trailing.start() and _ONLY_ASKING.fullmatch(line[trailing.end():])
                    and self.beside(line, trailing.start(), trailing.end()))

    def given(self, line: str, start: int, end: int, *, thing: re.Pattern) -> bool:
        """A yes to one action, by what it says it's for: "credits for the comps", "post it", "before posting the rehab"."""
        jobs = _named_work(line, self.works)
        if any(start <= job[0] < end for job in jobs):
            return any(self.job(line, jobs, at) for at, job in enumerate(jobs) if start <= job[0] < end)
        clause = re.split(r"[,;]|\b(?:and|but|then)\b", line[end:])[0]
        inside = [at for at, job in enumerate(jobs) if end <= job[0] < end + len(clause)]
        if inside:
            return self.job(line, jobs, inside[0])
        if re.match(r"\W*(?:(?:for|on|to|with)\W+)?(?:both|all|everything|anything)\b", clause):
            return self.beside(line, start, end) or not jobs and self._here(self.whole)
        about = _about(clause, self.place)
        if any(_places(clause)):  # "Credits for 12 Oak St"
            on_it = [names for told, at, _, names in self.asked if _about(told[at:], self.place) is not False]
            return about is True and all(self.work in names for names in on_it)
        return bool(thing.match(clause)) and self.beside(line, start, end)


def covers(text: str | None, pattern: re.Pattern, work: str, works: dict, place: dict | None = None) -> bool:
    """They gave this permission themselves, and gave it to this job."""
    yes = _Yes(text, work, works, place)
    return any(yes.given(line, found.start(), found.end(), thing=_SPENT_ON if pattern.search("use credits") else _POSTED)
               for line in yes.lines for found in pattern.finditer(line))


def permits(text: str | None, work: str, works: dict, place: dict | None = None) -> set[str]:
    """What the operator's words say yes to for one job: which of start, spend and post. `work` is one of `works`
    (name: how they'd ask for it), and `place` its inputs. The rule itself stays (_lifts). "Go ahead and run comps on
    44 Pine St", "I approve credits for the buyer list" and "I approve the tag" say nothing about an underwrite."""
    out, yes = set(), _Yes(text, work, works, place)
    if covers(text, _GO_SPEND, work, works, place):
        out |= {"start", "spend"}
    if covers(text, _POST_ORDER, work, works, place):
        out.add("post")
    if any(yes.ahead(line) for line in yes.lines):
        out |= set(NAMES)
    _use_roster()
    for line in _sentences(text):
        named = {name for name, words in (("spend", _HOLDS_SPEND), ("post", _POST_WORD)) if words.search(line)}
        if _GO_AHEAD.search(line) and _ONLY_ASKING.fullmatch(_GO_AHEAD.sub(" ", line)):
            # "Yes, go ahead." answers what we just asked. A plain "ok" may be answering something else.
            if yes.alone() or re.search(r"\b(?:both|all|everything)\b", line):
                out |= named | {"start"} if named else set(NAMES)
        if yes.asked and (waived := _NO_ASKING.search(line)) and not _NO.search(_NO_ASKING.sub(" ", line)):
            clause = re.split(r"[,;]|\bbut\b", line[waived.end():])[0]  # "Underwrite 12 Oak St, no need to ask first."
            only = {name for name, words in (("spend", _HOLDS_SPEND), ("post", _POST_WORD)) if words.search(clause)}
            if yes.given(line, waived.start(), waived.end(), thing=_ASKED_FIRST):
                out |= only | ({"start"} if "spend" in only else set()) if only else set(NAMES)
    return out - awaiting(text)


def changes(text: str | None, requests) -> tuple[set[str], set[str]]:
    """(rules this message sets for everything after it, rules it lifts)."""
    return _limits(text, requests)[0], _lifts(text, requests)


def holds_back(text: str | None, requests) -> set[str]:
    """What a follow-up holds on work that hasn't started: "Don't post it", "Wait", "Ask me before you spend anything"."""
    _use_roster()
    if _asked_for(text, requests):
        return set()  # It's about its own request.
    lines = [line for line in _sentences(text) if _FORBIDS.match(line) or _free_only(line)]
    return set().union(*_limits(text, requests), {"spend"} if any(spending(line) == "no" for line in lines) else (),
                       {"post"} if any(posting(line) == "no" for line in lines) else ())


def standing(earlier: list[str], text: str | None, requests, kept=None) -> list[str]:
    """What waits for them on this message, from what they said before it. `kept` is the rules they've set and not
    lifted (app/conversation.py saves them, so they outlast the recent messages). Without it, `earlier` is all there is.
    A yes in this message isn't taken off here: it belongs to one job, and which job is only known later (permits)."""
    requests = list(requests)
    works = {str(n): pattern for n, pattern in enumerate(requests)}
    rules, once = set(kept or ()), set()
    for said_then in [*earlier, text]:
        sets, lifts = changes(said_then, requests)
        if kept is None:
            rules = (rules - lifts) | sets
        if said_then is not text:
            # Only a yes that names nothing else settles what was left waiting.
            once = (once - lifts - permits(said_then, "", works)) | _limits(said_then, requests)[1]
        else:
            once -= lifts
    return [name for name in NAMES if name in rules | once]


def reminder(names) -> str:
    """The same limits in words every reading here understands."""
    return "\n".join(f"Ask me before you {name}." for name in NAMES if name in (names or ()))


def holds_spending(text: str | None) -> bool:
    """No paid opens under this message: free only, or they want to decide first."""
    return _free_only(text) or bool(awaiting(text) & {"start", "spend"})


def _free_only(text: str | None) -> bool:
    folded = " ".join(_straight(text).casefold().split())
    return bool(_FREE_ONLY.search(folded) or _MUST_BE_FREE.search(folded) or _zero_budget(text))


def _zero_budget(text: str | None) -> bool:
    """They have nothing to spend on our work. What they have for the house doesn't count."""
    line = _fold(_straight(text))
    for found in _ZERO_BUDGET.finditer(line):
        start = max((cut.end() for cut in re.finditer(r"[.!?;,\n]", line[:found.start()])), default=0)
        clause = line[start:found.end()] + re.split(r"[.!?;,\n]", line[found.end():])[0]
        lead = re.search(r"(?:^|[.!?;,\n])\s*((?:for|on|as for)\b[^.!?;,\n]*),\s*$", line[:start])  # "For the rehab, my budget is zero."
        if not _HOUSE_MONEY.search(clause) and not (lead and _HOUSE_MONEY.search(lead[1])):
            return True
    return False


def spending(text: str | None) -> str:
    """"no" when they held spending back, "ask" when they brought it up without saying yes, else ""."""
    folded = " ".join(_straight(text).casefold().split())
    if _turned_down(text, _SPEND, _PAID) or _free_only(text) or usage.refuses(folded):
        return "no"
    unclear = any(_USE_WORD.search(line) and not _USE_OK.search(line) or _USE_WORD.search(line) and asks
                  for part in said(text) for line, asks in _lines(part))
    return "ask" if unclear or usage.billing_open(folded) or "spend" in awaiting(text) else ""


def posting(text: str | None, address: str = "") -> str:
    """"no" when they held the post back, "ask" when they brought it up without telling us to, else ""."""
    text = whole = _straight(text)
    for name in {address, address.split(",")[0]} - {""}:  # 12 Post Oak Rd isn't about posting.
        text = re.sub(re.escape(name.strip()), " here ", text, flags=re.I)
    text = _ON_POST_RD.sub(r"\1", text)
    if _turned_down(text, _WRITE, _FILED) or any(
            held.search(" ".join(text.casefold().split())) for held in (_KEEP_BACK, _IN_CHAT, _NO_CHANGES)):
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
