"""Task bus: enqueue / claim / complete / fail / log.

Postgres (Supabase/Aurora) when DATABASE_URL is set; MEMORY_BUS=1 for local runs.
The memory bus lives in one process, so the Discord gateway runs the dispatcher
in-process when it is on. In the cloud there is no fallback to it: web, worker and
chat call wait_until_ready() or storage_status() and say what's wrong instead.

Column names slack_channel / slack_thread are legacy: they hold the Discord
channel id and the message id to reply to.
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import closing, contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from typing import Any

from . import config, database_url
from . import lookups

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


class StorageUnavailable(RuntimeError):
    """The shared task list can't be used. The message is safe to show: no address, user or password."""


def _use_memory() -> bool:
    if config.DATABASE_REQUIRED:
        return False
    return config.MEMORY_BUS or not config.DATABASE_URL


def _driver(module: str):
    """psycopg is only in the cloud install, so say so when it's missing or won't load."""
    import importlib

    from . import packages

    if why := packages.problem(module):
        raise StorageUnavailable(f"{packages.CLOUD[module]} {why}. The cloud needs requirements-cloud.txt.")
    return importlib.import_module(module)


def _dsn() -> str:
    """DATABASE_URL, or a plain reason it can't work. Never puts the value in the message."""
    url = config.DATABASE_URL.strip()
    if config.MEMORY_BUS and config.DATABASE_REQUIRED:
        raise StorageUnavailable("MEMORY_BUS=1 is only for one computer. In the cloud, set MEMORY_BUS=0.")
    if not url:
        raise StorageUnavailable(
            "DATABASE_URL is empty. In the cloud, add it to the app's secrets. On your own computer, set MEMORY_BUS=1."
        )
    # Postgres also accepts "host=... user=..." form, which only the driver can read.
    if not database_url.KEYWORDS.match(url) and (why := database_url.problem(url)):
        raise StorageUnavailable(f"DATABASE_URL {why}.")
    try:
        settings = _driver("psycopg").conninfo.conninfo_to_dict(url)
    except StorageUnavailable:
        raise
    except Exception:  # noqa: BLE001 - its message can quote the address
        raise StorageUnavailable(
            "DATABASE_URL isn't a valid Postgres address. Copy it again from Supabase → Connect."
        ) from None
    if why := database_url.settings_problem(settings):
        raise StorageUnavailable(f"DATABASE_URL {why}.")
    return url


@contextmanager
def _outages():
    """A refused, lost or timed-out connection becomes StorageUnavailable. Other errors pass through."""
    try:
        yield
    except StorageUnavailable:
        raise
    except Exception as exc:
        psycopg = _driver("psycopg")
        if isinstance(exc, (psycopg.OperationalError, psycopg.InterfaceError)):
            raise StorageUnavailable(_plain(exc)) from None
        raise


def _pg(timeout: int = 5):
    url = _dsn()
    psycopg = _driver("psycopg")

    with _outages():
        return psycopg.connect(url, row_factory=psycopg.rows.dict_row, prepare_threshold=None, connect_timeout=timeout)


def _connection():
    """A small pool per process. Never hold one while doing network or model work."""
    global _pool, _pool_url
    with _lock:
        if _pool is None or _pool_url != config.DATABASE_URL:
            url = _dsn()
            pools, rows = _driver("psycopg_pool"), _driver("psycopg").rows
            if _pool is not None:
                _pool.close()
            _pool_url = config.DATABASE_URL
            _pool = pools.ConnectionPool(
                url, min_size=0, max_size=4, timeout=5, open=True,
                kwargs={"row_factory": rows.dict_row, "prepare_threshold": None, "connect_timeout": 5},
            )
    return _pool.connection()


_REFUSALS = (
    (("password authentication failed", "tenant or user not found", "no password supplied"),
     "it refused the username or password in DATABASE_URL"),
    (("could not translate host", "getaddrinfo", "failed to resolve", "name or service not known"),
     "its address wasn't found. Check DATABASE_URL, and that the project isn't paused or deleted"),
    (("connection refused",), "nothing is answering at that address and port"),
    (("timeout", "timed out"), "it didn't answer in time"),
    (("ssl", "certificate"), "the secure connection failed"),
    (("does not exist",), "that database or user doesn't exist"),
)


def _plain(exc: Exception) -> str:
    """A database error in words that are safe to show. Driver messages can name the host and user."""
    kind, text = type(exc).__name__, str(exc).lower()
    if kind in ("UndefinedTable", "UndefinedColumn"):
        return _OLD_TABLES
    if kind == "InsufficientPrivilege":
        return _NO_RIGHTS
    if kind == "LockNotAvailable":
        return "The database is connected, but something else is holding the team's tables, like an upgrade that's still running."
    why = next((plain for signs, plain in _REFUSALS if any(sign in text for sign in signs)), kind)
    return f"Can't use the database: {why}."


_OLD_TABLES = "The database is connected, but its tables are missing or out of date. Run supabase/schema.sql on it."
_OWN_USER = "\"Your own database user\" in guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md"
_NO_RIGHTS = ("The database is connected, but this user can't read and write the team's tables. "
              f"Copy the address from Supabase → Connect again. If you made this user yourself, see {_OWN_USER}.")
_BLOCKED = ("The database is connected, but its row policies stop this user from reading or saving the team's work. "
            f"Don't loosen a policy to fix this. See {_OWN_USER}.")
_UNSURE = ("The database is connected, but this user's access depends on a row policy with a condition, and this check "
           f"can't test that without writing to your tables. Don't loosen the policy to fix this. See {_OWN_USER}.")
_READ_ONLY = ("The database is connected, but it's read-only, so no work can be saved. "
              "Check the project's disk space, and that DATABASE_URL isn't a read replica.")

# Every column app/bus.py and app/state.py use, by what they do with it.
_USES = {
    "tasks": {
        "SELECT": "id thread_id target_agent source task_type payload status priority result error slack_channel "
                  "slack_thread hop claimed_by attempts created_at claimed_at finished_at cost_usd conversation_id "
                  "parent_task_id retry_key available_at",
        "INSERT": "id thread_id target_agent source task_type payload status result cost_usd finished_at slack_channel "
                  "slack_thread hop priority conversation_id parent_task_id retry_key created_at available_at",
        "UPDATE": "payload status result error priority available_at claimed_by claimed_at finished_at attempts cost_usd",
    },
    "events": {"SELECT": "kind detail", "INSERT": "task_id agent kind detail"},
    "kv_state": {"SELECT": "key value", "INSERT": "key value updated_at", "UPDATE": "value updated_at"},
}
_TABLES = "(to_regclass('tasks')::oid, to_regclass('events')::oid, to_regclass('kv_state')::oid)"
_LIMITS = """select set_config('lock_timeout', '1000', true) as lock_limit,
                    set_config('statement_timeout', '1500', true) as query_limit,
                    current_setting('transaction_read_only') as read_only"""
# An older events.id draws on a sequence the user needs too. An identity column doesn't.
_COLUMNS = f"""select c.relname as name, a.attname as col,
                      has_column_privilege(c.oid, a.attnum, 'SELECT') as "SELECT",
                      has_column_privilege(c.oid, a.attnum, 'INSERT') as "INSERT",
                      has_column_privilege(c.oid, a.attnum, 'UPDATE') as "UPDATE",
                      case when a.attidentity = '' and a.atthasdef then coalesce(has_sequence_privilege(
                        pg_get_serial_sequence(c.oid::regclass::text, a.attname::text), 'USAGE, UPDATE'), true)
                      else true end as numbered
               from pg_class c join pg_attribute a on a.attrelid = c.oid and a.attnum > 0 and not a.attisdropped
               where c.oid in {_TABLES}"""
# A permissive policy with no condition allows nothing. A restrictive one with none refuses nothing.
_ANSWER = """case coalesce(pg_get_expr({}, p.polrelid), (not p.polpermissive)::text)
             when 'true' then 'yes' when 'false' then 'no' else 'unsure' end"""
# With row security on, policies decide which rows this user can read and save. Only a plain true or
# false is certain. Anything else depends on the row, and trying one would be a write.
_POLICIES = f"""select c.relname as name, p.polcmd::text as cmd, p.polpermissive as permissive,
                       {_ANSWER.format("p.polqual")} as existing,
                       {_ANSWER.format("coalesce(p.polwithcheck, p.polqual)")} as saved
                from pg_class c left join pg_policy p on p.polrelid = c.oid and exists (
                  select 1 from unnest(p.polroles) r where case when r = 0 then true else pg_has_role(r, 'USAGE') end)
                where c.oid in {_TABLES} and row_security_active(c.oid)"""
# Which policies count for each verb, and whether they test the rows already there, the rows being saved, or both.
_TESTS = {"SELECT": ("r", ("existing",)), "INSERT": ("a", ("saved",)), "UPDATE": ("w", ("existing", "saved"))}


def _policy_answer(policies: list[dict], verb: str) -> str:
    """"yes", "no" or "unsure": do the row policies let this user do it to any row?

    Postgres's rule: at least one permissive policy has to allow the row, and so does every restrictive one.
    """
    letter, tests = _TESTS[verb]
    mine = [p for p in policies if p["cmd"] in ("*", letter)]
    answers = []
    for test in tests:
        allowed = {p[test] for p in mine if p["permissive"]}
        answers.append("yes" if "yes" in allowed else "unsure" if "unsure" in allowed else "no")
        answers += [p[test] for p in mine if not p["permissive"]]
    return "no" if "no" in answers else "unsure" if "unsure" in answers else "yes"


def _unusable(conn) -> str:
    """Why the team couldn't work on this connection, or "".

    Reads settings and the catalog, then opens each table without reading a row, so a health check
    never writes, logs an event or uses up a sequence number.
    """
    if conn.execute(_LIMITS).fetchone()["read_only"] != "off":
        return _READ_ONLY
    tables: dict[str, dict[str, dict]] = {}
    for row in conn.execute(_COLUMNS).fetchall():
        tables.setdefault(row["name"], {})[row["col"]] = row
    used = [(table, verb, col) for table, verbs in _USES.items() for verb, cols in verbs.items() for col in cols.split()]
    if missing := dict.fromkeys(f"{table}.{col}" if table in tables else table
                                for table, _, col in used if col not in tables.get(table, {})):
        return f"{_OLD_TABLES} Missing: {', '.join(list(missing)[:3])}."
    if (not all(tables[table][col][verb] for table, verb, col in used)
            or not all(row["SELECT"] for row in tables["tasks"].values())  # the bus reads whole task rows
            or not all(row["numbered"] for cols in tables.values() for row in cols.values())):
        return _NO_RIGHTS
    policies: dict[str, list[dict]] = {}  # only the tables where row security applies to this user
    for row in conn.execute(_POLICIES).fetchall():
        policies.setdefault(row["name"], []).append(row)
    answers = {_policy_answer(rows, verb) for table, rows in policies.items() for verb in _USES[table]}
    if answers - {"yes"}:
        return _BLOCKED if "no" in answers else _UNSURE
    for table, verbs in _USES.items():
        conn.execute(f"select {', '.join(verbs['SELECT'].split())} from {table} limit 0")
    return ""


# Fly gives /health five seconds in all.
CHECK_SECONDS = 3.0
_SLOW = "Can't use the database: it didn't answer in time."


class _Check(threading.Thread):
    """One look at the database, off to the side, so a stalled server can't hold up whoever asked."""

    def __init__(self):
        super().__init__(name="storage-check", daemon=True)
        self.until = time.monotonic() + CHECK_SECONDS
        self.why = _SLOW

    def run(self):
        try:
            with closing(_pg(timeout=2)) as conn:  # closing also drops the transaction and its time limits
                wait = conn.wait
                # Give up on this side too: a frozen server never enforces its own limits. This is what
                # ends the thread, so stuck checks can't pile up.
                conn.wait = lambda gen, **how: wait(gen, **{**how, "timeout": max(0.0, self.until - time.monotonic())})
                why = _unusable(conn)
        except StorageUnavailable as exc:
            why = str(exc)
        except Exception as exc:  # noqa: BLE001 - any failure is the answer
            why = _plain(exc)
        self.why = why if time.monotonic() < self.until else _SLOW

    def answer(self) -> str:
        self.join(max(0.0, self.until - time.monotonic()))
        return _SLOW if self.is_alive() else self.why


_check: _Check | None = None
_check_lock = threading.Lock()


def storage_problem() -> str:
    """"" when the team can use the task list, else why not. Answers within CHECK_SECONDS and changes
    nothing. One check runs at a time: anyone else who asks shares it."""
    global _check
    if _use_memory():
        return ""
    try:
        _dsn()  # local, and the first driver import is slow, so neither uses up the time limit
        _driver("psycopg_pool")
    except StorageUnavailable as exc:
        return str(exc)
    with _check_lock:
        if _check is None or not _check.is_alive():
            _check = _Check()
            _check.start()
        check = _check
    return check.answer()


_status_lock = threading.Lock()
_status = (0.0, "")


def storage_status(max_age: float = 15) -> str:
    """storage_problem() for a public health page: many callers, at most one check per max_age seconds.
    Logs each change, because Fly can stop routing to a page that reports itself unhealthy."""
    global _status
    with _status_lock:
        if not _status[0] or time.monotonic() - _status[0] > max_age:
            why = storage_problem()
            if why != _status[1]:
                print(f"[web] NOT READY: {why}" if why else "[web] database connected again", flush=True)
            _status = (time.monotonic(), why)
        return _status[1]


def wait_until_ready(process: str) -> None:
    """Start gate for the worker and chat. Local runs pass straight through.

    Waits instead of exiting: Fly gives up on a machine that keeps crashing, and a database that was
    briefly down should not leave the team off. /health reports the same reason to the deploy.
    """
    if _use_memory():
        return
    wait = 5
    while why := storage_problem():
        print(f"[{process}] NOT STARTED: {why} Checking again in {wait}s.", flush=True)
        time.sleep(wait)
        wait = min(60, wait * 2)
    print(f"[{process}] database connected", flush=True)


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
    limits = lookups.carried(job["payload"], {**payload, "kind": parent["task_type"]})
    limits.pop(lookups.HOLD, None)  # A hold lives on the request itself, where one answer releases all of it.
    child_payload = {
        **job["payload"], **limits, "owner": payload.get("owner", owner), "ancestors": ancestors,
        "operator_id": payload.get("operator_id"), "channel_id": parent["slack_channel"],
        "thread": payload.get("thread"), "room": payload.get("room"), "room_kind": payload.get("room_kind"),
        "delegated": bool(payload.get("delegated") or job["payload"].get("delegated") or target != owner),
        "read_only": bool(restricted or job["task_type"] == "read_objective"),
        "origin": payload.get("origin", parent["source"]),
    }
    from . import lesson_access

    if lesson_access.of(payload):
        lesson_access.keep(child_payload, payload)
        if payload.get("account_id"):
            child_payload.setdefault("account_id", payload["account_id"])
    if lesson_access.COMPANY in payload:
        child_payload[lesson_access.COMPANY] = payload[lesson_access.COMPANY]
    for field in ("standing", "held", "since", "account"):  # The operator's limits, and the account they asked on, hold for whoever does the work.
        if field in payload:
            child_payload[field] = job["payload"].get(field, payload[field])
    if version := payload.get("scope_version"):
        child_payload["dependency_key"] = retry_key
        retry_key = f"{version}:{retry_key}"
    child = tx.insert(
        target, job["task_type"], child_payload, f"agent:{owner}", thread_id=parent["thread_id"],
        slack_channel=parent["slack_channel"], slack_thread=parent["slack_thread"], hop=parent["hop"] + 1,
        priority=WORK, conversation_id=parent["conversation_id"], parent_task_id=str(parent["id"]),
        retry_key=retry_key,
        delay=max(0.0, float(payload[lookups.HOLD]["until"]) - time.time()) if lookups.holding(payload) else 0,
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
    wait = float(parent["payload"][lookups.HOLD]["until"]) - time.time() if lookups.holding(parent["payload"]) else 0
    parent.update(status="pending", priority=priority, attempts=0, available_at=_now(max(0.0, wait)),
                  claimed_at=None, claimed_by=None)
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
    with _outages(), _pg() as conn:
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
