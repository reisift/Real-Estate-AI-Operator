"""Resume the private native trace from a durable job. This module only reads DataSift."""
from datetime import datetime, timezone
import time

import datasift_account as ds
from throttle import account_id
from trace_tags import _number, _uuid


def epoch(text):
    value = datetime.fromisoformat(text.replace("Z", "+00:00"))
    return (value if value.tzinfo else value.replace(tzinfo=timezone.utc)).timestamp()


def _pages(api, path, params, since, date_field):
    rows = []
    for page in range(10):
        payload = api._get(path, {**params, "limit": 100, "offset": page * 100})
        entries = ds._rows(payload)
        if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
            raise ValueError("Unexpected activity or log page.")
        rows.extend(row for row in entries if epoch(row[date_field]) >= since)
        if not payload.get("next") and len(entries) < 100:
            return rows
        if entries and all(epoch(row[date_field]) < since for row in entries):
            return rows
    raise ValueError("Too many pages. Reconcile manually.")


def poll_native(job, *, account=None, now=None):
    """Read once. Store next_check in the private queue. Never resubmit, even after timeout."""
    api = account or ds.Account()
    current = time.time() if now is None else now
    hold = {"state": "reconcile", "complete": False}
    try:
        if not account_id() or job["account"] != account_id():
            return hold
        started = job["started"]
        elapsed = current - started
        expected = dict(zip(job["ids"], job["owners"], strict=True))
        size = len(expected)
        if not 1 <= size == len(job["ids"]) <= 25 or len(set(expected.values())) != size or elapsed < 0:
            return hold
        delay = 15 if elapsed < 120 else 60 if elapsed < 900 else 300

        def wait():
            if elapsed >= 86400:
                return {"state": "timed_out", "complete": False}
            return {"state": "pending", "complete": False, "next_check": min(started + 86400, current + delay)}

        # The submit receipt can have no UUID. The activity is created at submission.
        # Never pick the newest activity alone. Require all owner events to cite the same ID.
        feed = _pages(api, ds.API + "/activity/", {"type": "skip_trace", "ordering": "-created"},
                      started - 2, "created")
        matching = [a for a in feed if a["type"] == "skip_trace" and a["total"] == size
                    and (a["uuid"] == job["activity_id"] if job.get("activity_id")
                         else epoch(a["created"]) <= started + 90)]
        if not matching:
            return wait()
        if len(matching) != 1:
            return hold
        activity = matching[0]
        aid = _uuid(activity["uuid"])
        status = activity["status"].lower()
        if status in {"pending", "queued", "processing", "in_progress", "running"}:
            return wait()
        if status not in {"complete", "completed"} or activity["processed"] != size:
            return hold
        meta = activity["meta"]
        if meta["total_properties"] != size or str(meta["final_cost"]) not in ("0", "0.0", "0.00"):
            return hold
        items = []
        for key, owner in expected.items():
            path = ds.API + "/property/" + _uuid(key) + "/"
            logs = _pages(api, path + "logs/", {}, started - 2, "timestamp")
            events = [r for r in logs if r["event_type"] == "owner.sent.skiptrace"
                      and r["resource"] == _uuid(owner) and r["resource_type"] == "owner"]
            if not events:
                return wait()
            if len(events) != 1:
                return hold
            attrs = events[0]["payload"]["attrs"]
            if attrs["activity"] != aid or not isinstance(attrs["phones"], list):
                return hold
            numbers = sorted({_number(v) for v in attrs["phones"]})
            row = api._get(path)
            if row["uuid"] != key or row["owner"]["uuid"] != owner or row.get("has_pending_owner_update"):
                return hold
            if row["owner"]["skiptraced"] is not True:
                return wait()
            if not set(numbers) <= {_number(p["number"]) for p in row["owner"]["phones"]}:
                return hold
            if not numbers and meta.get("no_result") != size:
                return hold  # mixed empty and email-only outcomes need individual review
            scope = {"account": job["account"], "property": key, "owner": owner,
                     "provider": "DataSift", "activity": aid}
            items.append({"trace_scope": scope, "numbers": numbers, "outcome": "hit" if numbers else "no_hit"})
        return {"state": "completed", "complete": True, "activity_id": aid, "final_cost": meta["final_cost"],
                "items": items}
    except (TypeError, KeyError, ValueError, AttributeError, ds.CRMError, OSError):
        return hold
