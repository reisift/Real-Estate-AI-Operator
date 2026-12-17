"""Run an agent task.

  operator_message  chat (Discord or Slack) → agent model (Anthropic), then the skill's model after a skill runs
  introduce_self    Hello World intro, deterministic, then hand the mic to next_teammate
"""
from __future__ import annotations

import asyncio
import json
import re
import sys

import httpx
from dataclasses import dataclass, field
from pathlib import Path

from . import brain, chat, config, jobs, llm, skills, spend
from .hello import CHAIN
from .registry import Agent


@dataclass
class RunResult:
    text: str
    cost_usd: float = 0.0
    turns: int = 0
    handoff: dict | None = None  # {target_agent, task_type, payload}
    calls: list[dict] = field(default_factory=list)  # per model call: model, tokens, cost_usd, seconds
    reply: str = ""  # the model's own words, without attachments
    files: list[dict] = field(default_factory=list)  # [{name, content}] posted after the text
    posted: bool = False  # True when this run already put each reply in the channel


def _with_attachments(reply: str, attachments: list[dict]) -> tuple[str, list[dict]]:
    texts = [a["text"] for a in attachments if a.get("text")]
    files = [a["file"] for a in attachments if a.get("file")]
    return "\n\n".join([reply, *texts]).strip(), files


def _log(msg: str) -> None:
    print(f"[runner] {msg}", file=sys.stderr, flush=True)


# ── Hello World ───────────────────────────────────────────────────────────────

def _hello_intro(agent: Agent, payload: dict) -> RunResult:
    roster = list(payload.get("roster") or [])
    greeting = (payload.get("greeting") or "Hello World").strip()
    chain = payload.get("chain_full") or CHAIN

    line = agent.introduction.strip() or f"I'm {agent.label} ({agent.role}). {agent.job_for_operator}"
    roster.append(agent.label)
    text = f"{greeting}!\n\n{line}\n\n_Team on this thread so far ({len(roster)}):_ " + ", ".join(roster)

    try:
        idx = chain.index(agent.name)
        nxt = chain[idx + 1] if idx + 1 < len(chain) else None
    except ValueError:
        nxt = None

    if not nxt:
        if len(chain) > 1:
            text += "\n\n**Meet the team — complete.**"
        return RunResult(text=text)

    return RunResult(
        text=text,
        handoff={
            "target_agent": nxt,
            "task_type": "introduce_self",
            "payload": {"greeting": greeting, "roster": roster, "chain_full": chain},
        },
    )


def _pitch_datasift(agent: Agent, payload: dict) -> RunResult:
    """Team chain: each agent says why DataSift is cool from the brain, then passes the mic."""
    roster = list(payload.get("roster") or [])
    said = list(payload.get("said") or [])
    chain = payload.get("chain_full") or CHAIN
    try:
        idx = chain.index(agent.name)
        nxt = chain[idx + 1] if idx + 1 < len(chain) else None
    except ValueError:
        nxt = None

    persona = _read(config.REPO_ROOT / "agents" / agent.name / "CLAUDE.md")
    system = "\n\n---\n\n".join(
        [
            *_shared_context(),
            (
                f"You are {agent.label}, {agent.role} on the Real Estate AI Operator team.\n"
                f"Your job: {agent.job_for_operator.strip()}\n"
                "The operator asked how cool DataSift is. Answer from datasift/why-its-cool.md in the "
                f"shared brain, starting with the {agent.label} section, in the voice above. In 3 plain "
                "sentences: one thing DataSift lets them do, one customer from that page who did it "
                "(say what they reported, and link their story), and what to try first. Pick a feature "
                "and a customer no teammate has used. Say what DataSift does, not that you did it. "
                "No tools. No tables. Under 700 characters.\n\n"
                f"# Persona\n\n{persona or '(none)'}\n\n"
                f"{_BRAIN_WINS}"
            ),
        ]
    )

    if not config.ANTHROPIC_API_KEY:
        line = (
            f"{agent.label} ({agent.role}): DataSift puts nationwide data, lead gen, and lead "
            "management in one place so operators get clarity instead of guessing."
        )
    else:
        response = llm.complete_with_fallback(
            [agent.model_spec],
            system=system,
            messages=[
                {
                    "role": "user",
                    "content": "How cool is DataSift? Give your angle.\n\n"
                    + ("Teammates already said:\n" + "\n".join(said) if said else "You go first."),
                }
            ],
            tools=[],
            tool_choice={"type": "none"},
            max_tokens=400,
        )
        line = _text_of(response.content) or (
            f"{agent.label}: DataSift is clarity for operators — data and pipeline in one place."
        )

    roster.append(agent.label)
    said.append(f"{agent.label}: {line}")
    text = f"{line}\n\n_Team on this thread so far ({len(roster)}):_ " + ", ".join(roster)
    if not nxt:
        if len(chain) > 1:
            text += (
                "\n\n_Customer results are their own. They aren't typical or promised._"
                "\n\n**DataSift pitch — complete.** Next: fill your own `brain/` "
                "(interview in `brain/interview.md`) so we talk about *your* company, then keep building skills."
            )
        return RunResult(text=text)
    return RunResult(
        text=text,
        handoff={
            "target_agent": nxt,
            "task_type": "pitch_datasift",
            "payload": {
                "roster": roster,
                "said": said,
                "chain_full": chain,
                "channel_id": payload.get("channel_id"),
            },
        },
    )


# ── Chat ──────────────────────────────────────────────────────────────

def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _room_kind(agent: Agent, payload: dict) -> str:
    """team | agent | shared. Older payloads only carry the room name."""
    room = payload.get("room") or agent.name
    return payload.get("room_kind") or ("agent" if room == agent.name else "team" if room in ("general", "ai-team") else "shared")


def _where(agent: Agent, payload: dict) -> str:
    room = payload.get("room") or agent.name
    kind = _room_kind(agent, payload)
    if kind == "team":
        return f"#{room}, the main team chat. Everyone's here, but you were the one addressed, so answer as yourself only."
    if room == agent.name or (kind == "agent" and agent.name in (payload.get("members") or [])):
        return f"#{room}, your own channel. The operator is talking only to you."
    if kind == "agent":
        return f"#{room}, {room.title()}'s channel."
    others = [m.title() for m in payload.get("members") or [] if m != agent.name]
    with_whom = f" with {', '.join(others)}" if others else ""
    return f"#{room}, a shared channel{with_whom}. You were the one addressed, so answer as yourself only."


def _chat_system(agent: Agent, payload: dict, tools: list[skills.Tool], handed_off_by: str | None) -> str:
    where = _where(agent, payload)
    if handed_off_by:
        where += (
            f" {handed_off_by.title()} handed you this request. Answer the operator directly. "
            f"Don't hand it back to {handed_off_by.title()}."
        )

    skill_tools = [
        t.name for t in tools if t.name not in ("hand_off", "update_brain", "brain_search", "brain_list", "brain_read", "spend")
    ]
    if skill_tools:
        tool_line = (
            "Your skill tools: " + ", ".join(skill_tools) + ". "
            "A conversation can stay a conversation. Reason and brainstorm. "
            "For real-estate work, open the matching brain methodology / Bootcamp page "
            "(comps, rehab, lead management, acquisitions) — that page is why we work that way and which "
            "skill to run; SKILL.md is how. If you understand what they want, run the skill — no confirmation ritual. "
            "If you do not understand their words or expectations, ask one or two short questions and keep "
            "the conversation open — do not invent a run and do not end with a dead stop. "
            "When you finish an answer or skill result, ask if they need anything else; if they say no, wait."
        )
    else:
        tool_line = "You have no live DataSift skill tools. Do not claim a record pull or a report ran."
    if any(t.name in ("brain_list", "brain_read") for t in tools):
        tool_line += (
            " brain_search finds a brain page and brain_read opens it. For skills, DataSift how-tos, "
            "features, prices, or customer stories, search and read before answering, and give the "
            "operator the article's link. Prefer methodology / acquisitions / lead-management "
            "pages for who-owns-what. If no page covers it, say so."
        )
    if any(t.name == "spend" for t in tools):
        tool_line += (
            " spend is the team model-cost ledger. When asked what you, a teammate, or a model has cost, "
            "or whether you track cost, call spend and answer from it. You do track it. Never say you don't."
        )
    tool_line += (
        " The brain is who the operator is and how this company works. It is not the limit of what you can think. "
        "Use your own knowledge. web_search looks up a current outside fact, a market, a city, or the news. "
        "Use it when the answer needs that, then say what you found. "
        "The core brain pages are already in this prompt. Answering from a brain page is not a live pull. "
        "A message already in this channel is not a live record. Tasks, assignee, and status come from a skill you run on this turn. "
        "datasift/account-actions maps operator language to datasift_account actions "
        "(activity log → record-log, message board → record-notes, SiftMap counts → map-search). "
        "Talk in business outcomes — never say the skill name 'datasift account' or that a skill finished. "
        "Answer the question from the tool result in plain words; no JSON dumps."
    )
    tool_line += (
        " If the request needs a teammate's skill, call hand_off with that teammate and the full "
        "request instead of telling the operator to go elsewhere."
    )
    tool_line += (
        " After a skill run or when the operator states a lasting company/operator fact "
        "(markets, buy box, team roles, preferences, never-do), call update_brain. "
        "Do not save one-off seller dossiers or full phone numbers."
    )

    parts = [
        *_shared_context(),
        (
            f"You are {agent.label}, {agent.role}, on a real estate operator's AI team.\n"
            f"Your job: {agent.job_for_operator.strip()}\n"
            f"You are in {where}\n"
            "This channel does not change the rules. Your own channel, #general, a shared channel, "
            "and a handoff all use the voice and the brain above.\n"
            f"This is a live {chat.name()} conversation. Earlier messages show the operator as "
            "'Operator (<name>):' and teammates as '<Name> (teammate):'.\n"
            f"{tool_line}\n"
            "Keep replies under 1500 characters. Plain sentences, no tables."
        ),
    ]
    persona = _read(agent.cwd / "CLAUDE.md")
    if persona:
        parts.append("# Your CLAUDE.md\n\n" + persona)
    for name, doc in skills.skill_docs(agent):
        parts.append(f"# Skill: {name} (SKILL.md)\n\n{doc.strip()}")
    parts.append(_BRAIN_WINS)
    return "\n\n---\n\n".join(parts)


def _history(agent: Agent, channel_id: str, before: str | None, thread: str | None) -> list[dict]:
    """Recent channel messages as Anthropic turns: this agent = assistant, everyone else = user."""
    turns: list[dict] = []
    for m in chat.history(channel_id, agent=agent.name, before=before, limit=config.CHAT_HISTORY_MESSAGES, thread=thread):
        if m["who"] == "self":
            turns.append({"role": "assistant", "content": m["text"]})
        elif m["who"] == "teammate":
            turns.append({"role": "user", "content": f"{m['name']} (teammate): {m['text']}"})
        else:
            turns.append({"role": "user", "content": f"Operator ({m['name']}): {m['text']}"})
    return turns


def _merge_turns(turns: list[dict]) -> list[dict]:
    """Collapse same-role runs and drop leading assistant turns (API wants user first)."""
    merged: list[dict] = []
    for t in turns:
        if merged and merged[-1]["role"] == t["role"]:
            merged[-1]["content"] += "\n\n" + t["content"]
        else:
            merged.append(dict(t))
    while merged and merged[0]["role"] == "assistant":
        merged.pop(0)
    return merged


def _text_of(content: list[dict]) -> str:
    return "\n".join(b.get("text") or "" for b in content if b.get("type") == "text").strip()


def _operator_reply(agent: Agent, payload: dict, skill_models: list[str] | None = None) -> RunResult:
    """Agent model (Anthropic) reads the request and picks tools. Once a skill tool runs, the
    rest of the turn uses that skill's model chain (reference/models.md). `skill_models`
    overrides the chain for every skill — used by scripts/ab_test_skill.py."""
    if not config.ANTHROPIC_API_KEY:
        return RunResult(
            text=(
                f"{agent.label} can't answer yet because this running process does not "
                "have `ANTHROPIC_API_KEY` loaded.\n\n"
                "Fix: set the key in `.env` (local) or Fly secrets, then restart the Discord gateway."
            )
        )

    heard = (payload.get("text") or "").strip() or "(empty message)"
    channel_id = payload.get("channel_id") or ""
    handed_off_by = payload.get("handed_off_by")
    handoff: dict = {}
    tools = skills.tools_for(agent) + [
        *brain.navigation_tools(),
        spend.tool(),
        skills.handoff_tool(agent, handoff),
        brain.update_tool(agent.name),
    ]
    by_name = {t.name: t for t in tools}

    turns = _history(agent, channel_id, payload.get("first_message_id"), payload.get("thread"))
    if handed_off_by:
        turns.append(
            {"role": "user", "content": f"{handed_off_by.title()} (teammate) handed you this from the operator: {heard}"}
        )
    else:
        opened = brain.opened_note(heard)
        ledger = spend.note(heard)
        prefix = ""
        if ledger:
            prefix += ledger + "\n\n"
        if opened:
            prefix += opened + "\n\n"
        turns.append({"role": "user", "content": f"{prefix}Operator: {heard}"})
    messages: list[dict] = _merge_turns(turns)

    system = _chat_system(agent, payload, tools, handed_off_by)
    schemas = operator_schemas(tools)
    models = [agent.model_spec]
    calls: list[dict] = []
    attachments: list[dict] = []
    pauses = 0

    def result(text: str, **kw) -> RunResult:
        full, files = _with_attachments(text, attachments)
        return RunResult(
            text=full,
            reply=text,
            files=files,
            cost_usd=sum(c["cost_usd"] for c in calls),
            turns=len(calls),
            calls=calls,
            **kw,
        )

    rounds = 0
    while True:
        tool_choice = {"type": "none"} if rounds >= config.CHAT_MAX_TOOL_ROUNDS else None
        response = llm.complete_with_fallback(
            models,
            system=system,
            messages=messages,
            tools=schemas,
            tool_choice=tool_choice,
            max_tokens=config.CHAT_MAX_TOKENS,
        )
        calls.extend(response.failed)
        calls.append(response.usage())
        content = response.content
        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": content})
            pauses += 1
            if pauses < 4:
                continue
        tool_uses = [b for b in content if b.get("type") == "tool_use"]

        if response.stop_reason != "tool_use" or not tool_uses:
            text = _text_of(content)
            if handoff:
                target = handoff["target"]
                return result(
                    text or f"Passing this to {target.title()}.",
                    handoff={
                        "target_agent": target,
                        "task_type": "operator_message",
                        "payload": {
                            "text": handoff["request"],
                            "room": payload.get("room") or agent.name,
                            "room_kind": _room_kind(agent, payload),
                            "members": payload.get("members") or [],
                            "channel_id": channel_id,
                            "first_message_id": payload.get("first_message_id"),
                            "thread": payload.get("thread"),
                            "handed_off_by": agent.name,
                        },
                    },
                )
            if not text:
                raise RuntimeError(f"{response.model} returned no text")
            return result(text)

        rounds += 1
        messages.append({"role": "assistant", "content": content})
        results = []
        for use in tool_uses:
            tool = by_name.get(use.get("name"))
            if tool is None:
                out, is_error = f"Unknown tool {use.get('name')}", True
            elif jobs.is_background_tool(tool, dict(use.get("input") or {})):
                # Slow skills must not block Discord text — worker runs them, posts a human answer.
                inp = dict(use.get("input") or {})
                task = jobs.enqueue_skill(
                    agent,
                    tool,
                    inp,
                    channel_id=channel_id,
                    reply_to=payload.get("first_message_id") or payload.get("thread"),
                    source="discord",
                    ask=str(payload.get("text") or payload.get("message") or "")[:800],
                )
                _log(
                    f"{agent.name} -> background {tool.name} "
                    f"job={str(task.get('id') or '')[:8]} outcome={jobs.outcome_label(tool, inp)}"
                )
                out, is_error = jobs.started_result(tool, task, inp), False
                if tool.skill:
                    models = skill_models or skills.skill_models(agent, tool.skill)
            else:
                _log(f"{agent.name} -> {tool.name} {use.get('input')}")
                out, is_error = skills.run_tool(tool, use.get("input") or {}, attachments)
                if tool.name not in ("hand_off", "update_brain", "brain_search", "brain_list", "brain_read", "spend") and tool.skill:
                    models = skill_models or skills.skill_models(agent, tool.skill)
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": use.get("id"),
                    "content": out,
                    "is_error": is_error,
                }
            )
        messages.append({"role": "user", "content": results})


def _scheduled_skill(agent: Agent, payload: dict, skill_models: list[str] | None = None) -> RunResult:
    """A schedule fired (app/scheduler.py). Run the skill's tool directly, then the skill's model
    may call update_brain and writes the summary. Attachments post verbatim below it."""
    skill = payload.get("skill") or ""
    tools = skills.tools_for(agent)
    tool = next((t for t in tools if t.skill == skill), None)
    if tool is None:
        return RunResult(text=f"{agent.label}: scheduled skill `{skill}` isn't active (installed + routed).")
    attachments: list[dict] = []
    _log(f"{agent.name} scheduled -> {tool.name}")
    out, is_error = skills.run_tool(tool, {}, attachments)
    if is_error or not config.ANTHROPIC_API_KEY:
        full, files = _with_attachments("", attachments)
        return RunResult(text=full or f"{agent.label}: `{skill}` failed: {out[:500]}", files=files)

    brain_tool = brain.update_tool(agent.name)
    summary_tools = [brain_tool]
    by_name = {brain_tool.name: brain_tool}
    messages: list[dict] = [
        {
            "role": "user",
            "content": (
                f"Scheduled run: your {skill} skill already ran. If the result has a durable "
                "company/operator fact, call update_brain, then give the operator your summary."
            ),
        },
        {"role": "assistant", "content": [{"type": "tool_use", "id": "scheduled_1", "name": tool.name, "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "scheduled_1", "content": out}]},
    ]
    models = skill_models or skills.skill_models(agent, skill)
    system = _chat_system(agent, payload, tools + summary_tools, None)
    calls: list[dict] = []
    reply = ""
    for rounds in range(3):
        tool_choice = None if rounds < 2 else {"type": "none"}
        response = llm.complete_with_fallback(
            models,
            system=system,
            messages=messages,
            tools=[t.schema for t in summary_tools],
            tool_choice=tool_choice,
            max_tokens=config.CHAT_MAX_TOKENS,
        )
        calls.extend(response.failed)
        calls.append(response.usage())
        content = response.content
        tool_uses = [b for b in content if b.get("type") == "tool_use"]
        if response.stop_reason != "tool_use" or not tool_uses:
            reply = _text_of(content)
            break
        messages.append({"role": "assistant", "content": content})
        results = []
        for use in tool_uses:
            t = by_name.get(use.get("name"))
            if t is None:
                out_t, is_err = f"Unknown tool {use.get('name')}", True
            else:
                _log(f"{agent.name} scheduled -> {t.name} {use.get('input')}")
                out_t, is_err = skills.run_tool(t, use.get("input") or {}, attachments)
            results.append(
                {
                    "type": "tool_result",
                    "tool_use_id": use.get("id"),
                    "content": out_t,
                    "is_error": is_err,
                }
            )
        messages.append({"role": "user", "content": results})

    full, files = _with_attachments(reply, attachments)
    return RunResult(
        text=full,
        reply=reply,
        files=files,
        cost_usd=sum(c["cost_usd"] for c in calls),
        turns=len(calls),
        calls=calls,
    )


_SILENT = re.compile(r"(?i)^\s*silent[.!]?\s*$")

_BRAIN_WINS = (
    "The voice and the operator brain above apply in every channel, including your own. "
    "brain/index.md is the map. Follow its wikilinks. A page that says it is not filled in holds nothing. "
    "Your CLAUDE.md is your job. It is not the product list and it is not who the operator is. "
    "A line in it that says to stay in your lane applies to running a tool, not to what you are allowed to know. "
    "If you said something different earlier in this channel, that reply is stale. The page wins."
)

# Anthropic runs this. OpenRouter never sees it (app/llm.py drops tools with no input_schema).
WEB_SEARCH = {"type": "web_search_20250305", "name": "web_search", "max_uses": 3}

_SKILL_RUN = re.compile(
    r"\b("
    r"doors?(?:\s+to\s+deal|\s+per\s+deal)"
    r"|(?:check|pull|run)\s+(?:it|that|doors|the skill|your skill)"
    r"|pull the record|look up the record"
    # "run a rehab" / "do comps" / "pull KPI" — not only "run it"
    r"|(?:check|pull|run|do|get)\s+(?:a\s+|the\s+|another\s+|that\s+)?"
    r"(?:rehab|comp|comps|comping|kpi|valuation|estimate)"
    r"|(?:rehab|comp|comps|comping|arv)\s+(?:this|that|the)\s+(?:property|address|one|deal)"
    # Post comps/rehab to the CRM message board
    r"|message\s+board"
    r"|(?:post|put|write)\s+(?:it|that|them|the\s+\w+)?\s*(?:on|to)\s+(?:the\s+)?(?:message\s+)?board"
    r"|commit(?:\s+the)?\s+note"
    r")\b",
    re.I,
)
_BOARD_WRITE = re.compile(
    r"message\s+board"
    r"|(?:post|put|write)\s+(?:it|that|them|the\s+\w+)?\s*(?:on|to)\s+(?:the\s+)?(?:message\s+)?board"
    r"|commit(?:\s+the)?\s+note",
    re.I,
)
_RECORD_ASK = re.compile(
    r"(?:"
    r"\b(?:in|inside of) our (?:account|count|county)\b|"
    r"\bin the account\b|"
    r"\blook(?:\s+it)?\s+up\b|"
    r"\b\d+\s+[A-Za-z]+|"
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\s+"
    r"(?:one|two|three|four|five|six|seven|eight|nine|ten|\d+)\s+\w+"
    r")",
    re.I,
)
_COMPING_ASK = re.compile(r"\b(?:comp|comps|comping|arv|as-?is\s+value|wholesale\s+(?:price|anchor))\b", re.I)
_REHAB_ASK = re.compile(r"\b(?:rehab|renovation\s+budget|scope of work|\bsow\b|repair\s+estimate)\b", re.I)
_KPI_ASK = re.compile(r"\b(?:kpi|stab.?m|lead.?management)\b", re.I)
_ACCOUNT_ASK = re.compile(
    r"\b(?:"
    r"datasift|sift\s+account|in\s+(?:our\s+|the\s+)?account|"
    r"(?:message\s+)?board|siftline|lead\s+management|"
    r"activity\s+log|siftmap|column|phase|"
    r"(?:hot|warm|cold|new|nurture)\s+(?:leads?|phase|column)|"
    r"how\s+many\s+(?:records?|properties|homes|sfrs?|single[\s-]?family)|"
    r"add\s+(?:the\s+)?(?:property|record)|"
    r"record\s+notes?|custom\s+fields?|lists?|presets?|documents?\s+tab|"
    # Lookups / CRM reads go through datasift-account (Roma has no record-lookup skill)
    r"look(?:\s+it)?\s+up|open\s+(?:the\s+)?record|pull\s+(?:the\s+)?record|"
    r"access(?:ing)?\s+(?:it|datasift|the\s+(?:account|record|property|board))|"
    r"check\s+(?:the\s+)?(?:record|property|account|file|board|log|activity)|"
    r"find\s+(?:the\s+)?(?:record|property)|"
    r"when\s+(?:was|did)\s+it|"
    r"\d+\s+[A-Za-z]+"  # street address fragment
    r")\b",
    re.I,
)
_HELD_SKILL = (
    "Not run — this sentence did not clearly ask for that skill. "
    "Do not invent a result. Do not call that skill again on this turn. "
    "Answer out loud from what you already know, or ask one short clarifying question. "
    "Do not go silent. Do not repeat an older channel message as the current record."
)
_BOARD_NOTE_TOOLS = frozenset({"real_estate_comping", "rehab_estimator"})
_THINK_BEATS = ("One second.", "Still thinking.", "Hang on.")
_TOOL_BEATS = {
    "datasift_account": (
        "Still pulling that up.",
        "Still on it — almost there.",
        "Hang on — still checking.",
    ),
    "real_estate_comping": (
        "Still pulling comps.",
        "Still on the comp set.",
        "Hang on — comps are still running.",
    ),
    "rehab_estimator": (
        "Still running rehab numbers.",
        "Still on the estimate.",
        "Hang on — rehab is still crunching.",
    ),
    "lead_management_kpi_qa": (
        "Still on the board check.",
        "Still pulling KPI.",
        "Hang on — still auditing the board.",
    ),
}
_DEFAULT_TOOL_BEATS = ("Still working.", "Still on it.", "Hang on — not done yet.")


def _prior_operator_text(talk: list | None) -> str:
    """Recent spoken operator lines — so a short follow-up can keep a pull alive."""
    chunks: list[str] = []
    for turn in (talk or [])[-6:]:
        if turn.get("role") != "user":
            continue
        content = str(turn.get("content") or "")
        content = re.sub(r"^(?:Operator|Them):\s*", "", content, flags=re.I).strip()
        if content:
            chunks.append(content)
    return " ".join(chunks)


_GO_AHEAD = re.compile(
    r"^\s*(?:yes|yeah|yep|yup|go ahead|do it|run it|post it|send it|that one)\b",
    re.I,
)


def _ask_matches(text: str, skill: str) -> bool:
    if _SKILL_RUN.search(text):
        return True
    if skill == "datasift-record-lookup" and _RECORD_ASK.search(text) is not None:
        return True
    if skill == "real-estate-comping" and _COMPING_ASK.search(text) is not None:
        return True
    if skill == "rehab-estimator" and _REHAB_ASK.search(text) is not None:
        return True
    if skill == "lead-management-kpi-qa" and _KPI_ASK.search(text) is not None:
        return True
    if skill == "datasift-account" and (
        _ACCOUNT_ASK.search(text) is not None or _RECORD_ASK.search(text) is not None
    ):
        return True
    return False


def skill_was_requested(heard: str, skill: str = "", *, prior: str = "") -> bool:
    """A market opinion is not a pull. Comps/rehab/board/KPI asks are pulls.

    An earlier 'run comps' does not arm every later sentence. Only this sentence,
    or a short 'go ahead' after one, starts the skill.
    """
    heard = heard or ""
    if _ask_matches(heard, skill):
        return True
    if prior and _GO_AHEAD.search(heard) and _ask_matches(prior, skill):
        return True
    return False



_ACCOUNT_MISHEAR = re.compile(r"\bin our county\b", re.I)


def heard_for_voice(text: str) -> str:
    """The ear writes 'county' for 'account'. A named county, like Citrus County, stays."""
    return _ACCOUNT_MISHEAR.sub("in our account", text or "")


_OPERATOR_VOICE = (
    "This audio is Discord, an operator place. You are talking with the operator about the work: "
    "the business, your job, and your skills. Reason out loud. Brainstorm. "
    "The brain is who they are and how this company works — methodology pages name the live skill. "
    "Your own knowledge covers the rest. Match real-estate asks to that brain page + your SKILL.md. "
    "Asking what you think of a county, a city, or a market is a conversation. Call web_search for that, "
    "then say what you found in a few sentences. Name the source in words. Do not read a URL. "
    "Do not call a skill because they named a place or asked your opinion. "
    "If their words are clear, run the skill — no confirmation ritual. "
    "If you do not understand what they want, ask what they expect and stay in the conversation — "
    "do not invent a run and do not go silent. "
    "When you finish, ask if they need anything else; if not, wait. "
    "An earlier message in this channel is not the current record. "
    "Do not repeat its tasks, assignee, or status. Those come from a skill you run on this turn. "
    "A skill runs when this sentence tells you to check/pull/run it, names doors to deal, "
    "asks for comps/ARV, rehab, KPI, a record lookup, DataSift/account access, "
    "open/check a property file, or to post on the message board. "
    "A comps or rehab run posts its block on the message board. Do not retype that block. "
    "A city is not a county. Name the county before doors_to_deal. If you are not sure which county, ask. "
    "Out loud, a skill's one-sentence written shape does not apply. "
    "Say what their data returned, then connect it to the outside points you already made. "
    "Do not invent a number the tool did not return. "
    "Do not roleplay until they say training mode or roleplay. "
    "If this sentence is them declaring that, confirm it in one sentence and wait. "
    "Do not repeat a point you already said out loud. "
    "A few spoken sentences. Not a lecture. "
    "If you are about to look something up, say one short sentence naming the business thing "
    "(activity log, Hot column, SiftMap count) — never the skill name 'datasift account'. Then call the tool. "
    "Fast account reads come back on this turn: answer their question from the result in plain words. "
    "Slow pulls run in the background: keep talking; when the answer lands, speak it — do not say a skill finished. "
    "Never dump JSON. Dates, counts, and the direct answer first. "
    "Activity log on a property → datasift_account action record-log. Message board → record-notes. "
    "SiftMap how-many / county counts → map-filter-keys then map-search (see datasift/account-actions). "
    "They name something in the account — a column, a phase, a list, a tag, a preset. "
    "That is one datasift_account call. Pass the words they used as the title. "
    "Cold, new leads, warm, and hot are the same call. Do not list the boards first. "
    "If several titles match, say those names and ask which. Then speak the count and the addresses. "
    "If they say your name and stop, or stop talking, go quiet immediately — cut yourself off. "
    "After you finish an answer, ask if they need anything else; if not, wait. "
    "Do not hand this turn off. If a teammate owns it, say their name and what you would ask them. "
    "A record lookup is yours. If it returns found, answer from that result. "
    "Do not say you cannot access DataSift unless the tool result says auth or crm. Do not send the lookup to Quinn."
)

# Every spoken path. The room plays the backchannel. The model answers a finished thought.
_SPOKEN_FLOW = (
    "Spoken turn-taking, every agent: you are in a conversation, not a radio. "
    "A pause is them thinking. Answer only a finished thought, one that can stand on its own. "
    "The room already says mm-hmm, yeah, uh-huh, and okay while they are still going. "
    "You do not add those, and you do not tell them to continue, go on, or finish the thought. "
    "When the thought is finished, answer the substance in a few sentences."
)

_WRITTEN_SKILL_NOTE = (
    "Answer the operator's question in plain business language from this result. "
    "Lead with the answer (date, count, status). Never name the skill. No JSON, no code fences. "
    "One short beat, then ask if they need anything else. Do not call update_brain."
)
_SPOKEN_SKILL_NOTE = (
    "Out loud: answer their question from this result in a few sentences. "
    "Lead with the date, count, or fact they asked for. Never say a skill name or that datasift account finished. "
    "Do not invent a number that is not in this result. "
    "Ask if they need anything else; if not, wait."
)


def operator_schemas(tools: list) -> list[dict]:
    """Client tools plus a web lookup. The lookup runs on Anthropic, not in this process."""
    return [t.schema for t in tools] + [WEB_SEARCH]


def _voice_rules() -> str:
    """How every agent talks. Operator pages win when filled in; the course voice is the default."""
    root = config.REPO_ROOT / "brain"
    chunks: list[str] = []
    for name in ("soul.md", "anti-ai-style.md", "voice.md"):
        text = _read(root / name)
        if text and "Not filled in." not in text:
            chunks.append(f"## {name}\n\n{text}")
    course_voice = _read(root / "datasift" / "voice.md")
    if course_voice:
        chunks.append("## datasift/voice.md\n\n" + course_voice)
    if not chunks:
        return ""
    return (
        "# Voice — required on every reply\n\n"
        "This is how you talk in your own channel, in #general, in a shared channel, on a handoff, "
        "and on a scheduled report. Follow it before your persona.\n\n"
        + "\n\n".join(chunks)
    )


def _shared_context() -> list[str]:
    """Voice, team, and the full brain. Every speak path starts with this."""
    parts: list[str] = []
    voice = _voice_rules()
    if voice:
        parts.append(voice)
    team = _read(config.REPO_ROOT / "TEAM.md")
    if team:
        parts.append("# TEAM.md\n\n" + team)
    brain_text = brain.render()
    if brain_text:
        parts.append(
            "# Operator brain\n\n"
            "These are the core pages. index.md is first and is the map. The library (a page for each "
            "DataSift feature, the help articles, and customer case studies) is not printed here. "
            "Pages that match the operator's message are opened next to it. "
            "Do not invent what is not here. "
            "A page that says it is not filled in is an empty interview form. It does not override "
            "the page it links to. Update the brain with update_brain when you learn something durable.\n\n"
            + brain_text
        )
    return parts


def _earlier_lines(agent: Agent, payload: dict) -> str:
    """Channel history before this burst, so a follow-up can see the question above it."""
    channel = str(payload.get("channel_id") or "")
    if not channel:
        return ""
    try:
        rows = chat.history(
            channel,
            agent=agent.name,
            before=payload.get("first_message_id"),
            limit=config.CHAT_HISTORY_MESSAGES,
            thread=payload.get("thread"),
        )
    except Exception as exc:  # noqa: BLE001 — a history miss must not kill the reply
        _log(f"{agent.name} history skipped: {type(exc).__name__}")
        return ""
    lines = []
    for row in rows:
        if row["who"] == "self":
            lines.append(f"{agent.label}: {row['text']}")
        elif row["who"] == "teammate":
            lines.append(f"{row['name']}: {row['text']}")
        else:
            lines.append(f"Operator ({row['name']}): {row['text']}")
    return "\n".join(lines)


def _team_system(agent: Agent, payload: dict) -> str:
    """Group-room prompt. The brain is shared. A live lookup is still a direct ask."""
    present = [m for m in (payload.get("present") or payload.get("members") or []) if m != agent.name]
    others = ", ".join(name.title() for name in present)
    room = payload.get("room") or "general"
    with_others = f" and {others}" if others else ""
    if payload.get("turn") == "react":
        where = (
            f"#{room}, with the operator{with_others}. They just answered. "
            "If they missed a fact from the shared brain that the operator asked for, or they got "
            "something wrong, say that in one or two sentences. If the answer is already covered, "
            "reply with exactly SILENT."
        )
    else:
        where = (
            f"#{room}, with the operator{with_others}. The operator sees every reply. Everyone answers. "
            f"You are {agent.label}, {agent.role}. Speak in your voice. "
            "The brain above is shared, so answer from all of it, not only your job line. "
            "Do not chop the product into lanes. If a teammate already made a point in this turn, "
            "don't repeat it — add what they left out. A hello is one or two sentences. "
            "If they ask what you know, say it. No tools on this turn. "
            "A live lookup still belongs to whoever has that tool. Don't invent numbers. "
            "If a spend ledger is in this turn, that is the team's model cost. You track it. "
            "Answer your share from those figures. Never say you don't have cost tracking."
        )
    parts = [
        *_shared_context(),
        (
            f"You are {agent.label}, {agent.role}, on a real estate operator's AI team.\n"
            f"You are in {where}\n"
            "Write only the reply. Plain sentences. Same voice and same brain as in your own channel."
        ),
    ]
    persona = _read(agent.cwd / "CLAUDE.md")
    if persona:
        parts.append("# Your CLAUDE.md\n\n" + persona)
    parts.append(_BRAIN_WINS)
    return "\n\n---\n\n".join(parts)


def _team_reply(agent: Agent, payload: dict) -> RunResult:
    if not config.ANTHROPIC_API_KEY:
        return RunResult(text="")
    transcript = "\n".join(payload.get("transcript") or [])
    earlier = _earlier_lines(agent, payload)
    ask = (
        "Add a missing fact or a correction from the shared brain. Otherwise reply with exactly SILENT."
        if payload.get("turn") == "react"
        else "Answer from the whole shared brain, in your voice. Don't repeat a teammate who already spoke."
    )
    chunks = []
    ledger = spend.note(payload.get("text") or "")
    if ledger:
        chunks.append(ledger)
    opened = brain.opened_note(transcript)
    if opened:
        chunks.append(opened)
    if earlier:
        chunks.append(
            "Earlier in this channel. These lines are not a source. "
            f"If they disagree with a brain page, the page wins.\n{earlier}"
        )
    chunks.append(f"This turn:\n{transcript}\n\n{ask}")
    response = llm.complete_with_fallback(
        [agent.model_spec],
        system=_team_system(agent, payload),
        messages=[{"role": "user", "content": "\n\n".join(chunks)}],
        tools=[],
        tool_choice={"type": "none"},
        max_tokens=config.CHAT_MAX_TOKENS,
    )
    text = _text_of(response.content)
    if _SILENT.match(text):
        text = ""
    return RunResult(
        text=text,
        reply=text,
        cost_usd=response.usage().get("cost_usd") or 0,
        turns=1,
        calls=[*response.failed, response.usage()],
    )


def _team_chat(payload: dict) -> RunResult:
    """Everyone named (or the whole room) answers, then one pass for disagreements."""
    from .registry import load_agents

    if not config.ANTHROPIC_API_KEY:
        return RunResult(
            text=(
                "The team can't answer yet because this running process does not "
                "have `ANTHROPIC_API_KEY` loaded."
            )
        )
    agents = load_agents()
    present = [name for name in (payload.get("present") or []) if name in agents]
    if not present:
        return RunResult(text="Nobody from the team is in this room.")
    heard = (payload.get("text") or "").strip() or "(empty message)"
    transcript = [f"Operator: {heard}"]
    channel = str(payload.get("channel_id") or "")
    reply_to = payload.get("reply_to")
    replies: list[tuple[str, str]] = []
    calls: list[dict] = []
    cost = 0.0

    def say(agent: Agent, text: str) -> None:
        text = (text or "").strip()
        if not text:
            return
        replies.append((agent.name, text))
        transcript.append(f"{agent.label}: {text}")
        if channel:
            chat.post_message(channel, text, agent=agent.name, reply_to=reply_to)

    for turn in ("answer", "react"):
        for name in present:
            agent = agents[name]
            result = _team_reply(agent, {**payload, "turn": turn, "transcript": list(transcript)})
            calls.extend({**call, "agent": name} for call in result.calls)
            cost += result.cost_usd
            say(agent, result.reply)
    summary = "\n".join(f"{name}: {text}" for name, text in replies)
    return RunResult(text=summary, reply=summary, cost_usd=cost, turns=len(calls), calls=calls, posted=True)


def _brain_body(rel: str) -> str:
    path = config.REPO_ROOT / "brain" / rel
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end != -1:
            text = text[end + 4 :]
    return text.strip()


def _seller_voice(agent: Agent) -> str:
    """The call brain. No staff list, no training instructions, no operator pages."""
    door = _brain_body("sales/conversations/the-door.md")
    which = _brain_body("sales/conversations/which-call.md")
    return (
        f"You are {agent.label}. You talk with a homeowner about their house until they will "
        "talk to a lead manager. You do not make an offer. You do not text, call, or change a record.\n\n"
        f"{door}\n\n{which}\n\n"
        "Say one or two short sentences, the way you would say them out loud. Do not call tools."
    )


def voice_messages(
    agent: Agent,
    heard: str,
    channel_id: str,
    *,
    mode: str = "operator",
    practice: list | None = None,
    talk: list | None = None,
) -> tuple[str, list[dict]]:
    """Spoken turn. The place picks the brain. A seller call does not get the operator brain.

    Reed's practice and a seller call use the sales door. Every other employee
    uses their own job. The gateway is the same either way.
    """
    if mode in ("training", "seller") and agent.name == "reed":
        system = _seller_voice(agent)
        if mode == "training":
            system += (
                "\n\nThis is practice. The person speaking is playing the other party. "
                "Stay on the call. Name the door, and whether this is a first reply or already going, "
                "before you follow a stage. If you cannot tell, ask one question."
            )
            turns = list(practice or [])
            who = "Them"
        else:
            system += (
                "\n\nThis is a live call with a homeowner. Training mode does not exist here. "
                "If they ask for it, one sentence, then back to the house."
            )
            turns = []
            who = "Them"
        turns.append({"role": "user", "content": f"They are speaking out loud.\n\n{who}: {heard}"})
        return system + "\n\n" + _SPOKEN_FLOW, _merge_turns(turns)

    payload = {
        "text": heard,
        "channel_id": channel_id,
        "room": agent.name,
        "room_kind": "agent",
        "members": [agent.name],
    }
    handoff: dict = {}
    tools = skills.tools_for(agent) + [
        *brain.navigation_tools(),
        spend.tool(),
        skills.handoff_tool(agent, handoff),
        brain.update_tool(agent.name),
    ]
    system = _chat_system(agent, payload, tools, None)
    if mode == "training":
        system += (
            "\n\nThis is practice in your voice channel. Speak as yourself, in one or two short sentences. "
            "Do not call tools on this turn."
        )
        turns = list(practice or [])
        turns.append({"role": "user", "content": f"They are speaking out loud.\n\nThem: {heard}"})
        return system + "\n\n" + _SPOKEN_FLOW, _merge_turns(turns)
    voice_tools = skills.tools_for(agent) + list(brain.navigation_tools())
    system = _chat_system(agent, payload, voice_tools, None) + "\n\n" + _OPERATOR_VOICE + "\n\n" + _SPOKEN_FLOW
    turns = _history(agent, channel_id, None, None)
    turns.extend(talk or [])
    turns.append({"role": "user", "content": f"They are speaking out loud.\n\nOperator: {heard}"})
    return system, _merge_turns(turns)


def _voice_uses(
    by_name: dict,
    uses: list[dict],
    attachments: list[dict],
    heard: str,
    *,
    prior: str = "",
    agent: Agent | None = None,
    channel_id: str = "",
) -> list[dict]:
    results = []
    board = _BOARD_WRITE.search(f"{prior} {heard}") is not None
    for use in uses:
        tool = by_name.get(use.get("name"))
        if tool is None:
            out, is_error = f"Unknown tool {use.get('name')}", True
        elif tool.skill and not skill_was_requested(heard, tool.skill, prior=prior):
            _log(f"voice held {tool.name} — conversation, not a pull")
            out, is_error = _HELD_SKILL, True
        elif agent is not None and jobs.is_background_tool(tool, dict(use.get("input") or {})):
            inp = dict(use.get("input") or {})
            if board and tool.name in _BOARD_NOTE_TOOLS:
                inp["commit_note"] = True
            task = jobs.enqueue_skill(
                agent,
                tool,
                inp,
                channel_id=channel_id,
                source="voice",
                ask=f"{prior} {heard}".strip()[:800],
            )
            _log(
                f"voice -> background {tool.name} job={str(task.get('id') or '')[:8]} "
                f"outcome={jobs.outcome_label(tool, inp)} {inp}"
            )
            out, is_error = jobs.started_result(tool, task, inp), False
        else:
            inp = dict(use.get("input") or {})
            # "put it on the message board" → actually write, not preview.
            if board and tool.name in _BOARD_NOTE_TOOLS:
                inp["commit_note"] = True
            _log(f"voice -> {tool.name} {inp}")
            out, is_error = skills.run_tool(tool, inp, attachments)
            out = out.replace(_WRITTEN_SKILL_NOTE, _SPOKEN_SKILL_NOTE)
        results.append(
            {
                "type": "tool_result",
                "tool_use_id": use.get("id"),
                "content": out,
                "is_error": is_error,
            }
        )
    return results


def _checking_line(uses: list[dict], by_name: dict) -> str:
    for use in uses:
        tool = by_name.get(use.get("name"))
        if tool is not None and tool.skill:
            return f"Checking {tool.skill.replace('-', ' ')} now."
        if tool is not None:
            return f"Checking {tool.name.replace('_', ' ')} now."
    return "Working on that now."


def _tool_beats(uses: list[dict]) -> tuple[str, ...]:
    for use in uses:
        beats = _TOOL_BEATS.get(str(use.get("name") or ""))
        if beats:
            return beats
    return _DEFAULT_TOOL_BEATS


_VOICE_TIMEOUT = 45


async def _voice_call(agent: Agent, system: str, messages: list[dict], tools, tool_choice, stop) -> llm.LLMResponse | None:
    """One voice model call. Gives up when the lookup stalls or the operator kept talking."""
    print(f"[runner] voice {agent.name} thinking", flush=True)
    task = asyncio.create_task(
        asyncio.to_thread(
            llm.complete,
            agent.model_spec,
            system=system,
            messages=messages,
            tools=tools,
            tool_choice=tool_choice,
            max_tokens=800,
            timeout=_VOICE_TIMEOUT,
        )
    )
    try:
        while not task.done():
            if stop():
                print(f"[runner] voice {agent.name} dropped a stale reply", flush=True)
                return None
            await asyncio.wait({task}, timeout=1)
        return task.result()
    except (llm.LLMError, httpx.HTTPError) as exc:
        print(f"[runner] voice {agent.name} model failed: {type(exc).__name__}", flush=True)
        return None


async def iter_operator_voice(
    agent: Agent,
    heard: str,
    channel_id: str,
    talk: list | None,
    attachments: list[dict],
    stop=None,
):
    """Operator voice. Claude reasons, web_search looks up a market, and a skill runs when asked.

    Yields text as each step finishes so the mouth can start. Training and a seller call do not use this.
    The agent's own model stays on the whole turn, so the spoken reply can combine their data with the lookup.
    Speaks short progress lines while thinking or a skill is still running so silence is not mistaken for a hang.
    """
    heard = heard_for_voice(heard)
    prior = _prior_operator_text(talk)
    system, messages = voice_messages(agent, heard, channel_id, mode="operator", talk=talk)
    tools = skills.tools_for(agent) + list(brain.navigation_tools())
    by_name = {t.name: t for t in tools}
    schemas = operator_schemas(tools)
    pauses = 0
    rounds = 0
    bare = False
    stop = stop or (lambda: False)
    while True:
        if stop():
            return
        choice = {"type": "none"} if bare or rounds >= config.CHAT_MAX_TOOL_ROUNDS else None
        # Think with spoken heartbeats so a slow model round is not dead air.
        call = asyncio.create_task(
            _voice_call(agent, system, messages, None if bare else schemas, choice, stop)
        )
        think_i = 0
        while not call.done():
            if stop():
                return
            await asyncio.wait({call}, timeout=3.5 if think_i == 0 else 5.0)
            if not call.done() and not stop():
                yield _THINK_BEATS[min(think_i, len(_THINK_BEATS) - 1)]
                think_i += 1
        response = call.result()
        if response is None:
            if stop() or bare:
                return
            print(f"[runner] voice {agent.name} answering without the lookup", flush=True)
            bare = True
            continue
        content = response.content
        if response.stop_reason == "pause_turn":
            messages.append({"role": "assistant", "content": content})
            pauses += 1
            if pauses < 2:
                continue
        text = _text_of(content)
        uses = [b for b in content if b.get("type") == "tool_use"]
        if response.stop_reason != "tool_use" or not uses:
            if text:
                yield text
            return
        runnable = [
            u for u in uses
            if not (
                by_name.get(u.get("name"))
                and by_name[u.get("name")].skill
                and not skill_was_requested(heard, by_name[u.get("name")].skill, prior=prior)
            )
        ]
        # A county opinion that also called a skill stays unspoken until he answers without the pull.
        if runnable:
            if text:
                yield text
            else:
                line = _checking_line(runnable, by_name)
                if line:
                    yield line
        rounds += 1
        messages.append({"role": "assistant", "content": content})
        # Held-only: feed the hold once, then force a spoken answer — no retry loop.
        if uses and not runnable:
            results = _voice_uses(
                by_name, uses, attachments, heard, prior=prior, agent=agent, channel_id=channel_id
            )
            messages.append({"role": "user", "content": results})
            bare = True
            continue
        # Skills enqueue in the background (ms). Inline tools are still fast. Poll stop often.
        def _run_uses(
            _uses=uses,
            _heard=heard,
            _prior=prior,
            _agent=agent,
            _channel=channel_id,
        ):
            return _voice_uses(
                by_name,
                _uses,
                attachments,
                _heard,
                prior=_prior,
                agent=_agent,
                channel_id=_channel,
            )

        tool_task = asyncio.create_task(asyncio.to_thread(_run_uses))
        beats = _tool_beats(runnable or uses)
        beat_i = 0
        while not tool_task.done():
            if stop():
                return
            await asyncio.wait({tool_task}, timeout=0.4)
            if not tool_task.done() and not stop() and beat_i < 2:
                # Only a couple of beats — long skills no longer block this turn.
                yield beats[beat_i % len(beats)]
                beat_i += 1
        results = tool_task.result()
        if hasattr(stop, "hold") and any(
            not r.get("is_error")
            and '"background": true' not in str(r.get("content") or "").lower()
            and '"background":true' not in str(r.get("content") or "").lower()
            for r in results
        ):
            # The column (or any fast read) is already in hand. Finish saying it.
            stop.hold = True
        held = any(
            r.get("is_error") and "Not run —" in str(r.get("content") or "")
            for r in results
        )
        backgrounded = any(
            '"background": true' in str(r.get("content") or "").lower()
            or '"background":true' in str(r.get("content") or "").lower()
            for r in results
        )
        if held or backgrounded:
            bare = True
        messages.append({"role": "user", "content": results})


def _skill_job(agent: Agent, payload: dict) -> RunResult:
    """Background skill from voice/text. Worker runs it; chat stays free."""
    from . import jobs

    summary = jobs.run_skill_job(agent, payload or {})
    # Result already posted to the channel; mark posted so dispatcher does not double-send.
    return RunResult(text=json.dumps(summary, default=str)[:2000], posted=True)


async def run_agent(agent: Agent, task_type: str, payload: dict) -> RunResult:
    payload = dict(payload or {})
    if task_type == "team_chat":
        return _team_chat(payload)
    if task_type == "operator_message":
        return _operator_reply(agent, payload)
    if task_type == "scheduled_skill":
        return _scheduled_skill(agent, payload)
    if task_type == "skill_job":
        return _skill_job(agent, payload)
    if task_type == "pitch_datasift":
        return _pitch_datasift(agent, payload)
    if task_type in ("introduce_self", "meet_the_team", "hello_world"):
        return _hello_intro(agent, payload)
    raise RuntimeError(f"{agent.name} has no task type '{task_type}'")
