"""Web: health, task inspection and the read-only SiftOS dashboard. Never runs agents.
Chat traffic (Discord or Slack) comes in through app.gateway.

  uvicorn app.main:app --host 0.0.0.0 --port 8080   then open http://localhost:8080/os
"""
from __future__ import annotations

import hmac
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import bus, channels, config, siftos
from .registry import load_agents
from .skills import tools_for

app = FastAPI(title="Real Estate AI Operator Bootcamp", version="0.2.0")
_SIFTOS = Path(__file__).parent / "static" / "siftos"


class _Revalidated(StaticFiles):
    """Every deploy changes siftos.js; browsers must not run yesterday's copy against today's API."""

    def file_response(self, *args, **kwargs):
        response = super().file_response(*args, **kwargs)
        response.headers["Cache-Control"] = "no-cache"
        return response


app.mount("/os/static", _Revalidated(directory=_SIFTOS), name="siftos")


def _siftos_allowed(request: Request) -> bool:
    """This computer can always look. Anywhere else needs SIFTOS_TOKEN."""
    host = request.client.host if request.client else ""
    if host in ("127.0.0.1", "::1", "localhost") and "fly-client-ip" not in request.headers:
        return True
    given = request.query_params.get("key") or request.headers.get("x-siftos-key") or ""
    return bool(config.SIFTOS_TOKEN) and hmac.compare_digest(given, config.SIFTOS_TOKEN)


@app.get("/os")
def siftos_page():
    return FileResponse(_SIFTOS / "index.html", headers={"Cache-Control": "no-cache"})


@app.get("/os/api/state")
def siftos_state(request: Request):
    if not _siftos_allowed(request):
        reason = "Add ?key=<SIFTOS_TOKEN> to the address." if config.SIFTOS_TOKEN else (
            "SiftOS is only open on this computer. Set SIFTOS_TOKEN to open it from the cloud.")
        return JSONResponse({"error": reason}, status_code=403)
    return siftos.state()


@app.get("/health")
def health():
    agents = load_agents()
    return {
        "ok": True,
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
