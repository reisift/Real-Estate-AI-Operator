"""
throttle.py — request-pacing and rolling-window rate tracking for DataSift clients.

DataSift Open API limits (per account, two independent buckets):
  - api (account & record operations): 120 req/min, 5,000 req/hr
  - map (SiftMap search & filters):    120 req/min, 5,000 req/hr

Default pacing is 650-850ms (~80 req/min sustained) so a continuous worker stays
under the 5,000/hr cap instead of burning 7,200/hr at 120/min.

RateBudget tracks timestamps in Postgres kv_state (when app.state is available)
so gateway, dispatcher, and CLI processes share one rolling-hour count per bucket,
and stops before exhausting the account's hourly limit (default soft cap: 4,500/hr).
"""

from __future__ import annotations

import logging
import random
import threading
import time
from dataclasses import dataclass, field

_log = logging.getLogger(__name__)


class RateLimitError(RuntimeError):
    """Raised before a call would exceed the tracked DataSift hourly budget."""

    def __init__(self, group: str, used: int, limit: int, retry_after: int):
        self.group = group
        self.used = used
        self.limit = limit
        self.retry_after = max(1, int(retry_after))
        mins = max(1, (self.retry_after + 59) // 60)
        super().__init__(
            f"HTTP 429: DataSift {group} API hourly budget reached ({used}/{limit} calls in the last hour). "
            f"Capacity frees up in ~{mins} min. Batch or schedule the remaining work so other "
            f"API calls on this account aren't locked out."
        )


@dataclass
class Throttle:
    """Enforces a minimum gap between calls, randomized within [min_ms, max_ms]."""

    min_ms: int = 650
    max_ms: int = 850
    _last: float = field(default=0.0, init=False)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False)

    def wait(self) -> None:
        """Block until enough time has passed since the previous call."""
        if self.max_ms <= 0:
            return
        with self._lock:
            now = time.time()
            gap_ms = random.randint(self.min_ms, self.max_ms) if self.max_ms > self.min_ms else self.min_ms
            elapsed_ms = (now - self._last) * 1000
            if elapsed_ms < gap_ms:
                time.sleep((gap_ms - elapsed_ms) / 1000)
            self._last = time.time()


def _load_state():
    try:
        from app import state
        return state
    except Exception:
        return None


class RateBudget:
    """Rolling 1-minute and 1-hour request tracker for DataSift's two API buckets."""

    def __init__(
        self,
        *,
        per_minute: int = 120,
        per_hour: int = 5000,
        hour_soft_limit: int = 4500,
        use_state: bool = True,
    ):
        self.per_minute = per_minute
        self.per_hour = per_hour
        self.hour_soft_limit = hour_soft_limit
        self.use_state = use_state
        self._lock = threading.Lock()
        self._mem: dict[str, list[int]] = {"api": [], "map": []}
        self._warned_fallback = False

    def _key(self, group: str) -> str:
        return f"datasift:rate:{group}"

    def _warn_state_fallback(self, op: str, exc: Exception) -> None:
        if not self._warned_fallback:
            self._warned_fallback = True
            _log.warning("[throttle] kv_state %s failed (%s); falling back to per-process rate tracking", op, exc)

    def _read(self, group: str, now: int) -> list[int]:
        cutoff = now - 3600
        raw = None
        if self.use_state:
            st = _load_state()
            if st is not None:
                try:
                    raw = st.get(self._key(group))
                except Exception as exc:
                    self._warn_state_fallback("get", exc)
                    raw = None
        if not isinstance(raw, list):
            raw = self._mem.get(group, [])
        return [int(t) for t in raw if isinstance(t, (int, float)) and int(t) > cutoff]

    def _write(self, group: str, stamps: list[int]) -> None:
        self._mem[group] = stamps
        if self.use_state:
            st = _load_state()
            if st is not None:
                try:
                    st.put(self._key(group), stamps)
                except Exception as exc:
                    self._warn_state_fallback("put", exc)

    def record(self, group: str = "api", *, now: float | None = None) -> None:
        """Record one outbound request; sleep if per-minute cap is full, raise if hourly soft cap is full."""
        bucket = "map" if group == "map" else "api"
        with self._lock:
            ts = int(time.time() if now is None else now)
            stamps = self._read(bucket, ts)
            if len(stamps) >= self.hour_soft_limit:
                oldest = min(stamps)
                retry_after = max(1, (oldest + 3600) - ts)
                raise RateLimitError(bucket, len(stamps), self.hour_soft_limit, retry_after)

            recent = [t for t in stamps if t > ts - 60]
            if len(recent) >= self.per_minute and now is None:
                wait_s = max(1, (min(recent) + 60) - ts)
                time.sleep(min(wait_s, 60))
                ts = int(time.time())
                stamps = self._read(bucket, ts)

            stamps.append(ts)
            self._write(bucket, stamps)

    def status(self, group: str | None = None, *, now: float | None = None) -> dict:
        """Current rolling-minute and rolling-hour usage for one or both buckets."""
        ts = int(time.time() if now is None else now)
        groups = [group] if group in ("api", "map") else ["api", "map"]
        out = {}
        with self._lock:
            for g in groups:
                stamps = self._read(g, ts)
                used_min = sum(1 for t in stamps if t > ts - 60)
                used_hr = len(stamps)
                next_slot = max(0, (min(stamps) + 3600) - ts) if used_hr >= self.hour_soft_limit else 0
                out[g] = {
                    "used_minute": used_min,
                    "limit_minute": self.per_minute,
                    "used_hour": used_hr,
                    "soft_limit_hour": self.hour_soft_limit,
                    "limit_hour": self.per_hour,
                    "remaining_hour": max(0, self.hour_soft_limit - used_hr),
                    "next_slot_in_seconds": next_slot,
                }
        return out[group] if group in ("api", "map") else out

    def estimate_check(self, group: str, calls_needed: int, *, now: float | None = None) -> str | None:
        """Return a plain-English warning if running `calls_needed` would exceed the hourly soft cap."""
        if calls_needed <= 0:
            return None
        info = self.status(group, now=now)
        if calls_needed <= info["remaining_hour"]:
            return None
        hours = (calls_needed + self.hour_soft_limit - 1) // self.hour_soft_limit
        return (
            f"This needs ~{calls_needed} DataSift {group} API calls, but only {info['remaining_hour']} "
            f"of our {info['soft_limit_hour']}/hr budget remain ({info['used_hour']} used in the last hour; "
            f"hard limit is {info['limit_hour']}/hr). Running it now would lock the account's API until "
            f"the window rolls over — batch and schedule it across ~{max(1, hours)} hour(s) instead."
        )


DEFAULT_THROTTLE = Throttle()
DEFAULT_RATE_BUDGET = RateBudget()
