"""Long work in short, resumable steps, for any agent and any activity.

  plan_batch   counts the items for free, then quotes steps, usage and time. Nothing runs.
  start_batch  after the operator approves in a later message, queues the first step.
  batch_chunk  one background task per step: does its slice, saves it, queues the next.
  finish       the last step posts one file with every row, and what failed or stopped.

An Activity says how to count its items, list one slice of them, and do one item. The engine
sizes each step from the shared timing ledger and the activity's rate capacity, so no step comes
near the worker time limit and no model context ever holds the whole job. A step that is
replayed after a lost worker skips the items it already saved.
"""
from __future__ import annotations

import contextlib
import contextvars
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import bus, state, timings

# Each step aims to finish in this many seconds, far under the 15-minute worker limit.
CHUNK_SECONDS = max(30, int(os.environ.get("BATCH_CHUNK_SECONDS", "240")))
# Items worked at once inside one step.
WORKERS = min(8, max(1, int(os.environ.get("BATCH_WORKERS", "2"))))
MAX_ITEMS = max(1, int(os.environ.get("BATCH_MAX_ITEMS", "20000")))
PLAN_TTL = 6 * 3600
MILESTONES = (0.25, 0.5, 0.75)
INDEX = "batch:index"
KEEP = 50
CELL = 300
TOOL_NAMES = frozenset({"plan_batch", "start_batch", "batch_status"})

_APPROVE = re.compile(r"\b(?:yes|yep|yeah|approved?|go ahead|go for it|run it|do it|start it|proceed|confirm(?:ed)?|"
                      r"send it|ok(?:ay)?|sounds good)\b")
_REFUSE = re.compile(r"\b(?:no|not|don'?t|do not|wait|hold|stop|cancel|never|instead|change|smaller|less)\b")


class StopBatch(RuntimeError):
    """The activity cannot go on (out of usage, access refused). Finished items are kept."""


class Pause(RuntimeError):
    """A shared limit is full. The step picks up again after `seconds`."""

    def __init__(self, seconds: float, reason: str):
        super().__init__(reason)
        self.seconds = max(5.0, float(seconds))


@dataclass(frozen=True)
class Activity:
    name: str                                   # ledger name, e.g. "datasift:map-detail"
    label: str                                  # operator words, e.g. "property details"
    skill: str                                  # the installed skill that grants it
    help: str                                   # args the agent passes, for the tool description
    count: Callable[[dict], int]                # free: how many items the args select
    collect: Callable[[dict, int, int], list]   # free: item ids in [offset, offset + limit)
    run_item: Callable[[Any], dict]             # one item's row; may raise StopBatch or Pause
    collect_name: str = ""                      # ledger name of one collect call
    page_size: int = 0                          # items per collect call
    usage_per_item: int = 0                     # metered units per item, at most
    usage_unit: str = ""
    # (items per minute, items left this hour, items per hour) for background work
    capacity: Callable[[], tuple[float, int, int]] | None = None
    context: Callable[[], Any] | None = None    # wraps each item, e.g. the background rate share
    note: Callable[[int], str] | None = None    # what the operator should know before approving


ACTIVITIES: dict[str, Activity] = {}


def register(activity: Activity) -> Activity:
    ACTIVITIES[activity.name] = activity
    return activity


def available(skills: set[str]) -> list[Activity]:
    return [a for a in ACTIVITIES.values() if a.skill in skills]


def _log(msg: str) -> None:
    print(f"[batch] {msg}", file=sys.stderr, flush=True)


def _key(batch_id: str) -> str:
    return f"batch:{batch_id}"


def _turn(payload: dict) -> str:
    return str(payload.get("first_message_id") or payload.get("asked_at") or "")


# ── sizing ────────────────────────────────────────────────────────────────────

def plan(activity: Activity, total: int) -> dict:
    """Steps, workers, usage and time for `total` items, from measured speed and capacity."""
    total = max(0, int(total))
    per_minute, room, per_hour = activity.capacity() if activity.capacity else (math.inf, total, 0)
    rate = min(WORKERS * 60 / max(0.01, timings.per_item(activity.name)), per_minute)
    observed = timings.measured(f"batch:{activity.name}")
    if observed:
        rate = min(60 / max(0.01, float(observed["per_item"])), per_minute)
    rate = max(rate, 0.01)
    seconds = total * 60 / rate
    if activity.page_size:
        pages = math.ceil(total / activity.page_size)
        seconds += pages * timings.per_item(activity.collect_name or f"collect:{activity.name}")
    if per_hour and total > max(0, room):
        # What fits this hour runs now; the rest waits for the rolling hour to free up.
        seconds = max(seconds, (total - max(0, room)) / per_hour * 3600 + max(0, room) * 60 / rate)
    size = max(1, min(total or 1, int(CHUNK_SECONDS * rate / 60)))
    return {
        "activity": activity.name, "label": activity.label, "total": total,
        "chunk_size": size, "chunks": max(1, math.ceil(total / size)), "workers": WORKERS,
        "usage": total * activity.usage_per_item, "usage_unit": activity.usage_unit,
        "seconds": round(seconds), "eta": timings.describe(seconds),
        "per_minute": round(rate, 1),
    }


def _code(plan_id: str, activity: str, args: dict, total: int) -> str:
    raw = f"{plan_id}|{activity}|{json.dumps(args, sort_keys=True, default=str)}|{total}"
    return f"{int(hashlib.sha256(raw.encode()).hexdigest(), 16) % 1_000_000:06d}"


def propose(agent: str, activity_name: str, args: dict, *, limit: int | None, payload: dict) -> dict:
    """Count for free and save a plan. Nothing runs or spends here."""
    activity = ACTIVITIES.get(activity_name)
    if activity is None:
        raise ValueError(f"Unknown activity. Pick one of: {sorted(ACTIVITIES)}")
    if not isinstance(args, dict):
        raise ValueError("args must be an object.")
    found = int(activity.count(args))
    wanted = found if not limit else min(found, int(limit))
    total = min(wanted, MAX_ITEMS)
    if total <= 0:
        return {"ok": False, "error": "Nothing matches that. No plan saved."}
    sized = plan(activity, total)
    plan_id = uuid.uuid4().hex[:10]
    code = _code(plan_id, activity.name, args, total)
    saved = {
        **sized, "id": plan_id, "agent": agent, "args": args, "found": found, "code": code,
        "status": "proposed", "created": time.time(), "turn": _turn(payload),
        "channel": str(payload.get("channel_id") or ""), "thread": payload.get("thread"),
        "operator_id": payload.get("operator_id"),
    }
    state.put(f"batch:plan:{plan_id}", saved)
    out = {
        "ok": True, "plan_id": plan_id, "items": total, "matching": found,
        "steps": sized["chunks"], "per_step": sized["chunk_size"], "at_a_time": sized["workers"],
        "time": sized["eta"], "confirm_code": code,
        "note": ("Nothing ran or was charged. Show the operator this plan in two short lines: how many, "
                 "the usage, the time and the code. Then stop and wait for their OK in a new message."),
    }
    if total < wanted:
        out["capped"] = f"Plans stop at {MAX_ITEMS:,} items. Ask for the rest as a second plan after this one."
    if sized["usage"]:
        out["usage"] = f"up to {sized['usage']:,} {activity.usage_unit}".strip()
    if activity.note:
        with contextlib.suppress(Exception):
            if extra := activity.note(total):
                out["account"] = extra
    return out


# ── approval and start ───────────────────────────────────────────────────────

def approval_problem(heard: str, plan_id: str, payload: dict) -> str:
    """Empty when the operator's own words in this turn approve this saved plan."""
    saved = state.get(f"batch:plan:{plan_id}") if plan_id else None
    if not isinstance(saved, dict):
        return "No saved plan with that id. Size it with plan_batch first."
    if saved["status"] != "proposed":
        return "That plan already started or was replaced."
    if time.time() - saved["created"] > PLAN_TTL:
        return "That plan is old. Size it again with plan_batch so the count and time are current."
    if saved["turn"] and saved["turn"] == _turn(payload):
        return "The operator has to see the plan before approving it. Show it and wait for their next message."
    text = " ".join(str(heard or "").replace("’", "'").casefold().split())
    if saved["code"] in text:
        return ""
    if _APPROVE.search(text) and not _REFUSE.search(text):
        return ""
    return "Not approved yet. Show the plan and wait for a yes, go ahead, or the code."


def start(agent: str, plan_id: str, payload: dict) -> dict:
    """Mark the plan started and queue the first step. Exactly once per plan."""
    def claim(saved):
        if not isinstance(saved, dict) or saved.get("status") != "proposed" or saved.get("agent") != agent:
            return saved, None
        if saved["channel"] and saved["channel"] != str(payload.get("channel_id") or ""):
            return saved, None
        return {**saved, "status": "started"}, saved

    saved = state.update(f"batch:plan:{plan_id}", claim)
    if not saved:
        return {"ok": False, "error": "That plan can't start from here. Size it again with plan_batch."}
    record = {
        "id": plan_id, "activity": saved["activity"], "label": saved["label"], "args": saved["args"],
        "total": saved["total"], "chunk_size": saved["chunk_size"], "chunks": saved["chunks"],
        "workers": saved["workers"], "agent": agent, "channel": saved["channel"], "thread": saved["thread"],
        "operator_id": saved["operator_id"], "status": "running", "next": 1, "done": [], "processed": 0,
        "failed": 0, "posted": [], "started": time.time(), "quoted": saved["seconds"],
    }
    state.put(_key(plan_id), record)
    state.update(INDEX, lambda old: ([*(old or []), plan_id][-KEEP:], None))
    _enqueue(record, 0)
    return {
        "ok": True, "started": plan_id, "items": record["total"], "steps": record["chunks"],
        "time": saved["eta"],
        "note": ("It runs in the background. Tell the operator in one line: started, the time, and that "
                 "progress and the file will post here. Don't wait for it."),
    }


def _enqueue(record: dict, index: int, *, delay: float = 0) -> None:
    bus.enqueue(
        record["agent"], "batch_chunk",
        {"batch": record["id"], "index": index, "safe_retry": True, "operator_id": record["operator_id"],
         "channel_id": record["channel"]},
        "batch", slack_channel=record["channel"] or None, slack_thread=record.get("thread"),
        priority=bus.WORK, delay=delay,
    )


# ── one step ─────────────────────────────────────────────────────────────────

def _cell(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= CELL else value[:CELL] + "…"
    return value


def flatten(row: Any, prefix: str = "", depth: int = 0) -> dict:
    """One CSV row from nested JSON: two levels of names, short lists joined, long ones counted."""
    if not isinstance(row, dict):
        return {prefix or "value": _cell(row)}
    out: dict[str, Any] = {}
    for name, value in row.items():
        col = f"{prefix}.{name}" if prefix else str(name)
        if isinstance(value, dict):
            if depth < 1:
                out.update(flatten(value, col, depth + 1))
            else:
                out[col] = _cell(json.dumps(value, default=str))
        elif isinstance(value, list):
            simple = all(not isinstance(v, (dict, list)) for v in value)
            out[col] = _cell("; ".join(str(v) for v in value[:5])) if simple and len(value) <= 5 else f"{len(value)} items"
        else:
            out[col] = _cell(value)
    return out


def _one(activity: Activity, item: Any) -> dict:
    with activity.context() if activity.context else contextlib.nullcontext():
        return activity.run_item(item)


def _work(activity: Activity, todo: list, workers: int, part: dict) -> tuple[int, StopBatch | None, Pause | None]:
    """Run the items. On a stop or pause, start no new item; the ones running finish and are saved."""
    stop: StopBatch | None = None
    pause: Pause | None = None
    done = 0
    queue = list(todo)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        running: dict = {}
        while queue or running:
            while queue and len(running) < workers and not (stop or pause):
                item = queue.pop(0)
                running[pool.submit(contextvars.copy_context().run, _one, activity, item)] = item
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                item = running.pop(future)
                try:
                    row = future.result()
                except StopBatch as exc:
                    stop = stop or exc
                    continue
                except Pause as exc:
                    pause = pause or exc
                    continue
                except Exception as exc:  # noqa: BLE001 — one bad item never ends the batch
                    part["failed"].append({"id": str(item), "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
                    done += 1
                    continue
                part["rows"].append({"id": str(item), **flatten(row)})
                done += 1
    return done, stop, pause


def run_chunk(agent: str, payload: dict) -> dict:
    """One step. Returns {"text", "files"} for the channel; empty text posts nothing."""
    batch_id, index = str(payload.get("batch") or ""), int(payload.get("index") or 0)
    record = state.get(_key(batch_id))
    if not isinstance(record, dict) or record.get("status") != "running" or record.get("agent") != agent:
        return {"text": ""}
    activity = ACTIVITIES.get(record["activity"])
    if activity is None:
        return _finish(batch_id, "That job's activity is no longer available.")
    part_key = f"{_key(batch_id)}:part:{index}"
    part = state.get(part_key) or {"ids": None, "rows": [], "failed": []}
    started = time.monotonic()
    stop: StopBatch | None = None
    pause: Pause | None = None
    if part["ids"] is None:
        offset = index * record["chunk_size"]
        try:
            part["ids"] = [str(i) for i in activity.collect(record["args"], offset,
                                                             min(record["chunk_size"], record["total"] - offset))]
        except Pause as exc:
            pause = exc
        except Exception as exc:  # noqa: BLE001
            stop = StopBatch(f"listing the items failed ({type(exc).__name__})")
        state.put(part_key, part)
    seen = {r["id"] for r in part["rows"]} | {f["id"] for f in part["failed"]}
    todo = [i for i in part["ids"] or [] if i not in seen]
    done = 0
    if todo and not (stop or pause):
        done, stop, pause = _work(activity, todo, record["workers"], part)
        state.put(part_key, part)
    if done:
        timings.record(f"batch:{activity.name}", time.monotonic() - started, items=done)
    if pause and not stop:
        _enqueue(record, index, delay=pause.seconds)
        first = state.update(_key(batch_id), lambda r: ({**r, "paused": True} if isinstance(r, dict) else r,
                                                        isinstance(r, dict) and not r.get("paused")))
        if first:
            return {"text": f"{record['label'].capitalize()} paused: {pause}. It picks up by itself in "
                            f"{timings.describe(pause.seconds).replace('about ', '')}."}
        return {"text": ""}
    failed = len([f for f in part["failed"] if f["id"] not in seen])
    exhausted = part["ids"] is not None and len(part["ids"]) < min(record["chunk_size"],
                                                                   record["total"] - index * record["chunk_size"])

    def advance(r):
        if not isinstance(r, dict) or r.get("status") != "running":
            return r, None
        r = {**r, "paused": False}
        if index not in r["done"]:
            r["done"] = [*r["done"], index]
            r["processed"] += done
            r["failed"] += failed
        nxt = None
        if not stop and not exhausted and r["next"] < r["chunks"]:
            nxt, r["next"] = r["next"], r["next"] + 1
        last = stop or exhausted or len(r["done"]) >= r["chunks"]
        crossed = [m for m in MILESTONES if r["processed"] >= m * r["total"] and m not in r["posted"]]
        if crossed and not last:
            r["posted"] = [*r["posted"], *crossed]
        return r, {"next": nxt, "last": last, "milestone": bool(crossed), "record": r}

    outcome = state.update(_key(batch_id), advance)
    if outcome is None:
        return {"text": ""}
    if outcome["next"] is not None:
        _enqueue(outcome["record"], outcome["next"])
    if outcome["last"]:
        return _finish(batch_id, str(stop) if stop else "")
    if outcome["milestone"]:
        r = outcome["record"]
        left = (r["total"] - r["processed"]) * timings.per_item(f"batch:{activity.name}")
        return {"text": f"{r['label'].capitalize()}: {r['processed']:,} of {r['total']:,} done. "
                        f"{timings.describe(left).capitalize()} left."}
    return {"text": ""}


def _finish(batch_id: str, stopped: str) -> dict:
    record = state.get(_key(batch_id)) or {}
    rows: list[dict] = []
    failures: list[dict] = []
    for index in range(record.get("chunks", 0)):
        part = state.get(f"{_key(batch_id)}:part:{index}") or {}
        rows.extend(part.get("rows") or [])
        failures.extend(part.get("failed") or [])
    columns: dict[str, None] = {"id": None}
    for row in rows:
        columns.update(dict.fromkeys(row))
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(columns), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    name = f"{record.get('activity', 'batch').split(':')[-1]}-{batch_id[:8]}.csv"
    files = [{"name": name, "content": buffer.getvalue()}] if rows else []
    if failures:
        lines = io.StringIO()
        out = csv.DictWriter(lines, fieldnames=["id", "error"])
        out.writeheader()
        out.writerows(failures)
        files.append({"name": f"failed-{batch_id[:8]}.csv", "content": lines.getvalue()})
    took = timings.describe(time.time() - record.get("started", time.time())).replace("about ", "")
    label, total = record.get("label", "items"), record.get("total", 0)
    if stopped:
        text = f"Stopped after {len(rows):,} of {total:,} {label}: {stopped}."
        text += " What finished is attached." if rows else ""
    else:
        text = f"Done: {len(rows):,} of {total:,} {label} in {took}."
        text += f" {len(failures):,} failed; they're in the second file." if failures else ""
        text += " The file is attached." if rows else ""
    state.update(_key(batch_id), lambda r: ({**(r or {}), "status": "stopped" if stopped else "done",
                                              "finished": time.time(), "rows": len(rows),
                                              "failed": len(failures), "file": name if rows else ""}, None))
    for index in range(record.get("chunks", 0)):
        state.put(f"{_key(batch_id)}:part:{index}", None)
    _log(f"{batch_id} {'stopped' if stopped else 'done'}: {len(rows)} rows, {len(failures)} failed")
    return {"text": text, "files": files}


# ── status and cancel ────────────────────────────────────────────────────────

def status(agent: str, channel: str) -> list[dict]:
    out = []
    for batch_id in reversed(state.get(INDEX) or []):
        r = state.get(_key(batch_id))
        if not isinstance(r, dict) or r.get("agent") != agent or (channel and r.get("channel") != channel):
            continue
        item = {"label": r["label"], "status": r["status"], "done": r["processed"], "of": r["total"],
                "failed": r["failed"]}
        if r["status"] == "running":
            left = (r["total"] - r["processed"]) * timings.per_item(f"batch:{r['activity']}")
            item["time_left"] = timings.describe(left)
            item["paused"] = bool(r.get("paused"))
        out.append(item)
        if len(out) >= 5:
            break
    return out


def cancel(tx, *, agent: str, channel: str) -> int:
    """Stop this agent's running jobs in this channel, inside the caller's transaction."""
    stopped = 0
    ids = tx.get(INDEX) or []
    for batch_id in ids if isinstance(ids, list) else []:
        r = tx.get(_key(batch_id), lock=True)
        r = json.loads(r) if isinstance(r, str) else r
        if isinstance(r, dict) and r.get("status") == "running" and r.get("agent") == agent \
                and r.get("channel") == str(channel or ""):
            tx.put(_key(batch_id), {**r, "status": "cancelled", "finished": time.time()})
            stopped += 1
    return stopped


# ── agent tools ──────────────────────────────────────────────────────────────

def tools(agent_name: str, payload: dict, skills: set[str]) -> list:
    """plan_batch, start_batch and batch_status, for the activities this agent's skills grant."""
    from .skills import Tool

    offered = available(skills)
    if not offered:
        return []
    channel = str(payload.get("channel_id") or "")

    def plan_run(args: dict) -> dict:
        limit = args.get("limit")
        return propose(agent_name, str(args.get("activity") or ""), args.get("args") or {},
                       limit=int(limit) if limit else None, payload=payload)

    def start_run(args: dict) -> dict:
        return start(agent_name, str(args.get("plan_id") or ""), payload)

    def status_run(args: dict) -> dict:
        return {"ok": True, "jobs": status(agent_name, channel)}

    catalog = " ".join(f"{a.name}: {a.label}. {a.help}" for a in offered)
    return [
        Tool(name="plan_batch", skill="", run=plan_run, schema={
            "name": "plan_batch",
            "description": (
                "Size a long job before it runs: counts the items for free, then quotes steps, usage and time. "
                "Use it when one request needs more than one pull or more than a few minutes, like opening "
                "details for the first 2,000 absentee owners in a county. Nothing runs or spends. Show the "
                f"operator the quote and code, then wait for their OK in a new message. Activities: {catalog}"
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "activity": {"type": "string", "enum": sorted(a.name for a in offered)},
                    "args": {"type": "object", "description": "The activity's inputs."},
                    "limit": {"type": "integer", "description": "At most this many items, in list order."},
                },
                "required": ["activity", "args"],
            },
        }),
        Tool(name="start_batch", skill="", run=start_run, schema={
            "name": "start_batch",
            "description": (
                "Start a plan from plan_batch, only after the operator approved it in a later message (yes, "
                "go ahead, or the code). It runs in the background in steps, posts progress here, and "
                "attaches a file at the end."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"plan_id": {"type": "string"}},
                "required": ["plan_id"],
            },
        }),
        Tool(name="batch_status", skill="", run=status_run, schema={
            "name": "batch_status",
            "description": "Progress and time left for long jobs in this channel.",
            "input_schema": {"type": "object", "properties": {}},
        }),
    ]


# ── DataSift activities ──────────────────────────────────────────────────────

def _clients():
    folder = str(Path(__file__).resolve().parents[1] / "clients")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import datasift_account
    import throttle

    return datasift_account, throttle


def _map_query(args: dict) -> Any:
    query = args.get("query", args)
    return json.loads(query) if isinstance(query, str) else query


def _map_count(args: dict) -> int:
    ds, _ = _clients()
    found = ds.Account().map_search(_map_query(args), limit=1)
    if not isinstance(found, dict) or "total" not in found:
        raise ValueError("That search needs a clear place first. Run map-search, settle the area, then plan.")
    return int(found["total"] or 0)


MAP_PAGE = 25


def _map_collect(args: dict, offset: int, limit: int) -> list:
    ds, _ = _clients()
    account, ids, at = ds.Account(), [], offset
    while len(ids) < limit:
        page = account.map_search(_map_query(args), limit=min(MAP_PAGE, limit - len(ids)), offset=at)
        rows = page.get("properties") if isinstance(page, dict) else None
        if not rows:
            break
        ids.extend(str(r["id"]) for r in rows if isinstance(r, dict) and r.get("id"))
        at += len(rows)
    return ids[:limit]


def _map_open(item: Any) -> dict:
    ds, pacing = _clients()
    try:
        opened = ds.Account().map_detail([int(item)], commit=True)
    except pacing.RateLimitError as exc:
        raise Pause(exc.retry_after, "the hourly DataSift API budget is full") from exc
    except ds.DataSiftAuthError as exc:
        raise StopBatch("DataSift rejected the API key") from exc
    except ds.CRMError as exc:
        text = str(exc)
        if ds.OUT_OF_USAGE in text:
            raise StopBatch("the account is out of property usage for the month") from exc
        if "hourly budget reached" in text:
            wait_min = re.search(r"~(\d+) min", text)
            raise Pause(int(wait_min.group(1)) * 60 if wait_min else 600,
                        "the hourly DataSift API budget is full") from exc
        raise
    return opened.get("detail") or opened


def _map_capacity() -> tuple[float, int, int]:
    _, pacing = _clients()
    budget = pacing.DEFAULT_RATE_BUDGET
    per_minute, per_hour = budget.limits(background=True)
    pace = min(per_minute, pacing.DEFAULT_THROTTLE.per_minute, pacing.DEFAULT_MAP_THROTTLE.per_minute)
    used = max(budget.status("api")["used_hour"], budget.status("map")["used_hour"])
    return pace, max(0, per_hour - used), per_hour


def _map_note(total: int) -> str:
    ds, _ = _clients()
    usage = ds.Account().usage_left()
    if not isinstance(usage, dict):
        return ""
    left = usage.get("allowance_left")
    if not isinstance(left, int) and isinstance(usage.get("limit"), int) and isinstance(usage.get("usage"), int):
        left = usage["limit"] - usage["usage"]
    if not isinstance(left, int):
        return ""
    if usage.get("auto_use"):
        return f"{left:,} property usage left this month; Auto-use credits covers the rest."
    if total > left:
        return (f"Only {left:,} property usage left this month. It stops when that runs out unless "
                "Auto-use credits is on in Settings, then Credits.")
    return f"{left:,} property usage left this month."


def _background():
    _, pacing = _clients()
    return pacing.background()


register(Activity(
    name="datasift:map-detail",
    label="property details",
    skill="datasift-account",
    help=("args: {query: the same query you'd pass to map-search (county, state, filters)}. limit: how many, "
          "in SiftMap's list order, e.g. 2000 for 'the first 2,000'."),
    count=_map_count,
    collect=_map_collect,
    run_item=_map_open,
    collect_name="datasift:map-search",
    page_size=MAP_PAGE,
    usage_per_item=1,
    usage_unit="property usage (free if already opened this month)",
    capacity=_map_capacity,
    context=_background,
    note=_map_note,
))
