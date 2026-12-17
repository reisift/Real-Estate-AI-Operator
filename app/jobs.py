"""Background skill jobs — conversation stays open while a slow skill runs.

Fast account reads stay on the turn (see `_FAST_ACCOUNT_ACTIONS`). Slow or
expensive pulls enqueue `skill_job` on the bus. The worker runs the tool,
posts a **human** answer to Discord/Slack, and leaves a voice nudge with that
same answer — never the skill name or raw JSON.
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
from typing import Any

from . import bus, chat, skills, state
from .registry import Agent

# Tools that must stay on the turn (fast, conversational). Everything with a
# skill folder goes to the background — except fast datasift_account reads.
_INLINE = frozenset({
    "hand_off",
    "update_brain",
    "brain_search",
    "brain_list",
    "brain_read",
    "spend",
})

# Probe/check actions: run on the turn so voice/text get an answer immediately.
_FAST_ACCOUNT_ACTIONS = frozenset({
    "me",
    "usage",
    "usage-history",
    "activity",
    "calls",
    "siftline",
    "lists",
    "system-lists",
    "list-folders",
    "tags",
    "tag-folders",
    "phone-tags",
    "phone-tag-count",
    "statuses",
    "filter-folders",
    "filter-presets",
    "filter-preset",
    "preset-count",
    "check-filter",
    "record-count",
    "find-record",
    "record",
    "record-notes",
    "record-log",
    "record-fields",
    "record-cards",
    "record-tasks",
    "record-documents",
    "column-cards",
    "card-history",
    "tasks",
    "task",
    "task-records",
    "task-presets",
    "custom-fields",
    "custom-field-groups",
    "owner",
    "owner-current",
    "deals",
    "map-filters",
    "map-filter",
    "map-filter-keys",
    "map-find",
    "map-autocomplete",
    "map-search",
    "api-search",
})

# Operator-facing names — never "datasift account".
_OUTCOME = {
    "record-log": "the activity log",
    "record-notes": "the message board",
    "record": "the property record",
    "find-record": "that address in the account",
    "record-fields": "custom fields on the record",
    "record-cards": "which boards this record is on",
    "record-tasks": "tasks on the record",
    "record-documents": "documents on the record",
    "column-cards": "that SiftLine column",
    "card-history": "when the card moved",
    "siftline": "SiftLine boards",
    "record-count": "the record count",
    "preset-count": "how many records are in that preset",
    "preset-counts": "preset counts",
    "preset-records": "records in that preset",
    "lists": "lists",
    "tags": "tags",
    "map-search": "the SiftMap search",
    "map-filter-search": "that saved SiftMap filter",
    "map-find": "that address on SiftMap",
    "map-detail": "full SiftMap details",
    "map-filter-keys": "SiftMap filter keys",
    "skip-trace": "skip tracing",
    "activity": "account activity",
    "usage": "usage and credits",
    "add-note": "posting to the message board",
    "add-card": "adding the card to SiftLine",
    "move-card": "moving the card",
    "real_estate_comping": "comps",
    "rehab_estimator": "the rehab estimate",
}

# Long pulls. One "checking…" line, then the answer. No 12s Discord tick.
_QUIET = frozenset({"real_estate_comping", "rehab_estimator"})

_PULSE_SECS = 12.0
_DEDUPE_SECS = 45.0
_QUIET_DEDUPE_SECS = 180.0
_POST_AGAIN_SECS = 600.0
_NUDGE_CHARS = 700


def outcome_label(tool: skills.Tool | None, args: dict | None = None) -> str:
    """Business phrasing for what we are doing — not the skill folder name."""
    args = args or {}
    if tool and tool.name == "datasift_account":
        action = str(args.get("action") or "").strip()
        if action in _OUTCOME:
            return _OUTCOME[action]
        if action:
            return action.replace("-", " ")
        return "that account lookup"
    if tool and tool.name in _OUTCOME:
        return _OUTCOME[tool.name]
    if tool and tool.skill:
        return tool.skill.replace("-", " ").replace("_", " ")
    if tool:
        return tool.name.replace("_", " ")
    return "that pull"


def is_background_tool(tool: skills.Tool | None, args: dict | None = None) -> bool:
    """True when this tool should not block chat/voice."""
    if tool is None:
        return False
    if tool.name in _INLINE or not tool.skill:
        return False
    if tool.name == "datasift_account":
        action = str((args or {}).get("action") or "").strip()
        if action in _FAST_ACCOUNT_ACTIONS:
            return False
        # Writes with commit, skip-trace, big map pulls, bulk lists → background.
        return True
    return True


def _args_key(agent_name: str, tool_name: str, args: dict) -> str:
    raw = json.dumps(
        {"agent": agent_name, "tool": tool_name, "args": args or {}},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def mute_posts(agent_name: str, seconds: float = 90.0) -> None:
    """Stop already-running skills from dumping another block after the operator says stop."""
    state.put(f"skill_post_mute:{agent_name}", {"until": time.time() + seconds})


def posts_muted(agent_name: str) -> bool:
    raw = state.get(f"skill_post_mute:{agent_name}")
    return isinstance(raw, dict) and time.time() < float(raw.get("until") or 0)


def enqueue_skill(
    agent: Agent,
    tool: skills.Tool,
    args: dict,
    *,
    channel_id: str,
    reply_to: str | None = None,
    source: str = "voice",
    ask: str = "",
) -> dict:
    """Queue a skill on the worker. Returns the bus task row (has id).

    Same agent+tool+args within ~45s reuses the open job so a cut/retry does not
    spam duplicate pulls.
    """
    if posts_muted(agent.name):
        print(f"[jobs] muted {tool.name} for {agent.name}", flush=True)
        return {"id": "", "muted": True}
    args = dict(args or {})
    window = _QUIET_DEDUPE_SECS if tool.name in _QUIET else _DEDUPE_SECS
    dedupe = f"skill_job_dedupe:{agent.name}:{_args_key(agent.name, tool.name, args)}"
    prior = state.get(dedupe)
    if isinstance(prior, dict):
        age = time.time() - float(prior.get("ts") or 0)
        job_id = str(prior.get("id") or "")
        if job_id and age < window:
            print(
                f"[jobs] dedupe {tool.name} for {agent.name} → existing {job_id[:8]} ({age:.0f}s old)",
                flush=True,
            )
            return {"id": job_id, "deduped": True}
    task = bus.enqueue(
        target_agent=agent.name,
        task_type="skill_job",
        payload={
            "tool": tool.name,
            "skill": tool.skill,
            "args": args,
            "ask": (ask or "")[:800],
            "channel_id": channel_id,
            "reply_to": reply_to or "",
            "source": source,
        },
        source=source,
        slack_channel=channel_id or None,
        slack_thread=reply_to or None,
        priority=50,
    )
    job_id = str(task.get("id") or "")
    state.put(dedupe, {"id": job_id, "ts": time.time()})
    return task


def started_result(tool: skills.Tool, task: dict, args: dict | None = None) -> str:
    """Tool-result JSON the model sees so it can keep talking without waiting."""
    label = outcome_label(tool, args)
    job_id = str(task.get("id") or "")
    reused = bool(task.get("deduped"))
    return json.dumps(
        {
            "ok": True,
            "background": True,
            "job_id": job_id,
            "deduped": reused,
            "outcome": label,
            "message": (
                f"Already pulling {label} (job {job_id[:8]}). "
                if reused
                else f"Started pulling {label} (job {job_id[:8]}). "
            )
            + (
                "Tell the operator what you are checking in plain words — never the skill name. "
                "Keep talking. Do not start the same pull again. "
                "You will get the answer back in chat and as a spoken update; then answer their question."
            ),
        },
        default=str,
    )


def _nudge(agent_name: str, text: str) -> None:
    """Gateway picks this up and speaks it when the agent is idle in voice."""
    state.put(
        f"voice_nudge:{agent_name}",
        {"text": (text or "").strip()[:_NUDGE_CHARS], "ts": time.time()},
    )


def take_nudge(agent_name: str) -> str:
    """Pop one pending spoken update, or empty."""
    key = f"voice_nudge:{agent_name}"
    raw = state.get(key)
    if not isinstance(raw, dict):
        return ""
    text = str(raw.get("text") or "").strip()
    state.put(key, {})
    return text


def _summarize(
    agent: Agent,
    *,
    ask: str,
    label: str,
    raw: str,
    is_error: bool,
) -> str:
    """Turn tool JSON into a short business answer for text + voice."""
    from . import llm

    ask = (ask or "").strip() or f"What did we learn from {label}?"
    clipped = raw if len(raw) <= 6000 else raw[:6000] + " …[truncated]"
    system = (
        f"You are {agent.label}, talking to the real-estate operator. "
        "Answer in plain business language. Lead with the answer to their question. "
        "No JSON, no code fences, no skill or tool names (never say datasift account). "
        "2–6 short sentences. If the data is missing or errored, say that plainly. "
        "Dates and counts matter — include them when present."
    )
    user = (
        f"They asked:\n{ask}\n\n"
        f"You looked up: {label}\n"
        f"{'The lookup failed.' if is_error else 'Here is what came back:'}\n{clipped}"
    )
    try:
        specs = [agent.model_spec]
        response = llm.complete_with_fallback(
            specs,
            system=system,
            messages=[{"role": "user", "content": user}],
            max_tokens=400,
            timeout=45,
        )
        text = "\n".join(
            b.get("text") or "" for b in response.content if b.get("type") == "text"
        ).strip()
        if text:
            return text
    except Exception as exc:  # noqa: BLE001 — never leave them with raw JSON
        print(f"[jobs] summarize failed: {type(exc).__name__}: {exc}", flush=True)
    if is_error:
        return f"I hit a snag checking {label}. {clipped[:280]}"
    return f"Got {label} back — check the details I posted. {clipped[:200]}"


def run_skill_job(agent: Agent, payload: dict) -> dict[str, Any]:
    """Worker entry: run the tool, post a human answer, nudge voice."""
    from . import privacy

    tool_name = str(payload.get("tool") or "")
    skill = str(payload.get("skill") or "")
    args = dict(payload.get("args") or {})
    ask = str(payload.get("ask") or "")
    channel = str(payload.get("channel_id") or "")
    reply_to = str(payload.get("reply_to") or "") or None
    tools = {t.name: t for t in skills.tools_for(agent)}
    tool = tools.get(tool_name)
    if tool is None:
        msg = f"{agent.label}: I couldn't run that lookup — tool missing."
        if channel:
            chat.post_message(channel, msg, agent=agent.name, reply_to=reply_to)
        return {"ok": False, "error": msg}

    label = outcome_label(tool, args)
    if channel:
        chat.post_message(
            channel,
            f"{agent.label}: checking **{label}** — I'll answer here when it's ready.",
            agent=agent.name,
            reply_to=reply_to,
        )
    _nudge(agent.name, f"Checking {label}. Hang on a second.")

    stop = threading.Event()
    if tool_name not in _QUIET:
        def pulse() -> None:
            n = 0
            while not stop.wait(_PULSE_SECS):
                n += 1
                line = f"{agent.label}: still on **{label}**… ({n * int(_PULSE_SECS)}s)"
                if channel:
                    chat.post_message(channel, line, agent=agent.name)
                if n in (1, 3, 6):
                    _nudge(agent.name, f"Still working on {label}.")

        thread = threading.Thread(target=pulse, name=f"pulse-{tool_name}", daemon=True)
        thread.start()
    attachments: list[dict] = []
    try:
        out, is_error = skills.run_tool(tool, args, attachments)
    finally:
        stop.set()

    answer = _summarize(agent, ask=ask, label=label, raw=out, is_error=is_error)
    answer = privacy.mask_phones(answer)
    if posts_muted(agent.name):
        print(f"[jobs] drop post {tool_name} for {agent.name} — operator said stop", flush=True)
        return {
            "ok": not is_error,
            "tool": tool_name,
            "skill": skill,
            "outcome": label,
            "answer": answer,
            "error": is_error,
            "muted": True,
        }
    posted_key = f"skill_posted:{agent.name}:{tool_name}:{_args_key(agent.name, tool_name, args)}"
    already = state.get(posted_key)
    repeat = (
        isinstance(already, dict)
        and time.time() - float(already.get("ts") or 0) < _POST_AGAIN_SECS
        and tool_name in _QUIET
    )
    if channel and repeat:
        chat.post_message(
            channel,
            f"{agent.label}: that's already on the message board.",
            agent=agent.name,
            reply_to=reply_to,
        )
        return {
            "ok": not is_error,
            "tool": tool_name,
            "skill": skill,
            "outcome": label,
            "answer": answer,
            "error": is_error,
            "repeat": True,
        }
    if channel:
        chat.post_message(channel, f"{agent.label}: {answer}"[:1900], agent=agent.name, reply_to=reply_to)
        for item in attachments:
            text = item.get("text")
            if text:
                remaining = privacy.mask_phones(text)
                while remaining:
                    chat.post_message(channel, remaining[:1900], agent=agent.name)
                    remaining = remaining[1900:]
            file = item.get("file") or {}
            if file.get("content"):
                chat.post_files(channel, [file], agent=agent.name)
        if tool_name in _QUIET and not is_error:
            state.put(posted_key, {"ts": time.time()})
    _nudge(agent.name, answer if not is_error else f"Hit a snag on {label}. {answer}"[:_NUDGE_CHARS])
    return {
        "ok": not is_error,
        "tool": tool_name,
        "skill": skill,
        "outcome": label,
        "answer": answer,
        "error": is_error,
    }
