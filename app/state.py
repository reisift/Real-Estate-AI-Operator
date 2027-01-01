"""Small persistent key/value store.

  claim_once("schedule:roma:lead-management-kpi-qa:2026-12-05")  → True for exactly one caller
  get / put("skill:roma:lead-management-kpi-qa:last", {...})      → day-over-day state for a skill

Postgres table kv_state (created on first use) when the bus is on Postgres; memory otherwise.
"""
from __future__ import annotations

import json
import threading
from typing import Any, Callable

from . import bus

_DDL = """
create table if not exists kv_state (
  key        text primary key,
  value      jsonb,
  updated_at timestamptz not null default now()
)
"""

_lock = threading.Lock()
_mem: dict[str, Any] = {}
_ready = False


def _conn():
    global _ready
    conn = bus._pg()
    if not _ready:
        with conn.cursor() as cur:
            # Look first: Postgres checks CREATE on the schema even for "if not exists", and app
            # roles (Supabase bootcamp_app) usually can't create tables. supabase/schema.sql has it.
            cur.execute("select to_regclass('kv_state') is not null as present")
            if not cur.fetchone()["present"]:
                cur.execute(_DDL)
        conn.commit()
        _ready = True
    return conn


def claim_once(key: str, value: Any = None) -> bool:
    """Atomically record `key`. True only for the first caller, across every process and machine."""
    if bus._use_memory():
        with _lock:
            if key in _mem:
                return False
            _mem[key] = value
            return True
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "insert into kv_state (key, value) values (%s, %s::jsonb) on conflict (key) do nothing returning key",
                (key, json.dumps(value, default=str)),
            )
            won = cur.fetchone() is not None
        conn.commit()
    return won


def get(key: str) -> Any:
    if bus._use_memory():
        with _lock:
            return _mem.get(key)
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("select value from kv_state where key = %s", (key,))
            row = cur.fetchone()
    if not row:
        return None
    value = row["value"]
    return json.loads(value) if isinstance(value, str) else value


def update(key: str, decide: Callable[[Any], tuple[Any, Any]]) -> Any:
    """Read, change and write one key as a single step across every process.

    `decide(old)` returns (new value, result). Keep it fast: no network or model calls."""
    with bus.transaction(f"kv:{key}") as tx:
        old = tx.get(key, lock=True)
        value, result = decide(json.loads(old) if isinstance(old, str) else old)
        tx.put(key, value)
    return result


def keys(prefix: str) -> list[str]:
    """Every stored key that starts with `prefix`. Used to see whether a price book exists for another connection."""
    if bus._use_memory():
        with _lock:
            return [str(key) for key in _mem if str(key).startswith(prefix)]
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute("select key from kv_state where starts_with(key, %s)", (prefix,))
            return [str(row["key"]) for row in cur.fetchall()]


def put(key: str, value: Any) -> None:
    if bus._use_memory():
        with _lock:
            _mem[key] = value
        return
    with _conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                insert into kv_state (key, value, updated_at) values (%s, %s::jsonb, now())
                on conflict (key) do update set value = excluded.value, updated_at = now()
                """,
                (key, json.dumps(value, default=str)),
            )
        conn.commit()
