"""Scheduled skills: each agent lists them in agent.yaml.

  schedules:
    - skill: lead-management-kpi-qa
      at: "08:54"                    # 24h clock in `timezone`
      timezone: America/New_York     # default America/New_York
      days: [mon, tue, wed, thu, fri, sat, sun]   # default every day
      channel: roma                  # channel name or id to post in (Discord or Slack)
      inputs: {}                     # the tool's inputs; required ones must be here
      id: morning-kpi                # optional; needed only to tell two runs of one skill apart
      active: true                   # false keeps the schedule written down but off

The dispatcher calls tick() in its loop. A run fires once per day per schedule (claimed in
kv_state, so several workers never double-post, even across a restart), within CATCHUP after
its time if the worker was down. Only valid schedules of active skills fire: installed, assigned,
routed (reference/models.md), with an adapter. `python scripts/check.py` lists what's invalid.

A run spends nothing and changes nothing in the account (app/runner.py holds it to that). Before it
starts, the worker compares it with agent.yaml as it is then: a removed or paused schedule doesn't
run, and one that was edited goes back once so the current version runs instead.
"""
from __future__ import annotations

import hashlib
import json
import re
import sys
import uuid
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from . import bus, chat, rate_queue, skills
from .registry import Agent, load_agents

DEFAULT_TZ = "America/New_York"
CATCHUP = timedelta(hours=2)
TICK_SECONDS = 20
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")

_last_tick = 0.0
_warned: set[str] = set()


def _log(msg: str) -> None:
    print(f"[scheduler] {msg}", file=sys.stderr, flush=True)


def _warn_once(key: str, msg: str) -> None:
    if key not in _warned:
        _warned.add(key)
        _log(msg)


def _days(schedule: dict) -> set[str]:
    days = schedule.get("days") or list(_DAYS)
    if isinstance(days, str):
        days = list(_DAYS) if days.lower() in ("daily", "every day") else [d.strip() for d in days.split(",")]
    return {str(d).lower()[:3] for d in days}


# A schedule reads and reports. It can't approve a write, a post or paid usage for itself.
_NO_GRANTS = {"commit", "confirm", "commit_map", "commit_note", "post_note", "post", "spend_usage",
              "approvals", "detail_opens_per_pull"}
# What every scheduled run is held to, whatever its tool does by default.
NO_SPEND = {"refused": True, "cap": 0, "reason": "a schedule can't approve paid property usage"}
READ_ONLY = "a schedule only reads and reports"
_FIELDS = {"skill", "at", "timezone", "days", "channel", "inputs", "id", "active", "tool"}


def schedule_id(agent: Agent, schedule: dict) -> str:
    """Stable across restarts and edits to other fields. A skill scheduled once keeps the key
    existing installs already claimed; a second run of the same skill is told apart by its time."""
    if schedule.get("id"):
        return str(schedule["id"])
    skill = str(schedule.get("skill") or "")
    if sum(1 for s in agent.schedules if isinstance(s, dict) and s.get("skill") == skill) <= 1:
        return skill
    return f"{skill}@{schedule.get('at') or '09:00'}"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _digest(agent: Agent, schedule: dict, channel_id: str) -> str:
    """What a queued run was told to do: its skill, inputs, time and where it posts."""
    material = [schedule_id(agent, schedule), schedule.get("skill"), schedule.get("tool") or "",
                schedule.get("inputs") or {}, str(schedule.get("at") or "09:00"),
                str(schedule.get("timezone") or DEFAULT_TZ), sorted(_days(schedule)), str(channel_id or "")]
    return hashlib.sha256(json.dumps(material, sort_keys=True, default=str).encode()).hexdigest()[:16]


def _claim(value) -> dict | None:
    value = json.loads(value) if isinstance(value, str) else value
    return value if isinstance(value, dict) else None


def superseded(agent: Agent | None, payload: dict) -> str:
    """Why a queued run no longer matches agent.yaml: "removed", "paused", "changed" or "replaced".
    Empty when it still does. `agent` is the agent as it is now, None when it's gone."""
    from . import state

    if agent is None:
        return "removed"
    if payload.get("claim"):
        claim = _claim(state.get(payload["claim"]))
        if claim and claim.get("run") and claim["run"] != payload.get("run"):
            return "replaced"  # a newer run already took this one's place
    if not payload.get("adhoc"):
        schedule = next((s for s in agent.schedules if isinstance(s, dict)
                         and schedule_id(agent, s) == payload.get("schedule_id")), None)
        if schedule is None:
            return "removed"
        if schedule.get("active") is False:
            return "paused"
        if payload.get("schedule_digest") and payload["schedule_digest"] != _digest(
                agent, schedule, resolve_channel(agent, schedule) or ""):
            return "changed"
    if payload.get("skill_revision") and payload["skill_revision"] != skills.revision(agent, payload.get("skill") or ""):
        return "changed"
    return ""


def step_aside(agent: Agent, payload: dict) -> str:
    """A queued run that changed: give the day back once so tick() queues the current version.
    Returns what to post, empty when the current version is about to run."""
    key, reopened = payload.get("claim") or "", False
    if key:
        with bus.transaction(f"kv:{key}") as tx:
            claim = _claim(tx.get(key, lock=True))
            if claim and claim.get("run") == payload.get("run") and not claim.get("reopened"):
                tx.put(key, {**claim, "reopen": True})
                reopened = True
    now = _now()
    if reopened and any(isinstance(s, dict) and due_key(agent, s, now) == key for s in agent.schedules):
        return ""
    return (f"{agent.label}: the `{payload.get('skill')}` run didn't run, because the schedule or the skill changed "
            "while it was waiting. It runs as it is now the next time it's due.")


def _tool(agent: Agent, schedule: dict):
    named = schedule.get("tool")
    return next((t for t in skills.tools_for(agent) if t.skill == schedule.get("skill")
                 and (not named or t.name == named)), None)


def problems(agent: Agent, *, routed: bool = True) -> list[str]:
    """Everything wrong with this agent's schedules, in words. Empty when each can fire."""
    out: list[str] = []
    seen: dict[str, int] = {}
    for n, schedule in enumerate(agent.schedules, 1):
        where = f"{agent.name} schedule {n}"
        if not isinstance(schedule, dict):
            out.append(f"{where}: must be a mapping")
            continue
        skill = schedule.get("skill")
        where = f"{agent.name}/{skill or '?'} schedule {n}"
        if not skill:
            out.append(f"{where}: no skill")
            continue
        if extra := set(schedule) - _FIELDS:
            out.append(f"{where}: unknown field(s) {', '.join(sorted(extra))}")
        if "active" in schedule and not isinstance(schedule["active"], bool):
            out.append(f"{where}: active must be true or false")
        if not agent.assigned(skill):
            if skill not in agent.installed_skills():
                out.append(f"{where}: {agent.label} doesn't hold {skill}. Install it, or take the schedule out")
            elif schedule.get("active") is not False:
                out.append(f"{where}: {agent.label} doesn't hold {skill} right now: it's switched off under "
                           "assignments. Set active: false on the schedule too, or switch the skill back on")
            continue
        sid = schedule_id(agent, schedule)
        if sid in seen:
            out.append(f"{where}: same identity as schedule {seen[sid]} ({sid}); give one an id or another time")
        seen.setdefault(sid, n)
        if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", str(schedule.get("at") or "09:00")):
            out.append(f"{where}: at must be HH:MM on a 24-hour clock")
        try:
            ZoneInfo(str(schedule.get("timezone") or DEFAULT_TZ))
        except (ZoneInfoNotFoundError, ValueError):
            out.append(f"{where}: unknown timezone {schedule.get('timezone')}")
        if bad := _days(schedule) - set(_DAYS):
            out.append(f"{where}: unknown day(s) {', '.join(sorted(bad))}")
        if "channel" in schedule and not str(schedule.get("channel") or "").strip("# "):
            out.append(f"{where}: channel is empty")
        inputs = schedule.get("inputs", {})
        if not isinstance(inputs, dict):
            out.append(f"{where}: inputs must be a mapping")
            continue
        if granted := _NO_GRANTS & set(inputs):
            out.append(f"{where}: a schedule can't grant {', '.join(sorted(granted))}")
        if not routed:
            continue
        tool = _tool(agent, schedule)
        if tool is None:
            out.append(f"{where}: no active tool" + (f" named {schedule['tool']}" if schedule.get("tool") else "")
                       + " (installed, assigned, routed, with an adapter)")
            continue
        spec = tool.schema.get("input_schema") or {}
        if missing := [f for f in spec.get("required", []) if inputs.get(f) in (None, "")]:
            out.append(f"{where}: {tool.name} needs {', '.join(missing)} in inputs")
        open_ended = spec.get("additionalProperties") is True
        if not open_ended and (unknown := set(inputs) - set(spec.get("properties") or {}) - _NO_GRANTS):
            out.append(f"{where}: {tool.name} has no input(s) {', '.join(sorted(unknown))}")
    return out


def resolve_channel(agent: Agent, schedule: dict) -> str | None:
    channel = str(schedule.get("channel") or agent.channel or agent.name).lstrip("#")
    if chat.is_channel_id(channel):
        return channel
    return chat.channel_id_for(channel, agent=agent.name)


def enqueue(
    agent: Agent, schedule: dict, *, reason: str, tx=None, channel_id: str | None = None,
    claim: str = "", run: str = "",
) -> dict | None:
    channel_id = channel_id or resolve_channel(agent, schedule)
    if not channel_id:
        _log(f"{agent.name}/{schedule['skill']}: can't find {chat.name()} channel '{schedule.get('channel')}'")
        return None
    payload = {
        "skill": schedule["skill"],
        "tool": schedule.get("tool") or "",
        "inputs": dict(schedule.get("inputs") or {}),
        "schedule_id": schedule_id(agent, schedule),
        "schedule_digest": _digest(agent, schedule, channel_id),
        "skill_revision": skills.revision(agent, schedule["skill"]),
        "claim": claim,
        "run": run,
        "adhoc": schedule not in agent.schedules,
        "room": agent.name,
        "room_kind": "agent",
        "members": [agent.name],
        "channel_id": channel_id,
        "reason": reason,
    }
    if tx is not None:
        task = tx.insert(
            target_agent=agent.name,
            task_type="scheduled_skill",
            payload=payload,
            source="scheduler",
            slack_channel=channel_id,
        )
    else:
        task = bus.enqueue(
            target_agent=agent.name,
            task_type="scheduled_skill",
            payload=payload,
            source="scheduler",
            slack_channel=channel_id,
        )
    _log(f"enqueued {agent.name}/{schedule['skill']} ({reason}) task={task['id']}")
    return task


def due_key(agent: Agent, schedule: dict, now: datetime) -> str | None:
    """The run key if this schedule should fire at `now`, else None."""
    tz = ZoneInfo(schedule.get("timezone") or DEFAULT_TZ)
    local = now.astimezone(tz)
    if _DAYS[local.weekday()] not in _days(schedule):
        return None
    hour, minute = (int(x) for x in str(schedule.get("at") or "09:00").split(":"))
    fire_at = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if not (fire_at <= local < fire_at + CATCHUP):
        return None
    return f"schedule:{agent.name}:{schedule_id(agent, schedule)}:{local.date().isoformat()}"


def tick(now: datetime | None = None, *, force: bool = False) -> list[dict]:
    """Enqueue every schedule that's due. Cheap to call often; real work runs every TICK_SECONDS."""
    global _last_tick
    import time

    if not force and time.monotonic() - _last_tick < TICK_SECONDS:
        return []
    _last_tick = time.monotonic()
    now = now or _now()
    fired = []
    for agent in load_agents().values():
        invalid = problems(agent)
        for n, schedule in enumerate(agent.schedules, 1):
            skill = schedule.get("skill") if isinstance(schedule, dict) else None
            if not skill or schedule.get("active") is False:
                continue
            if skill not in skills.active_skills(agent):
                _warn_once(f"{agent.name}:{skill}", f"{agent.name}/{skill} is scheduled but not active (installed + routed)")
                continue
            mine = [p for p in invalid if p.startswith(f"{agent.name}/{skill} schedule {n}:")]
            if mine:
                _warn_once(f"{agent.name}:{skill}:{n}:invalid", "; ".join(mine))
                continue
            key = due_key(agent, schedule, now)
            if not key:
                continue
            channel_id = resolve_channel(agent, schedule)
            if not channel_id:
                _log(f"{agent.name}/{skill}: can't find {chat.name()} channel '{schedule.get('channel')}'")
                continue
            with bus.transaction(f"kv:{key}") as tx:
                held = tx.get(key, lock=True)
                again = bool((_claim(held) or {}).get("reopen"))
                if held is not None and not again:
                    continue
                run = uuid.uuid4().hex[:12]
                task = enqueue(agent, schedule, reason="scheduled", tx=tx, channel_id=channel_id, claim=key, run=run)
                if task:
                    tx.put(key, {"at": now.isoformat(), "run": run, **({"reopened": True} if again else {})})
                    fired.append(task)
    fired.extend(rate_queue.drain(now))
    rate_queue.hourly_update(now)
    return fired


def run_now(agent_name: str, skill: str) -> dict | None:
    """Fire a schedule immediately (tests / 'force push'). Doesn't touch the daily claim.
    `skill` may be a schedule id, for a skill that runs more than once a day."""
    agent = load_agents()[agent_name]
    schedule = next((s for s in agent.schedules if schedule_id(agent, s) == skill), None) or next(
        (s for s in agent.schedules if s.get("skill") == skill), {"skill": skill})
    return enqueue(agent, schedule, reason="manual")
