"""Scheduled skills: each agent lists them in agent.yaml.

  schedules:
    - skill: lead-management-kpi-qa
      at: "08:54"                    # 24h clock in `timezone`
      timezone: America/New_York     # default America/New_York
      days: [mon, tue, wed, thu, fri, sat, sun]   # default every day
      channel: roma                  # channel name or id to post in (Discord or Slack)

The dispatcher calls tick() in its loop. A run fires once per day per schedule (claimed in
kv_state, so several workers never double-post), within CATCHUP after its time if the worker
was down. Only active skills fire: installed, routed (reference/models.md), with an adapter.
"""
from __future__ import annotations

import sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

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


def resolve_channel(agent: Agent, schedule: dict) -> str | None:
    channel = str(schedule.get("channel") or agent.channel or agent.name).lstrip("#")
    if chat.is_channel_id(channel):
        return channel
    return chat.channel_id_for(channel, agent=agent.name)


def enqueue(
    agent: Agent, schedule: dict, *, reason: str, tx=None, channel_id: str | None = None,
) -> dict | None:
    channel_id = channel_id or resolve_channel(agent, schedule)
    if not channel_id:
        _log(f"{agent.name}/{schedule['skill']}: can't find {chat.name()} channel '{schedule.get('channel')}'")
        return None
    payload = {
        "skill": schedule["skill"],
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
    return f"schedule:{agent.name}:{schedule['skill']}:{local.date().isoformat()}"


def tick(now: datetime | None = None, *, force: bool = False) -> list[dict]:
    """Enqueue every schedule that's due. Cheap to call often; real work runs every TICK_SECONDS."""
    global _last_tick
    import time

    if not force and time.monotonic() - _last_tick < TICK_SECONDS:
        return []
    _last_tick = time.monotonic()
    now = now or datetime.now(timezone.utc)
    fired = []
    for agent in load_agents().values():
        for schedule in agent.schedules:
            skill = schedule.get("skill")
            if not skill:
                continue
            if skill not in skills.active_skills(agent):
                _warn_once(f"{agent.name}:{skill}", f"{agent.name}/{skill} is scheduled but not active (installed + routed)")
                continue
            key = due_key(agent, schedule, now)
            if not key:
                continue
            channel_id = resolve_channel(agent, schedule)
            if not channel_id:
                _log(f"{agent.name}/{skill}: can't find {chat.name()} channel '{schedule.get('channel')}'")
                continue
            with bus.transaction(f"kv:{key}") as tx:
                if tx.get(key, lock=True) is not None:
                    continue
                task = enqueue(agent, schedule, reason="scheduled", tx=tx, channel_id=channel_id)
                if task:
                    tx.put(key, {"at": now.isoformat()})
                    fired.append(task)
    fired.extend(rate_queue.drain(now))
    rate_queue.hourly_update(now)
    return fired


def run_now(agent_name: str, skill: str) -> dict | None:
    """Fire a schedule immediately (tests / 'force push'). Doesn't touch the daily claim."""
    agent = load_agents()[agent_name]
    schedule = next((s for s in agent.schedules if s.get("skill") == skill), {"skill": skill})
    return enqueue(agent, schedule, reason="manual")
