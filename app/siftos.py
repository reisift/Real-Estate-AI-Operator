"""SiftOS: one read-only picture of the operator's AI team. The public app does not serve it.

It reads the same files and tables the employees use. It never runs an agent, enqueues a
task, or calls DataSift; the rate numbers come from our own kv_state counter.
"""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from typing import Any

from clients.throttle import DEFAULT_RATE_BUDGET

from . import brain, bus, config, privacy, rate_queue, skills
from .registry import Agent, load_agents

PLATFORM_AGENT = "Shihan"


def _skill(agent: Agent, name: str) -> dict[str, Any]:
    meta = skills.skill_frontmatter(agent, name)
    routed = skills.is_routed(agent, name)
    path = agent.skills_dir / name / "SKILL.md"
    return {
        "name": name,
        "description": skills.skill_summary(agent, name),
        "live": routed,
        "reply_model": ((meta.get("model") or {}).get("primary") or "") if routed else "",
        "loads": "inline" if skills.loads_inline(agent, name) else "on first use",
        "chars": path.stat().st_size if path.is_file() else 0,
    }


def _agent(agent: Agent) -> dict[str, Any]:
    return {
        "name": agent.name,
        "label": agent.label,
        "role": agent.role,
        "job": " ".join(agent.job_for_operator.split()),
        "channel": agent.channel or f"#{agent.name}",
        "model": agent.model_spec,
        "skills": [_skill(agent, name) for name in agent.installed_skills()],
        "lane": [{"path": rel, "chars": len(text)} for rel, text in brain.lane_pages(agent.brain)],
        "schedules": [
            {"skill": s.get("skill"), "at": s.get("at"), "timezone": s.get("timezone", "America/New_York"),
             "days": s.get("days") or [], "channel": s.get("channel")}
            for s in agent.schedules
        ],
    }


def _brain(agents: dict[str, Agent]) -> dict[str, Any]:
    pages = brain._all_pages()
    core = [{"path": rel, "chars": len(text)} for rel, text in pages if brain.is_core(rel, text)]
    lanes = {name: [p for p, _ in brain.lane_pages(a.brain)] for name, a in agents.items()}
    in_lanes = {p for paths in lanes.values() for p in paths}
    core_paths = {p["path"] for p in core}
    return {
        "pages": len(pages),
        "core": core,
        "core_chars": len(brain.render()),
        "lanes": lanes,
        "shelf": len([rel for rel, _ in pages if rel not in core_paths and rel not in in_lanes]),
        "broken_links": len(brain.broken_links()),
    }


def _when(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def _costs(days: int = 7) -> dict[str, Any]:
    since = datetime.now(timezone.utc) - timedelta(days=days)
    by_agent: dict[str, float] = {}
    for row in bus.finished_costs():
        when = _when(row.get("finished_at"))
        if when is None or when < since:
            continue
        by_agent[row["agent"]] = by_agent.get(row["agent"], 0.0) + float(row.get("cost_usd") or 0)
    return {"days": days, "total_usd": round(sum(by_agent.values()), 4),
            "by_agent": {name: round(cost, 4) for name, cost in sorted(by_agent.items())}}


def _safely(read, fallback):
    try:
        return read(), ""
    except Exception as exc:  # A dashboard shows what it can; the bus may be down.
        return fallback, f"{type(exc).__name__}: {str(exc)[:160]}"


def state() -> dict[str, Any]:
    agents = load_agents()
    work, work_error = _safely(bus.active, [])
    for row in work:
        row["text"] = privacy.mask_text(row.get("text") or "")
        row["created_at"] = str(row.get("created_at") or "")
    asks, asks_error = _safely(bus.needs_you, [])
    for row in asks:
        for field in ("text", "reply", "error"):
            row[field] = privacy.mask_text(row.get(field) or "")
        row["created_at"] = str(row.get("created_at") or "")
    queue, queue_error = _safely(rate_queue.list_queue, [])
    costs, cost_error = _safely(_costs, {"days": 7, "total_usd": 0.0, "by_agent": {}})
    budget, budget_error = _safely(DEFAULT_RATE_BUDGET.status, {})
    return {
        "os": {"name": "SiftOS", "platform_agent": PLATFORM_AGENT, "platform_agent_live": False,
               "chat": config.CHAT_PLATFORM},
        "connections": {
            "anthropic": bool(config.ANTHROPIC_API_KEY),
            "openrouter": bool(config.OPENROUTER_API_KEY),
            "datasift": bool(os.environ.get("DATASIFT_API_KEY", "").strip()),
            "discord_bots": sorted(n for n, t in config.DISCORD_BOT_TOKENS.items() if t),
            "slack": bool(config.SLACK_BOT_TOKEN and config.SLACK_APP_TOKEN),
            "database": not bus._use_memory(),
        },
        "agents": [_agent(a) for _, a in sorted(agents.items())],
        "brain": _brain(agents),
        "work": work,
        "needs_you": asks,
        "queue": [
            {"id": q.get("id"), "agent": q.get("agent"), "ask": privacy.mask_text(str(q.get("ask") or ""))[:240],
             "group": q.get("group"), "calls_needed": q.get("calls_needed"), "queued_at": q.get("queued_at")}
            for q in queue
        ],
        "budget": budget,
        "costs": costs,
        "errors": {k: v for k, v in {"work": work_error, "needs_you": asks_error, "queue": queue_error, "costs": cost_error,
                                       "budget": budget_error}.items() if v},
    }
