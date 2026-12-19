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
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from . import config

# Reentrant: enqueue/claim call log() while holding the lock.
_lock = threading.RLock()
_mem_tasks: list[dict] = []
_mem_events: list[dict] = []
_pool = None
_pool_url = ""
OPEN = ("pending", "claimed", "running", "waiting", "ready", "sending")
LIVE = 10
REPORT = 30
WORK = 50


def _now(offset: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=offset)).isoformat()


def timestamp(value) -> float:
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    return value.timestamp() if value else 0


def is_available(when: str | datetime) -> bool:
    # Use the same clock and precision as _now(). Converting to a float epoch
    # can put an immediately ready reply just ahead of time.time() on Windows.
    if isinstance(when, str):
        when = datetime.fromisoformat(when)
    return when <= datetime.now(timezone.utc)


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

    return psycopg.connect(config.DATABASE_URL, row_factory=dict_row, prepare_threshold=None, connect_timeout=5)


def _connection():
    """A small pool per process. Never hold one while doing network or model work."""
    global _pool, _pool_url
    from psycopg.rows import dict_row

    try:
        from psycopg_pool import ConnectionPool
    except ImportError:  # older local environments
        return _pg()
    with _lock:
        if _pool is None or _pool_url != config.DATABASE_URL:
            if _pool is not None:
                _pool.close()
            _pool_url = config.DATABASE_URL
            _pool = ConnectionPool(
                _pool_url, min_size=0, max_size=4, timeout=5, open=True,
                kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 5},
            )
    return _pool.connection()


@contextmanager
def transaction(key: str = ""):
    """Serialize short decisions per conversation, including the empty-queue case."""
    if _use_memory():
        with _lock:
            tx = Transaction(None)
            yield tx
            tx.flush()
        return
    with _connection() as conn:
        if key:
            conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))
        yield Transaction(conn)


class Transaction:
    """Identical unit of work on both buses. Memory changes publish only on success."""

    def __init__(self, conn):
        self.conn = conn
        self.changes: dict[str, dict] = {}
        self.events: list[dict] = []
        self.values: dict[str, Any] = {}

    def flush(self):
        from . import state

        for i, row in enumerate(_mem_tasks):
            saved = self.changes.pop(str(row["id"]), None)
            if saved:
                _mem_tasks[i] = saved
        _mem_tasks.extend(self.changes.values())
        _mem_events.extend(self.events)
        with state._lock:
            state._mem.update(self.values)

    def rows(self):
        for row in _mem_tasks:
            if str(row["id"]) not in self.changes:
                yield row
        yield from self.changes.values()

    def event(self, task_id, agent, kind, detail):
        if self.conn:
            self.conn.execute(
                "insert into events (task_id, agent, kind, detail) values (%s,%s,%s,%s::jsonb)",
                (task_id, agent, kind, _json(detail)),
            )
        else:
            self.events.append(dict(task_id=task_id, agent=agent, kind=kind, detail=detail, created_at=_now()))

    def received(self, source_id: str) -> bool:
        if not source_id:
            return False
        if self.conn:
            return bool(self.conn.execute(
                "select 1 from events where kind='received' and detail->>'source_id'=%s", (source_id,)
            ).fetchone())
        return any(e["kind"] == "received" and e["detail"]["source_id"] == source_id
                   for events in (self.events, _mem_events) for e in reversed(events))

    def get(self, key: str, *, lock: bool = False):
        if self.conn:
            if lock:
                self.conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (key,))
            row = self.conn.execute("select value from kv_state where key=%s", (key,)).fetchone()
            return row["value"] if row else None
        from . import state

        return deepcopy(self.values[key] if key in self.values else state.get(key))

    def put(self, key: str, value):
        if self.conn:
            self.conn.execute(
                """insert into kv_state (key, value) values (%s,%s::jsonb) on conflict (key)
                   do update set value=excluded.value, updated_at=now()""", (key, _json(value))
            )
        else:
            self.values[key] = deepcopy(value)

    def task(self, task_id, *, lock=True):
        if not self.conn:
            return next((deepcopy(t) for t in self.rows() if str(t["id"]) == str(task_id)), None)
        query = "select * from tasks where id=%s" + (" for update" if lock else "")
        return self.conn.execute(query, (task_id,)).fetchone()

    def turn_time(self, scope: str | None) -> str:
        """Order intake and delivery under the conversation lock, even on a coarse clock."""
        now = _now()
        if not scope:
            return now
        if self.conn:
            # Two indexed lookups, without loading previous answers or checkpoints.
            previous = self.conn.execute(
                """select greatest(
                     (select max(created_at) from tasks where conversation_id=%s and parent_task_id is null),
                     (select max(finished_at) from tasks where conversation_id=%s and parent_task_id is null
                        and status='done')
                   ) as latest""", (scope, scope),
            ).fetchone()["latest"]
        else:
            latest = max(
                (t.get("finished_at") or t["created_at"] for t in self.rows()
                 if t.get("conversation_id") == scope and not t.get("parent_task_id")),
                default=None,
            )
            previous = datetime.fromisoformat(latest) if latest else None
        if previous and previous >= datetime.fromisoformat(now):
            return (previous + timedelta(microseconds=1)).isoformat()
        return now

    def conversation(self, scope: str) -> list[dict]:
        """Open questions by intake; bounded history by the order answers actually arrived."""
        limit = max(config.CHAT_HISTORY_MESSAGES, 1)
        if not self.conn:
            rows = [t for t in self.rows() if t.get("conversation_id") == scope and not t.get("parent_task_id")]
            opened = sorted((t for t in rows if t["status"] in OPEN),
                            key=lambda t: (t["created_at"], str(t["id"])), reverse=True)
            done = sorted((t for t in rows if t["status"] == "done"),
                          key=lambda t: (t.get("finished_at") or t["created_at"], str(t["id"])), reverse=True)
            return deepcopy(opened + done[:limit])
        return self.conn.execute(
            """select * from (
                 select * from tasks where conversation_id=%s and parent_task_id is null
                   and status = any(%s)
                 union all
                 (select * from tasks where conversation_id=%s and parent_task_id is null
                  and status='done' order by finished_at desc nulls last, id desc limit %s)
               ) turns order by (status='done'), coalesce(finished_at,created_at) desc, id desc""",
            (scope, list(OPEN), scope, limit),
        ).fetchall()

    def open_turns(self, scope: str):
        """Priority checks run on each delivery attempt. Don't load any reports or tool transcripts."""
        if not self.conn:
            return [t for t in self.rows() if t.get("conversation_id") == scope and not t.get("parent_task_id")
                    and t["status"] in OPEN]
        return self.conn.execute(
            """select id, status, priority, created_at, jsonb_build_object(
                   'assignment', payload->'assignment', 'questions', payload ? 'questions'
               ) as payload from tasks where conversation_id=%s and parent_task_id is null and status=any(%s)""",
            (scope, list(OPEN)),
        ).fetchall()

    def children(self, task_id) -> list[dict]:
        if not self.conn:
            return [deepcopy(t) for t in self.rows() if str(t.get("parent_task_id")) == str(task_id)]
        return self.conn.execute(
            "select * from tasks where parent_task_id=%s order by created_at, id", (task_id,)
        ).fetchall()

    def save(self, row):
        if not self.conn:
            self.changes[str(row["id"])] = deepcopy(row)
            return
        self.conn.execute(
            """update tasks set payload=%s::jsonb, status=%s, result=%s::jsonb, error=%s,
               priority=%s, available_at=%s, claimed_by=%s, claimed_at=%s, finished_at=%s,
               attempts=%s, cost_usd=%s where id=%s""",
            (_json(row["payload"]), row["status"], _json(row["result"]) if row["result"] is not None else None,
             row["error"], row["priority"], row["available_at"], row["claimed_by"], row["claimed_at"],
             row["finished_at"], row["attempts"], row["cost_usd"], row["id"]),
        )

    def insert(self, target_agent, task_type, payload, source, *, thread_id=None, slack_channel=None,
               slack_thread=None, hop=0, priority=100, conversation_id=None, parent_task_id=None,
               retry_key=None, delay=0) -> dict:
        if hop > config.MAX_HOPS:
            raise RuntimeError(f"handoff hop {hop} exceeds MAX_HOPS={config.MAX_HOPS}")
        row = dict(
            id=str(uuid.uuid4()), thread_id=str(thread_id or uuid.uuid4()), target_agent=target_agent,
            source=source, task_type=task_type, payload=deepcopy(payload), status="pending",
            priority=priority, result=None, error=None, slack_channel=slack_channel, slack_thread=slack_thread,
            hop=hop, claimed_by=None, attempts=0, claimed_at=None, finished_at=None,
            cost_usd=0, conversation_id=conversation_id, parent_task_id=parent_task_id, retry_key=retry_key,
            created_at=_now() if parent_task_id else self.turn_time(conversation_id), available_at=_now(delay),
        )
        if not self.conn:
            self.save(row)
        else:
            self.conn.execute(
                """insert into tasks (id,thread_id,target_agent,source,task_type,payload,slack_channel,
                   slack_thread,hop,priority,conversation_id,parent_task_id,retry_key,created_at,available_at)
                   values (%(id)s,%(thread_id)s,%(target_agent)s,%(source)s,%(task_type)s,%(payload)s::jsonb,
                   %(slack_channel)s,%(slack_thread)s,%(hop)s,%(priority)s,%(conversation_id)s,
                   %(parent_task_id)s,%(retry_key)s,%(created_at)s,%(available_at)s)""", {**row, "payload": _json(payload)}
            )
        self.event(row["id"], target_agent, "enqueued", {"task_type": task_type, "source": source})
        return row


def enqueue(target_agent: str, task_type: str, payload: dict, source: str, **options) -> dict:
    with transaction() as tx:
        return tx.insert(target_agent, task_type, payload, source, **options)


def claim_batch(agents, worker_id: str, limit: int, *, foreground: bool | None = None) -> list[dict]:
    """No prefetch beyond the free slots in this lane. Each claim gets its own fence."""
    if not limit or not agents:
        return []
    with transaction() as tx:
        if tx.conn:
            pending = tx.conn.execute(
                """select * from tasks where target_agent=any(%s) and status='pending'
                   and available_at<=now() and (%s::boolean is null or (priority<=%s)=%s::boolean)
                   order by priority,created_at,id limit %s for update skip locked""",
                (list(agents), foreground, LIVE, foreground, limit),
            ).fetchall()
        else:
            now = _now()
            pending = [deepcopy(t) for t in tx.rows()
                       if t["target_agent"] in agents and t["status"] == "pending" and t["available_at"] <= now
                       and (foreground is None or (t["priority"] <= LIVE) == foreground)]
            pending.sort(key=lambda t: (t["priority"], t["created_at"]))
        tasks = []
        for task in pending[:limit]:
            # Intake may be merging a correction into this row. Never wait for
            # its scope lock while holding a row lock in the reverse order.
            if tx.conn and not tx.conn.execute(
                "select pg_try_advisory_xact_lock(hashtextextended(%s, 0)) as won", (key(task),)
            ).fetchone()["won"]:
                continue
            task.update(status="claimed", claimed_by=f"{worker_id}:{uuid.uuid4()}",
                        claimed_at=_now(), attempts=task["attempts"] + 1)
            tx.save(task)
            tx.event(task["id"], task["target_agent"], "claimed", {"worker": worker_id})
            tasks.append(task)
        return tasks


def claim(agent_name: str, worker_id: str) -> dict | None:
    return next(iter(claim_batch([agent_name], worker_id, 1)), None)


def owns(current: dict | None, claimed: dict, states=("claimed", "running")) -> bool:
    return bool(current and current["status"] in states and current["claimed_by"]
                and current["claimed_by"] == claimed["claimed_by"])


def key(task: dict) -> str:
    return task.get("conversation_id") or str(task["thread_id"])


def due(statuses: tuple[str, ...], *, older_than=0, limit=32, receipts=False) -> list[dict]:
    """Shortlist only. Transitions re-read and lock the row in its conversation."""
    with transaction() as tx:
        if tx.conn:
            return tx.conn.execute(
                """select id,thread_id,conversation_id,claimed_by,status from tasks
                   where status=any(%s) and
                     (case when %s then created_at else coalesce(claimed_at,available_at) end)
                         <= now() - %s * interval '1 second'
                   and (not %s or (parent_task_id is null and conversation_id is not null
                        and not (payload ? 'receipt') and task_type='operator_message'))
                   order by priority,created_at limit %s""",
                (list(statuses), receipts, older_than, receipts, limit),
            ).fetchall()
        cutoff = timestamp(_now(-older_than))
        rows = [t for t in tx.rows() if t["status"] in statuses
                and timestamp(t["created_at"] if receipts else t.get("claimed_at") or t["available_at"]) <= cutoff
                and (not receipts or (not t.get("parent_task_id") and t.get("conversation_id")
                     and "receipt" not in t["payload"] and t["task_type"] == "operator_message"))]
        return deepcopy(sorted(rows, key=lambda t: (t["priority"], t["created_at"]))[:limit])


def dependency_key(child: dict) -> str:
    """Stable tool identity across corrections, independent of the physical retry key."""
    return child["payload"].get("dependency_key", child["retry_key"])


def insert_child(tx: Transaction, parent: dict, job: dict) -> dict:
    """Reuse a live or completed dependency, never a retired version of one."""
    payload = parent["payload"]
    target = job["target_agent"]
    ancestors = list(payload.get("ancestors", []))
    owner = parent["target_agent"]
    restricted = payload.get("read_only") or parent["task_type"] == "read_objective"
    if restricted and (target != owner or job["task_type"] not in ("skill_job", "dataset_read")
                       or job["task_type"] == "skill_job" and job["payload"].get("tool") != "datasift_account"):
        raise ValueError("A private investigation cannot delegate or grant new capabilities.")
    if target in ancestors or (target == owner and job["task_type"] == "specialist"):
        raise ValueError("Circular delegation")
    for old in tx.children(parent["id"]):
        if old["status"] != "superseded" and dependency_key(old) == job["retry_key"]:
            return old
    if target != owner:
        ancestors.append(owner)
    retry_key = job["retry_key"]
    child_payload = {
        **job["payload"], "owner": payload.get("owner", owner), "ancestors": ancestors,
        "operator_id": payload.get("operator_id"), "channel_id": parent["slack_channel"],
        "thread": payload.get("thread"), "room": payload.get("room"), "room_kind": payload.get("room_kind"),
        "delegated": bool(payload.get("delegated") or job["payload"].get("delegated") or target != owner),
        "read_only": bool(restricted or job["task_type"] == "read_objective"),
        "origin": payload.get("origin", parent["source"]),
    }
    if version := payload.get("scope_version"):
        child_payload["dependency_key"] = retry_key
        retry_key = f"{version}:{retry_key}"
    child = tx.insert(
        target, job["task_type"], child_payload, f"agent:{owner}", thread_id=parent["thread_id"],
        slack_channel=parent["slack_channel"], slack_thread=parent["slack_thread"], hop=parent["hop"] + 1,
        priority=WORK, conversation_id=parent["conversation_id"], parent_task_id=str(parent["id"]),
        retry_key=retry_key,
    )
    tx.event(parent["id"], owner, "assigned", {"to": target, "child": str(child["id"])})
    return child


def wake(tx: Transaction, parent_id) -> None:
    parent = tx.task(parent_id)
    if not parent or parent["status"] != "waiting":
        return
    if any(child["status"] in OPEN for child in tx.children(parent_id)):
        return
    parent["payload"]["resume"] = True
    priority = WORK if parent["parent_task_id"] else LIVE if parent["payload"].get("questions") else REPORT
    parent.update(status="pending", priority=priority, attempts=0, available_at=_now(), claimed_at=None, claimed_by=None)
    tx.save(parent)
    tx.event(parent_id, parent["target_agent"], "resumed", {})


def finish(tx: Transaction, row: dict, error: str = "") -> None:
    status = "failed" if error else "done"
    row["payload"].pop("checkpoint", None)
    finished = _now() if row.get("parent_task_id") else tx.turn_time(row.get("conversation_id"))
    row.update(status=status, error=error[:1000] or None, finished_at=finished, claimed_by=None, claimed_at=None)
    tx.save(row)
    tx.event(row["id"], row["target_agent"], status, {"error": error[:200], "cost_usd": row["cost_usd"]})
    if row.get("parent_task_id"):
        wake(tx, row["parent_task_id"])


def complete(task_id, result: dict, *, cost_usd: float = 0.0) -> None:
    _terminal(task_id, result, cost_usd, "")


def fail(task_id, error: str) -> None:
    _terminal(task_id, {}, 0, error)


def _terminal(task_id, result, cost_usd, error):
    with transaction() as tx:
        snapshot = tx.task(task_id, lock=False)
    if snapshot:
        with transaction(key(snapshot)) as tx:
            row = tx.task(task_id)
            if row and row["status"] in OPEN:
                row.update(result=result, cost_usd=cost_usd)
                finish(tx, row, error)


def call_total(calls: list[dict], stored=0) -> float:
    """Use precise calls across resumes. Keep genuinely unitemized historical spend."""
    stored = float(stored or 0)
    if not calls:
        return stored
    total = round(sum(float(c.get("cost_usd") or 0) for c in calls if isinstance(c, dict)), 9)
    # tasks.cost_usd is numeric(10,4), but a call can cost less than $0.00005.
    return stored if round(stored - total, 9) > 0.00005 else total


def _cost_row(task: dict, result: dict) -> dict:
    payload = task.get("payload") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except ValueError:
            payload = {}
    skill = str(result.get("skill") or "") or str((payload or {}).get("skill") or "")
    calls = list(result.get("calls") or [])
    return {
        "id": task.get("id"),
        "agent": task.get("target_agent") or task.get("agent"),
        "cost_usd": call_total(calls, task.get("cost_usd")),
        "calls": calls,
        "skill": skill,
        "finished_at": task.get("finished_at"),
    }


def record_cost(agent: str, calls: list[dict], *, note: str = "") -> None:
    """For standalone speech without an assignment. Discord turns bill their real task.

    Inserted already done, so a worker cannot claim it.
    """
    from . import spend

    kept = spend.billable(calls)
    if not kept:
        return
    skills: list[str] = []
    for call in kept:
        skill = str(call.get("skill") or "")
        if skill and skill not in skills:
            skills.append(skill)
    skill = skills[0] if len(skills) == 1 else ""
    cost = call_total(kept)
    result = {"calls": kept, "skill": skill, "text": (note or "")[:400]}
    if _use_memory():
        with _lock:
            _mem_tasks.append(
                {
                    "id": str(uuid.uuid4()),
                    "thread_id": str(uuid.uuid4()),
                    "target_agent": agent,
                    "source": "voice",
                    "task_type": "voice_turn",
                    "payload": {"skill": skill},
                    "status": "done",
                    "priority": 100,
                    "result": result,
                    "cost_usd": cost,
                    "finished_at": _now(),
                    "hop": 0,
                }
            )
        return
    try:
        with _pg() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    insert into tasks (
                      target_agent, source, task_type, payload, status,
                      result, cost_usd, finished_at, priority, hop
                    ) values (
                      %s, 'voice', 'voice_turn', %s::jsonb, 'done',
                      %s::jsonb, %s, now(), 100, 0
                    )
                    """,
                    (agent, _json({"skill": skill}), _json(result), cost),
                )
                conn.commit()
    except Exception as exc:  # noqa: BLE001 — a ledger miss must not kill the reply
        print(f"[bus] voice cost was not saved: {type(exc).__name__}", flush=True)


def finished_costs() -> list[dict]:
    """Include charges even when an answer failed or was superseded before delivery."""
    if _use_memory():
        with _lock:
            rows = []
            for task in _mem_tasks:
                result = task.get("result") or {}
                if task["status"] == "done" or (
                    task["status"] in ("failed", "superseded") and (task.get("cost_usd") or result.get("calls"))
                ):
                    rows.append(_cost_row(task, result))
            return rows
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                select id::text as id, target_agent, cost_usd, result->'calls' as calls, finished_at,
                       coalesce(nullif(result->>'skill', ''), nullif(payload->>'skill', ''), '') as skill
                from tasks
                where status = 'done'
                   or (status in ('failed', 'superseded') and (cost_usd > 0 or result->'calls'->0 is not null))
                """
            )
            return [
                {
                    "id": row["id"],
                    "agent": row["target_agent"],
                    "cost_usd": call_total(row["calls"], row["cost_usd"]),
                    "calls": row["calls"] or [],
                    "skill": row["skill"] or "",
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


OPEN_STATUSES = ("pending", "claimed", "running", "waiting", "ready")


def active(limit: int = 40) -> list[dict]:
    """Top-level tasks still in flight, newest first. Only the fields a dashboard shows."""
    if _use_memory():
        with _lock:
            rows = [
                {
                    "id": str(t["id"]), "agent": t["target_agent"], "type": t["task_type"],
                    "status": t["status"], "created_at": t["created_at"], "source": t.get("source"),
                    "text": str((t.get("payload") or {}).get("text") or "")[:240],
                }
                for t in _mem_tasks
                if t["status"] in OPEN_STATUSES and not t.get("parent_task_id")
            ]
        return sorted(rows, key=lambda r: str(r["created_at"]), reverse=True)[:limit]
    with _pg() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """select id::text as id, target_agent as agent, task_type as type, status, created_at, source,
                          left(coalesce(payload->>'text', ''), 240) as text
                   from tasks where status = any(%s) and parent_task_id is null
                   order by created_at desc limit %s""",
                (list(OPEN_STATUSES), limit),
            )
            return [dict(r) for r in cur.fetchall()]


def _asks_operator(row: dict) -> str:
    if row["status"] == "failed":
        return "failed"
    if row["status"] != "done":
        return ""
    if row.get("awaiting"):
        return "input"
    return "which" if row.get("clarify") else ""


def needs_you(hours: int = 72, limit: int = 20) -> list[dict]:
    """Conversations whose latest turn ended on the operator: a missing input, a "which one?", or a failure."""
    since = datetime.now(timezone.utc) - timedelta(hours=hours)
    if _use_memory():
        with _lock:
            latest: dict[str, dict] = {}
            for t in _mem_tasks:
                if t.get("parent_task_id") or timestamp(t["created_at"]) < since.timestamp():
                    continue
                scope = t.get("conversation_id") or str(t["thread_id"])
                if scope not in latest or timestamp(t["created_at"]) >= timestamp(latest[scope]["created_at"]):
                    latest[scope] = t
            rows = []
            for t in latest.values():
                payload, result = t.get("payload") or {}, t.get("result") or {}
                rows.append({
                    "id": str(t["id"]), "agent": t["target_agent"], "status": t["status"],
                    "created_at": t["created_at"], "source": t.get("source"), "error": t.get("error") or "",
                    "awaiting": (payload.get("objective") or {}).get("awaiting") or "",
                    "clarify": bool(payload.get("clarify")),
                    "text": str(payload.get("text") or "")[:240],
                    "reply": str(result.get("reply") or result.get("text") or "")[:300],
                })
    else:
        with _pg() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """select distinct on (coalesce(conversation_id, thread_id::text))
                              id::text as id, target_agent as agent, status, created_at, source,
                              coalesce(error, '') as error,
                              coalesce(payload->'objective'->>'awaiting', '') as awaiting,
                              payload ? 'clarify' as clarify,
                              left(coalesce(payload->>'text', ''), 240) as text,
                              left(coalesce(result->>'reply', result->>'text', ''), 300) as reply
                       from tasks where parent_task_id is null and created_at > %s
                       order by coalesce(conversation_id, thread_id::text), created_at desc""",
                    (since,),
                )
                rows = [dict(r) for r in cur.fetchall()]
    picked = []
    for row in rows:
        kind = _asks_operator(row)
        if kind:
            row["kind"] = kind
            row["error"] = str(row.get("error") or "")[:160]
            picked.append(row)
    return sorted(picked, key=lambda r: timestamp(r["created_at"]), reverse=True)[:limit]


def memory_snapshot() -> dict:
    """Never publish prompts, signed tool transcripts or private row sets on the debug endpoint."""
    with _lock:
        tasks = []
        for task in _mem_tasks:
            payload = dict(task["payload"])
            payload.pop("checkpoint", None)
            result = task.get("result")
            if task.get("parent_task_id"):
                payload = {k: payload[k] for k in ("owner", "tool", "skill", "safe_retry") if k in payload}
                result = None
            if result:
                result = {k: v for k, v in result.items() if k not in ("dataset", "evidence", "sources", "files")}
            tasks.append({**task, "payload": payload, "result": result})
        return {"tasks": tasks, "events": list(_mem_events)}
