"""Learning in an operator's text conversation.

The sender comes from the chat gateway and their authority from LEARNING_REVIEWERS. A lesson is
decided only by the answer to a question the approval path in app/jobs.py delivered.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import replace

from . import asks, brain, jobs, learning, lesson_access, origin, quotes, registry, usage
from .registry import Agent

TOOLS = frozenset({"propose_lesson", "list_lesson_proposals"})

_WHERE = r"(?:(?:the|our|my|your|shared|company|team)\s+)*(?:brain|memory|knowledge)"
_ASK = re.compile(
    r"^(?:(?:please|pls|also|and|ok|okay)[,\s]+)*"
    r"(?:(?:remember|memori[sz]e)(?:\s+(?:this|that))?\s*:\s*|(?:remember|memori[sz]e)\s+that\s+"
    rf"|(?:save|add|store|record|write|put|keep)\s+(?:(?:this|that|it)\s+)?(?:to|in|into)\s+{_WHERE}"
    r"(?:\s*:\s*(?:that\s+)?|,?\s+that\s+))(?P<fact>.+)$",
    re.I | re.S,
)
_ASK_AFTER = re.compile(
    rf"^(?P<fact>.+?[.!])\s+(?:please\s+)?(?:remember\s+(?:that|this)|(?:save|add|store)\s+(?:that|this|it)\s+"
    rf"(?:to|in|into)\s+{_WHERE})[.!]?$",
    re.I | re.S,
)
# Words that make the request conditional, hypothetical, temporary or someone else's.
_UNSURE = re.compile(
    r"\?|\b(?:if|unless|until|whether|when i|what if|for now|for today|just kidding|jk|never ?mind|"
    r"(?:don't|dont|do not|never) (?:save|remember|store|keep)|(?:he|she|they|someone|seller) (?:said|says|wrote)|"
    r"for example|e\.g\.|hypothetically|pretend|suppose|imagine|ask me|check with|before you)\b",
    re.I,
)
_VAGUE = re.compile(r"^(?:to|when|how|what|where|who|why|whether|me|this|that|it|the time)\b", re.I)
_ABOUT = re.compile(r"\b(?:lessons?|what (?:did|have|should|can) (?:you|we) learn(?:ed)?)\b", re.I)


def _sender(payload: dict) -> str:
    return str(payload.get("operator_id") or "")


def _source(payload: dict) -> str:
    """The account and connection a proposal's evidence came from."""
    return origin.scope({"account_id": payload.get("account_id")})


def _usable(payload: dict, row: dict) -> bool:
    return not row.get("source") or row["source"] == _source(payload)


def available() -> bool:
    try:
        learning.company_id()
    except learning.CompanyError:
        return False
    return True


def stated_fact(text: str) -> str:
    """The exact fact an operator explicitly asked to keep, when that request is the whole message."""
    text = str(text or "").strip()
    if not text or quotes.cited(text) or quotes.marked(text) or quotes.own_words(text) != text:
        return ""
    said = " ".join(text.split())
    if _UNSURE.search(said.replace("’", "'")):
        return ""
    said = re.sub(rf"^(?:(?:hey|hi|ok|okay)[,\s]+)?@?(?:{registry.pattern()})[,:]?\s+", "", said, flags=re.I)
    found = _ASK.match(said) or _ASK_AFTER.match(said)
    fact = found["fact"].strip() if found else ""
    if len(fact) < 8 or _VAGUE.match(fact) or len(fact.split()) < 3:
        return ""
    return fact


def about_learning(payload: dict, text: str) -> bool:
    """An authorized sender's own request to save a fact or work on lessons."""
    if not learning.chat_roles(_sender(payload)):
        return False
    return bool(stated_fact(text) or _ABOUT.search(quotes.without_examples(quotes.own_words(text))))


_STALE = "This request wasn't made for the company configured now, so no lesson or fact was read or saved. Ask again."


def _share(payload: dict, binding: dict) -> None:
    lesson_access.keep(payload, {lesson_access.FIELD: [binding]})


def brain_tool(agent: Agent, payload: dict):
    """update_brain, carrying the operator's explicit instruction when this turn has one."""
    text = str(payload.get("text") or "")
    plain = brain.update_tool(agent.name)
    fact = stated_fact(text) if learning.chat_operator(agent, _sender(payload)) else ""
    if not fact or payload.get("additions") or payload.get("original") or usage.moved(payload):
        return plain
    if {"start", "post"} & (set(jobs.held_back(payload)) | asks.awaiting(text, "")):
        return plain
    sent = str(payload.get("first_message_id") or payload.get("task_id") or "")
    if not sent:
        return plain
    once = hashlib.sha256("\0".join((str(payload.get("conversation_id") or payload.get("channel_id") or ""),
                                     _sender(payload), sent, fact)).encode()).hexdigest()[:24]
    trusted = brain.update_tool(agent.name, {
        "authorized": True, "explicit": True, "fact": fact, "source": f"operator said ({_sender(payload)})",
        "company": payload.get(lesson_access.COMPANY) or "", "once": once})

    def run(args: dict) -> dict:
        if not lesson_access.same_company(payload):
            return {"ok": False, "saved": False, "error": _STALE}
        if not learning.chat_operator(agent, _sender(payload)):
            return plain.run(args)
        return trusted.run(args)

    return replace(trusted, run=run)


def question(payload: dict, asked: dict | None) -> dict | None:
    """An approval question to post. One about a lesson goes out only while its reader still has access."""
    shown = jobs.lesson_in(payload, asked)
    if shown is None:
        return asked
    if not lesson_access.same_company(payload) or not lesson_access.holds(shown.get("access"), payload):
        return None
    _share(payload, shown["access"])
    return asked


def _shown(row: dict) -> dict:
    return {k: row.get(k) for k in ("id", "lesson", "why", "evidence", "audience", "created_at")}


def _ask(agent: Agent, payload: dict, row: dict, reviewer: str) -> dict:
    return jobs.ask_lesson(payload, {
        "proposal": row["id"], "company": row["company"], "agent_id": row["agent_id"],
        "fingerprint": row["fingerprint"], "reviewer": reviewer, "source": _source(payload),
        "access": lesson_access.bind(agent, payload, reviewer),
        "lesson": row["lesson"], "why": row["why"], "evidence": row["evidence"],
        "audience_label": "the whole company" if row["audience"] == "company" else f"{agent.label} only",
    })


def tools(agent: Agent, payload: dict, trusted=lambda: True) -> list:
    """propose_lesson and list_lesson_proposals bound to this turn's sender. `trusted` checks evidence ownership."""
    propose_tool, list_tool = learning.tools(agent, actor="")

    def closed() -> dict | None:
        if not lesson_access.same_company(payload):
            return {"ok": False, "error": _STALE}
        if not trusted() or usage.moved(payload) or origin.stale(payload) or origin.adrift(payload):
            return {"ok": False, "error": "The evidence on this turn can't be verified for this account. No lesson."}
        if not learning.identity_ready(agent):
            return {"ok": False, "error": "This employee's identity is missing, invalid or duplicated. "
                                          "Lessons stay closed until it is fixed."}
        return None

    def propose(args: dict) -> dict:
        if stop := closed():
            return stop
        reviewer = learning.chat_reviewer(agent, _sender(payload))
        if reviewer and (why := jobs.lesson_blocked(payload)):
            return {"ok": False, "error": why}
        made = learning.propose(
            agent, lesson=str(args.get("lesson") or ""), why=str(args.get("why") or ""),
            evidence=str(args.get("evidence") or ""), audience=str(args.get("audience") or "agent"),
            source=_source(payload), company=payload[lesson_access.COMPANY],
        )
        if not made.get("ok"):
            return made
        row = made["proposal"]
        _share(payload, lesson_access.bind(agent, payload, reviewer))
        if not reviewer:
            return {"ok": True, "saved": False, "proposal_id": row["id"],
                    "note": (f"Queued for {row['reviewer']}. The person here can't approve it, so don't ask them. "
                             "Nothing is remembered until that reviewer approves it.")}
        asked = _ask(agent, payload, row, reviewer)
        if not asked.get("ok"):
            return {"ok": True, "saved": False, "proposal_id": row["id"],
                    "note": f"Queued, but not asked. {asked.get('error')}"}
        return {"ok": True, "saved": False, "proposal_id": row["id"], "question": asked["question"],
                "note": asked["note"]}

    def listing(args: dict) -> dict:
        if stop := closed():
            return {**stop, "proposals": []}
        reviewer = learning.chat_reviewer(agent, _sender(payload))
        found = learning.tools(agent, actor=reviewer)[1].run({})
        if not found.get("ok"):
            return found
        rows = [row for row in found["proposals"]
                if _usable(payload, row) and row.get("company") == payload[lesson_access.COMPANY]]
        if rows:
            _share(payload, lesson_access.bind(agent, payload, reviewer))
        out = {"ok": True, "proposals": [_shown(row) for row in rows], "note": found["note"]}
        wanted = str(args.get("review") or "").strip()
        if not wanted:
            return out
        row = next((r for r in rows if wanted.casefold() == "next" or r["id"] == wanted), None)
        if row is None:
            return {"ok": False, "proposals": out["proposals"], "error": "No pending lesson matches that."}
        asked = _ask(agent, payload, row, reviewer)
        if not asked.get("ok"):
            return {"ok": False, "proposals": out["proposals"], "error": asked.get("error")}
        return {**out, "question": asked["question"], "note": asked["note"]}

    props = {k: v for k, v in propose_tool.schema["input_schema"]["properties"].items() if k != "outcome_ids"}
    return [
        replace(propose_tool, run=propose, schema={
            **propose_tool.schema,
            "description": ("Propose one durable lesson you concluded, for human review. Give why it matters and the "
                            "evidence. Nothing is saved until the reviewer approves. When a question is returned it is "
                            "added after your reply, so don't write it yourself. audience 'agent' keeps it with you; "
                            "'company' shares it with the team. No seller details, guesses, permissions, spending or "
                            "business-rule changes."),
            "input_schema": {**propose_tool.schema["input_schema"], "properties": props},
        }),
        replace(list_tool, run=listing, schema={
            **list_tool.schema,
            "description": ("List your pending lesson proposals for the reviewer. Set review to a proposal id or "
                            "'next' to ask them to approve or decline that one."),
            "input_schema": {"type": "object", "properties": {
                "review": {"type": "string", "description": "Optional proposal id, or 'next'."}}},
        }),
    ]


def settle(agent: Agent, payload: dict, heard: str) -> str:
    """Decide the lesson this message answers and return what to tell the operator, or "" to carry on."""
    if not payload.get("answering") or payload.get("owner") != agent.name:
        return ""
    answer = jobs.lesson_answer(payload, heard)
    if not answer:
        return ""
    decision, shown = answer

    def decide() -> dict:
        if not lesson_access.same_company(payload) or learning.company_id() != shown.get("company"):
            return {"ok": False, "error": "This lesson belongs to another company."}
        if not learning.identity_ready(agent) or learning.agent_id(agent) != shown.get("agent_id"):
            return {"ok": False, "error": "This lesson belongs to a different employee identity."}
        reviewer = learning.chat_reviewer(agent, _sender(payload))
        if not reviewer or reviewer != shown.get("reviewer"):
            return {"ok": False, "error": "Only the designated reviewer can decide this lesson."}
        row = learning.proposal(shown.get("proposal"))
        if shown.get("source") != _source(payload) or not _usable(payload, row) \
                or not lesson_access.holds(shown.get("access"), payload):
            return {"ok": False, "error": "The connected account changed after this lesson was shown."}
        done = learning.decide(shown["proposal"], decision, reviewer=reviewer, actor=reviewer,
                               lesson=shown["lesson"], company=shown["company"], sender=_sender(payload),
                               expected=shown["fingerprint"])
        return {"ok": True} if done.get("ok") else {"ok": False, "error": done.get("error")}

    out = jobs.settle_lesson(payload, shown, decision, decide)
    if not out.get("ok"):
        return f"Nothing changed. {out.get('error')}"
    if decision == "refuse":
        return "Declined. I won't keep that lesson."
    return f"Saved that lesson for {shown['audience_label']}."
