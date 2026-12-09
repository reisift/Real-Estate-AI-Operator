"""Task bus: enqueue / claim / complete / fail / log.

Postgres (Supabase/Aurora) when DATABASE_URL is set; MEMORY_BUS=1 for local runs.
The memory bus lives in one process, so the Discord gateway runs the dispatcher
in-process when it is on.

Column names slack_channel / slack_thread are legacy: they hold the Discord
channel id and the message id to reply to.
"""
from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from typing import Any, Optional

from . import config

# Reentrant: enqueue/claim call log() while holding the lock.
_lock = threading.RLock()
_mem_tasks: list[dict] = []
_mem_events: list[dict] = []


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _json(value: Any) -> str:
    return json.dumps(value, default=str)


def _use_memory() -> bool:
    if config.MEMORY_BUS:
        return True
    if not config.DATABASE_URL:
        return True
    return False


def _pg():
    import psycopg
    from psycopg.rows import dict_row

    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row)


def enqueue(
    target_agent: str,
    task_type: str,
    payload: dict,
    source: str,
    *,
    thread_id: str | None = None,
    slack_channel: str | None = None,
    slack_thread: str | None = None,
    hop: int = 0,
    priority: int = 100,
) -> dict:
    if hop > config.MAX_HOPS:
        raise RuntimeError(f"handoff hop {hop} exceeds MAX_HOPS={config.MAX_HOPS}")

    if _use_memory():
        with _lock:
            task = {
                "id": str(uuid.uuid4()),
                "thread_id": thread_id or str(uuid.uuid4()),
                "target_agent": target_agent,
                "source": source,
                "task_type": task_type,
                "payload": payload,
                "status": "pending",
                "priority": priority,
                "result": None,
                "error": None,
                "slack_channel": slack_channel,
                "slack_thread": slack_thread,
                "hop": hop,
                "claimed_by": None,
                "attempts": 0,
                "created_at": _now(),
                "claimed_at": None,
                "finished_at": None,
                "cost_usd": 0,
            }
            _mem_tasks.append(task)
            log(task["id"], target_agent, "enqueued", {"task_type": task_type, "source": source})
            return dict(task)

    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into tasks (
                  thread_id, target_agent, source, task_type, payload,
                  slack_channel, slack_thread, hop, priority
                ) values (
                  coalesce(%s::uuid, gen_random_uuid()), %s, %s, %s, %s::jsonb,
                  %s, %s, %s, %s
                )
                returning *
                """,
                (
                    thread_id,
                    target_agent,
                    source,
                    task_type,
                    _json(payload),
                    slack_channel,
                    slack_thread,
                    hop,
                    priority,
                ),
            )
            task = dict(cur.fetchone())
            conn.commit()
    log(task["id"], target_agent, "enqueued", {"task_type": task_type, "source": source})
    return task


def claim(agent_name: str, worker_id: str) -> Optional[dict]:
    if _use_memory():
        with _lock:
            pending = [
                t
                for t in _mem_tasks
                if t["target_agent"] == agent_name and t["status"] == "pending"
            ]
            pending.sort(key=lambda t: (t["priority"], t["created_at"]))
            if not pending:
                return None
            task = pending[0]
            task["status"] = "claimed"
            task["claimed_by"] = worker_id
            task["claimed_at"] = _now()
            task["attempts"] = int(task.get("attempts") or 0) + 1
            log(task["id"], agent_name, "claimed", {"worker": worker_id})
            return dict(task)

    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute("select * from claim_task(%s, %s)", (agent_name, worker_id))
            row = cur.fetchone()
            conn.commit()
    if not row:
        return None
    task = dict(row)
    if isinstance(task.get("payload"), str):
        task["payload"] = json.loads(task["payload"])
    log(task["id"], agent_name, "claimed", {"worker": worker_id})
    return task


def mark_running(task_id: str) -> None:
    if _use_memory():
        with _lock:
            for t in _mem_tasks:
                if t["id"] == task_id:
                    t["status"] = "running"
                    return
        return
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute("update tasks set status = 'running' where id = %s", (task_id,))
            conn.commit()


def complete(task_id: str, result: dict, *, cost_usd: float = 0.0) -> None:
    if _use_memory():
        with _lock:
            for t in _mem_tasks:
                if t["id"] == task_id:
                    t["status"] = "done"
                    t["result"] = result
                    t["cost_usd"] = cost_usd
                    t["finished_at"] = _now()
                    break
        log(task_id, None, "done", {"cost_usd": cost_usd})
        return
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update tasks
                set status = 'done', result = %s::jsonb, cost_usd = %s, finished_at = now()
                where id = %s
                """,
                (_json(result), cost_usd, task_id),
            )
            conn.commit()
    log(task_id, None, "done", {"cost_usd": cost_usd})


def fail(task_id: str, error: str) -> None:
    if _use_memory():
        with _lock:
            for t in _mem_tasks:
                if t["id"] == task_id:
                    t["status"] = "failed"
                    t["error"] = error[:8000]
                    t["finished_at"] = _now()
                    break
        log(task_id, None, "error", {"error": error[:1000]})
        return
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                update tasks
                set status = 'failed', error = %s, finished_at = now()
                where id = %s
                """,
                (error[:8000], task_id),
            )
            conn.commit()
    log(task_id, None, "error", {"error": error[:1000]})


def finished_costs() -> list[dict]:
    """Done tasks for the spend ledger. Each row: id, agent, cost_usd, calls, finished_at."""
    if _use_memory():
        with _lock:
            rows = []
            for task in _mem_tasks:
                if task.get("status") != "done":
                    continue
                result = task.get("result") or {}
                rows.append(
                    {
                        "id": task["id"],
                        "agent": task["target_agent"],
                        "cost_usd": float(task.get("cost_usd") or 0),
                        "calls": list(result.get("calls") or []),
                        "finished_at": task.get("finished_at"),
                    }
                )
            return rows
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id::text as id, target_agent, cost_usd, result->'calls' as calls, finished_at
                from tasks
                where status = 'done'
                """
            )
            return [
                {
                    "id": row["id"],
                    "agent": row["target_agent"],
                    "cost_usd": float(row["cost_usd"] or 0),
                    "calls": row["calls"] or [],
                    "finished_at": row["finished_at"],
                }
                for row in cur.fetchall()
            ]


def log(task_id: str | None, agent: str | None, kind: str, detail: Any) -> None:
    if _use_memory():
        with _lock:
            _mem_events.append(
                {
                    "task_id": task_id,
                    "agent": agent,
                    "kind": kind,
                    "detail": detail,
                    "created_at": _now(),
                }
            )
        return
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into events (task_id, agent, kind, detail)
                values (%s, %s, %s, %s::jsonb)
                """,
                (task_id, agent, kind, _json(detail) if detail is not None else None),
            )
            conn.commit()


def tasks_for_thread(thread_id: str) -> list[dict]:
    if _use_memory():
        with _lock:
            return [dict(t) for t in _mem_tasks if t["thread_id"] == thread_id]
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "select * from tasks where thread_id = %s::uuid order by created_at",
                (thread_id,),
            )
            rows = [dict(r) for r in cur.fetchall()]
    for r in rows:
        if isinstance(r.get("payload"), str):
            r["payload"] = json.loads(r["payload"])
        if isinstance(r.get("result"), str):
            r["result"] = json.loads(r["result"])
    return rows


def memory_snapshot() -> dict:
    with _lock:
        return {"tasks": list(_mem_tasks), "events": list(_mem_events)}
