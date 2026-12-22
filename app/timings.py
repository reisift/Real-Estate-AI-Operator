"""How long each activity takes, so an agent can quote a timeline before it starts.

  record("datasift:map-detail", 37.2, items=25)   → rolling seconds per item, shared in kv_state
  estimate("datasift:map-detail", items=2000)     → seconds, from what this system has measured
  describe(1490)                                  → "about 25 min"

Activities are named "<area>:<what>": "tool:<tool>", "datasift:<action>", "llm:turn",
"task:<task type>" and "batch:<activity>" (one item's share of a running batch's wall time).
Until an activity has been measured, its DEFAULTS seed (live benchmarks) or DEFAULT_SECONDS is used.
"""
from __future__ import annotations

import math
import sys
import time
from typing import Any

from . import state

# Seconds per item from a live run against DataSift (2026-12-21).
DEFAULTS = {
    "datasift:usage": 0.42,
    "datasift:map-search": 0.84,
    "datasift:market-finder": 2.26,
    "datasift:map-detail": 1.49,
    "llm:turn": 4.0,
    # Guess, not a benchmark: a full county analysis runs weather, counts, band, unique buyers, demand,
    # farm, buy box and overlays, and nothing has finished to record yet. The rolling average replaces this
    # after the first completed run. Without a seed, the quote falls back to ~7s and is never shown.
    "tool:market_analysis": 180.0,
}
DEFAULT_SECONDS = 3.0
# Weight of the newest run in the rolling average.
ALPHA = 0.2
_INDEX = "timing:index"


def _key(activity: str) -> str:
    return f"timing:{activity}"


def activity(tool_name: str, args: dict | None = None) -> str:
    """The ledger name for one tool call."""
    args = args or {}
    if tool_name == "datasift_account" and args.get("action"):
        return f"datasift:{str(args['action']).strip()}"
    return f"tool:{tool_name}"


def items(tool_name: str, args: dict | None = None) -> int:
    """How many units one call works through. Most calls are one."""
    values = (args or {}).get("args")
    if tool_name == "datasift_account" and isinstance(values, dict):
        ids = values.get("property_id")
        if isinstance(ids, (list, tuple)):
            return max(1, len(ids))
        if isinstance(ids, str) and "," in ids:
            return max(1, len([part for part in ids.split(",") if part.strip()]))
    return 1


def task_activity(task_type: str, payload: dict | None = None) -> str:
    """A background task is timed by what it runs, so two skills never share one average."""
    payload = payload or {}
    if task_type == "skill_job" and payload.get("tool"):
        return "task:skill_job:" + activity(str(payload["tool"]), payload.get("args"))
    return f"task:{task_type}"


def record(name: str, seconds: float, *, items: int = 1) -> None:
    """Add one measured run. Never breaks the work being timed."""
    if not name or seconds is None or seconds < 0:
        return
    per = float(seconds) / max(1, int(items))

    def decide(old):
        old = old if isinstance(old, dict) else {}
        runs = int(old.get("runs") or 0)
        average = per if not runs else (1 - ALPHA) * float(old.get("per_item") or per) + ALPHA * per
        return {"per_item": round(average, 4), "runs": runs + 1, "last": round(per, 4),
                "updated": int(time.time())}, runs == 0

    try:
        first = state.update(_key(name), decide)
        if first:
            state.update(_INDEX, lambda old: (sorted({*(old or []), name}), None))
    except Exception as exc:  # noqa: BLE001 — timing is advice, not part of the result
        print(f"[timings] record {name} failed: {type(exc).__name__}", file=sys.stderr, flush=True)


def measured(name: str) -> dict | None:
    try:
        value = state.get(_key(name))
    except Exception:  # noqa: BLE001
        return None
    return value if isinstance(value, dict) and value.get("runs") else None


def per_item(name: str) -> float:
    found = measured(name)
    if found:
        return float(found["per_item"])
    return DEFAULTS.get(name, DEFAULT_SECONDS)


def estimate(name: str, items: int = 1) -> float:
    return per_item(name) * max(1, int(items))


def snapshot() -> dict[str, Any]:
    """Every measured activity, slowest first."""
    try:
        names = state.get(_INDEX) or []
    except Exception:  # noqa: BLE001
        names = []
    rows = {name: measured(name) for name in names}
    rows = {name: row for name, row in rows.items() if row}
    return dict(sorted(rows.items(), key=lambda kv: -kv[1]["per_item"]))


def describe(seconds: float) -> str:
    """Plain words for an estimate. Rounded up so a quote is rarely beaten by the clock."""
    seconds = max(0.0, float(seconds))
    if seconds < 45:
        return "under a minute"
    minutes = math.ceil(seconds / 60)
    if minutes < 90:
        return f"about {minutes} min"
    hours = seconds / 3600
    return f"about {hours:.1f} hours".replace(".0 hours", " hours")


def job_eta(task_type: str, payload: dict | None = None) -> float:
    """One background task. An unmeasured skill job is its tool time plus the write-up turn."""
    payload = payload or {}
    name = task_activity(task_type, payload)
    if measured(name) or task_type != "skill_job" or not payload.get("tool"):
        return estimate(name)
    tool = str(payload["tool"])
    return estimate(activity(tool, payload.get("args")), items(tool, payload.get("args"))) + per_item("llm:turn")


def jobs_eta(jobs: list[dict]) -> float:
    """Branches run in parallel, so an assignment takes as long as its slowest branch."""
    return max((job_eta(job.get("task_type", ""), job.get("payload")) for job in jobs), default=0.0)
