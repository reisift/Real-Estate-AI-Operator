"""Deferred queue for DataSift tasks that hit the rolling hourly API budget.

When an operator task hits our local DataSift hourly soft cap (or its upfront
batch estimate exceeds remaining hourly calls), it is saved in `kv_state` under
`datasift:rate_queue`.

The dispatcher's scheduler tick calls:
  - `drain()`         → re-enqueues queued tasks once the rolling hour has room
  - `hourly_update()` → at the top of each hour, posts a status update to each
                        channel that still has queued work
"""
from __future__ import annotations

import re
import sys
import uuid
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from clients.throttle import DEFAULT_RATE_BUDGET

from . import bus, chat, origin, state

QUEUE_KEY = "datasift:rate_queue"
DEFAULT_TZ = "America/New_York"

_BUDGET_RE = re.compile(
    r"(?:DataSift\s+(api|map)\s+API\s+hourly\s+budget\s+reached"
    r"|needs\s+~(\d+)\s+DataSift\s+(api|map)\s+API\s+calls.*lock\s+the\s+account's\s+API)",
    re.I | re.S,
)


def _log(msg: str) -> None:
    print(f"[rate_queue] {msg}", file=sys.stderr, flush=True)


def is_budget_error(text: str) -> tuple[str, int] | None:
    """Return (group, calls_needed) if `text` is a DataSift hourly budget block, else None."""
    if not text:
        return None
    m = _BUDGET_RE.search(text)
    if not m:
        return None
    if m.group(1):
        return m.group(1).lower(), 1
    return (m.group(3) or "api").lower(), max(1, int(m.group(2) or 1))


def _read_items(tx) -> list[dict]:
    raw = tx.get(QUEUE_KEY, lock=True)
    if isinstance(raw, str):
        import json
        raw = json.loads(raw)
    return list(raw) if isinstance(raw, list) else []


def list_queue() -> list[dict]:
    items = state.get(QUEUE_KEY)
    return list(items) if isinstance(items, list) else []


def _save_queue(items: list[dict]) -> None:
    state.put(QUEUE_KEY, items)


def _reply_target(task: dict, payload: dict) -> str | None:
    for value in (task.get("slack_thread"), payload.get("reply_to"), payload.get("thread")):
        if value not in (None, ""):
            return str(value)
    return None


def enqueue(task: dict, *, group: str = "api", calls_needed: int = 1, reason: str = "") -> dict:
    """Add a deferred operator task to the DataSift rate queue (deduped by agent+conversation+ask)."""
    payload = dict(task.get("payload") or {})
    ask = str(payload.get("text") or "").strip()
    channel_id = str(task.get("slack_channel") or payload.get("channel_id") or "")
    thread_id = task.get("thread_id")
    slack_thread = _reply_target(task, payload)
    conversation_id = task.get("conversation_id") or ""
    agent = str(task.get("target_agent") or "")

    with bus.transaction(f"kv:{QUEUE_KEY}") as tx:
        items = _read_items(tx)
        for existing in items:
            if (existing.get("agent") == agent
                    and existing.get("conversation_id") == conversation_id
                    and existing.get("ask") == ask):
                return existing

        entry = {
            "id": uuid.uuid4().hex[:10],
            "agent": agent,
            "channel_id": channel_id,
            "thread_id": thread_id,
            "slack_thread": slack_thread,
            "conversation_id": conversation_id,
            "ask": ask,
            "payload": payload,
            "group": "map" if group == "map" else "api",
            "calls_needed": max(1, int(calls_needed)),
            "reason": reason[:300],
            "queued_at": datetime.now(timezone.utc).isoformat(),
        }
        items.append(entry)
        tx.put(QUEUE_KEY, items)
    _log(f"queued {entry['id']} for {agent} ({entry['group']}, ~{entry['calls_needed']} calls)")
    return entry


def cancel(tx=None, *, conversation_id: str, agent: str = "") -> list[dict]:
    """Remove deferred entries for this conversation (and optional agent)."""
    if not conversation_id:
        return []

    def _run(active_tx) -> list[dict]:
        items = _read_items(active_tx)
        removed: list[dict] = []
        remaining: list[dict] = []
        for item in items:
            same_conv = item.get("conversation_id") == conversation_id
            same_agent = not agent or item.get("agent") == agent
            if same_conv and same_agent:
                removed.append(item)
            else:
                remaining.append(item)
        if removed:
            active_tx.put(QUEUE_KEY, remaining)
        return removed

    if tx is not None:
        return _run(tx)
    with bus.transaction(f"kv:{QUEUE_KEY}") as own_tx:
        return _run(own_tx)


def waiting(tx, conversation_id: str) -> list[dict]:
    """This conversation's deferred entries, read under the queue lock."""
    if not conversation_id:
        return []
    return [i for i in _read_items(tx) if i.get("conversation_id") == conversation_id]


def change(tx, entry_id: str, payload: dict | None) -> None:
    """Replace one deferred entry's payload, or drop the entry when `payload` is None."""
    items = _read_items(tx)
    tx.put(QUEUE_KEY, [({**i, "payload": payload} if i.get("id") == entry_id else i) for i in items
                       if payload is not None or i.get("id") != entry_id])


def drain(now: datetime | None = None, *, budget=None) -> list[dict]:
    """Re-enqueue any queued tasks whose DataSift bucket now has enough hourly headroom."""
    tracker = budget or DEFAULT_RATE_BUDGET
    ts = now.timestamp() if isinstance(now, datetime) else None
    fired: list[dict] = []
    with bus.transaction(f"kv:{QUEUE_KEY}") as tx:
        items = _read_items(tx)
        if not items:
            return []
        remaining: list[dict] = []
        for item in items:
            group = item.get("group") or "api"
            needed = max(1, int(item.get("calls_needed") or 1))
            info = tracker.status(group, now=ts)
            from . import lookups

            if lookups.holding(item.get("payload") if isinstance(item.get("payload"), dict) else None):
                remaining.append(item)
            elif info["remaining_hour"] >= needed:
                item_payload = item.get("payload") or {"text": item.get("ask", "")}
                reply_target = item.get("slack_thread")
                if reply_target in (None, "") and isinstance(item_payload, dict):
                    reply_target = item_payload.get("reply_to") or item_payload.get("thread") or None
                task = tx.insert(
                    target_agent=item["agent"],
                    task_type="operator_message",
                    payload=item_payload,
                    source="rate_queue",
                    slack_channel=item.get("channel_id") or None,
                    slack_thread=reply_target,
                    thread_id=item.get("thread_id"),
                    conversation_id=item.get("conversation_id") or None,
                )
                fired.append(task)
                _log(f"dispatched queued {item['id']} -> task={task['id']} ({item['agent']})")
            else:
                remaining.append(item)
        if len(remaining) != len(items):
            tx.put(QUEUE_KEY, remaining)
    return fired


def hourly_update(now: datetime | None = None, *, tz_name: str = DEFAULT_TZ, budget=None) -> list[dict]:
    """At the top of each hour, post a status update to any channel with queued DataSift work."""
    items = list_queue()
    if not items:
        return []
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo(tz_name))
    if local.minute >= 5:
        return []
    claim_key = f"datasift:rate_queue:hourly:{local.strftime('%Y-%m-%d-%H')}"
    if not state.claim_once(claim_key, {"at": now.isoformat(), "count": len(items)}):
        return []

    tracker = budget or DEFAULT_RATE_BUDGET
    st = tracker.status(now=now.timestamp())
    by_channel: dict[str, list[dict]] = {}
    for item in items:
        ch = item.get("channel_id") or ""
        if ch:
            by_channel.setdefault(ch, []).append(item)

    posted: list[dict] = []
    for channel_id, group_items in by_channel.items():
        from . import channels, registry

        agent = next((i["agent"] for i in group_items if i.get("agent")), "") or next(iter(channels.team_members()), "")
        lines = [
            f"Hourly DataSift queue update ({len(group_items)} waiting):",
        ]
        for idx, item in enumerate(group_items, 1):
            queued = item.get("payload") or {}
            written = queued.get("handed_off_by") or "relayed" in queued
            hidden = written and origin.elsewhere({"payload": queued}, queued)
            short_ask = ("queued DataSift task" if hidden else item.get("ask") or "queued DataSift task")
            short_ask = short_ask.replace("\n", " ")[:100]
            lines.append(
                f"{idx}. **{registry.label(item.get('agent') or 'agent')}** — \"{short_ask}\" "
                f"(needs ~{item.get('calls_needed', 1)} {item.get('group', 'api')} calls)"
            )
        lines.append(
            f"Remaining hourly budget: api {st['api']['remaining_hour']}/{st['api']['soft_limit_hour']}, "
            f"map {st['map']['remaining_hour']}/{st['map']['soft_limit_hour']}. "
            "I'll run these automatically as soon as capacity opens and post the results here."
        )
        text = "\n".join(lines)
        chat.post(channel_id, text, agent=agent)
        posted.append({"channel_id": channel_id, "agent": agent, "count": len(group_items), "text": text})
    return posted
