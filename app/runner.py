"""Run an agent task.

  operator_message  Discord chat → agent model (Anthropic), then the skill's model after a skill runs
  introduce_self    Hello World intro, deterministic, then hand the mic to next_teammate
"""
from __future__ import annotations

import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import config, discord_api, llm, skills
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


# ── Discord chat ──────────────────────────────────────────────────────────────

def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _chat_system(agent: Agent, room: str, tools: list[skills.Tool], handed_off_by: str | None) -> str:
    if room == "general":
        where = "#general, the shared room. You were the one addressed, so answer as yourself only."
    elif room == agent.name:
        where = f"#{agent.name}, your own channel. The operator is talking only to you."
    else:
        where = f"#{room}, {room.title()}'s channel."
    if handed_off_by:
        where += (
            f" {handed_off_by.title()} handed you this request. Answer the operator directly. "
            f"Don't hand it back to {handed_off_by.title()}."
        )

    skill_tools = [t.name for t in tools if t.name != "hand_off"]
    if skill_tools:
        tool_line = "Your skill tools: " + ", ".join(skill_tools) + ". Use them instead of guessing."
    else:
        tool_line = "You have no skill tools. Never claim to have looked anything up."
    tool_line += (
        " If the request needs a teammate's skill, call hand_off with that teammate and the full "
        "request instead of telling the operator to go elsewhere."
    )

    parts = [
        f"You are {agent.label}, {agent.role}, on a real estate operator's AI team.\n"
        f"Your job: {agent.job_for_operator.strip()}\n"
        f"You are in {where}\n"
        "This is a live Discord conversation. Earlier messages show the operator as "
        "'Operator (<name>):' and teammates as '<Name> (teammate):'.\n"
        f"{tool_line}\n"
        "Keep replies under 1500 characters. Plain sentences, no tables.",
    ]
    team = _read(config.REPO_ROOT / "TEAM.md")
    if team:
        parts.append("# TEAM.md\n\n" + team)
    persona = _read(agent.cwd / "CLAUDE.md")
    if persona:
        parts.append("# Your CLAUDE.md\n\n" + persona)
    for name, doc in skills.skill_docs(agent):
        parts.append(f"# Skill: {name} (SKILL.md)\n\n{doc.strip()}")
    return "\n\n---\n\n".join(parts)


def _author_name(author: dict) -> str:
    return author.get("global_name") or author.get("username") or "someone"


def _history(agent: Agent, channel_id: str, before: str | None) -> list[dict]:
    """Recent channel messages as Anthropic turns: this bot = assistant, everyone else = user."""
    raw = discord_api.recent_messages(
        channel_id, agent=agent.name, before=before, limit=config.DISCORD_HISTORY_MESSAGES
    )
    if not raw:
        return []
    me = discord_api.bot_user_id(agent.name)
    turns: list[dict] = []
    for m in raw:
        content = (m.get("content") or "").strip()
        if not content:
            continue
        author = m.get("author") or {}
        if me and str(author.get("id")) == me:
            turns.append({"role": "assistant", "content": content})
        elif author.get("bot"):
            turns.append({"role": "user", "content": f"{_author_name(author)} (teammate): {content}"})
        else:
            turns.append({"role": "user", "content": f"Operator ({_author_name(author)}): {content}"})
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
    room = payload.get("room") or "channel"
    channel_id = payload.get("channel_id") or ""
    handed_off_by = payload.get("handed_off_by")
    handoff: dict = {}
    tools = skills.tools_for(agent) + [skills.handoff_tool(agent, handoff)]
    by_name = {t.name: t for t in tools}

    turns = _history(agent, channel_id, payload.get("first_message_id"))
    if handed_off_by:
        turns.append(
            {"role": "user", "content": f"{handed_off_by.title()} (teammate) handed you this from the operator: {heard}"}
        )
    else:
        turns.append({"role": "user", "content": f"Operator: {heard}"})
    messages: list[dict] = _merge_turns(turns)

    system = _chat_system(agent, room, tools, handed_off_by)
    schemas = [t.schema for t in tools]
    models = [agent.model_spec]
    calls: list[dict] = []
    attachments: list[dict] = []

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
                            "room": room,
                            "channel_id": channel_id,
                            "first_message_id": payload.get("first_message_id"),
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
            else:
                _log(f"{agent.name} -> {tool.name} {use.get('input')}")
                out, is_error = skills.run_tool(tool, use.get("input") or {}, attachments)
                if tool.name != "hand_off":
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
    """A schedule fired (app/scheduler.py). Run the skill's tool directly, no routing call, then the
    skill's model writes the agent's summary of the result. Attachments post verbatim below it."""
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

    all_tools = tools + [skills.handoff_tool(agent, {})]
    messages = [
        {"role": "user", "content": f"Scheduled run: run your {skill} skill now and give the operator your summary."},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "scheduled_1", "name": tool.name, "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "scheduled_1", "content": out}]},
    ]
    response = llm.complete_with_fallback(
        skill_models or skills.skill_models(agent, skill),
        system=_chat_system(agent, payload.get("room") or agent.name, all_tools, None),
        messages=messages,
        tools=[t.schema for t in all_tools],
        tool_choice={"type": "none"},
        max_tokens=config.CHAT_MAX_TOKENS,
    )
    calls = [*response.failed, response.usage()]
    reply = _text_of(response.content)
    full, files = _with_attachments(reply, attachments)
    return RunResult(
        text=full,
        reply=reply,
        files=files,
        cost_usd=sum(c["cost_usd"] for c in calls),
        turns=len(calls),
        calls=calls,
    )


async def run_agent(agent: Agent, task_type: str, payload: dict) -> RunResult:
    payload = dict(payload or {})
    if task_type == "operator_message":
        return _operator_reply(agent, payload)
    if task_type == "scheduled_skill":
        return _scheduled_skill(agent, payload)
    if task_type in ("introduce_self", "meet_the_team", "hello_world"):
        return _hello_intro(agent, payload)
    raise RuntimeError(f"{agent.name} has no task type '{task_type}'")
