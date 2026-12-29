"""Web: health and task inspection. Never runs agents.
Chat traffic (Discord or Slack) comes in through app.gateway.

  uvicorn app.main:app --host 0.0.0.0 --port 8080
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import JSONResponse

from . import bus, channels, config
from .registry import load_agents
from .skills import tools_for


@asynccontextmanager
async def _lifespan(_app):
    await asyncio.to_thread(bus.storage_status)  # logs the reason when the database can't be used
    yield


app = FastAPI(title="Real Estate AI Operator Bootcamp", version="0.2.0", lifespan=_lifespan)


@app.exception_handler(bus.StorageUnavailable)
async def _no_storage(_request, exc):
    return JSONResponse({"error": str(exc)}, status_code=503)


@app.get("/health")
def health():
    """200 only when the task list works. Fly and the deploy check both read the status code."""
    agents = load_agents()
    problem = bus.storage_status()
    body = {
        "ok": not problem,
        "storage_problem": problem or None,
        "agents": sorted(agents),
        "skills": {name: [t.name for t in tools_for(a)] for name, a in sorted(agents.items())},
        "schedules": {
            name: [f"{s.get('skill')} {s.get('at')} {s.get('timezone', 'America/New_York')} #{s.get('channel')}" for s in a.schedules]
            for name, a in sorted(agents.items())
            if a.schedules
        },
        "memory_bus": bus._use_memory(),
        "anthropic_key": bool(config.ANTHROPIC_API_KEY),
        "openrouter_key": bool(config.OPENROUTER_API_KEY),
        "chat_platform": config.CHAT_PLATFORM,
        "discord_bots": sorted(n for n, t in config.DISCORD_BOT_TOKENS.items() if t),
        "slack_tokens": bool(config.SLACK_BOT_TOKEN and config.SLACK_APP_TOKEN),
        "channels": channels.load(),
    }
    return JSONResponse(body, status_code=503) if problem else body


@app.get("/debug/memory")
def debug_memory():
    if not bus._use_memory():
        return JSONResponse({"error": "memory bus off — query Supabase tasks"}, status_code=404)
    return bus.memory_snapshot()


@app.get("/threads/{thread_id}")
def thread_status(thread_id: str):
    tasks = bus.tasks_for_thread(thread_id)
    return {
        "thread_id": thread_id,
        "count": len(tasks),
        "tasks": [
            {
                "id": t["id"],
                "agent": t["target_agent"],
                "type": t["task_type"],
                "status": t["status"],
                # A delivered blocker is a successful delivery, not a verified investigation.
                "outcome": ((t.get("payload") or {}).get("objective") or {}).get("status"),
                "hop": t.get("hop"),
                "source": t.get("source"),
                "result_preview": (t.get("result") or {}).get("text", "")[:400]
                if not t.get("parent_task_id") and isinstance(t.get("result"), dict)
                else None,
            }
            for t in tasks
        ],
    }
