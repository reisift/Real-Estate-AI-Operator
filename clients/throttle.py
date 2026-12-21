"""
throttle.py — request-pacing and rolling-window rate tracking for DataSift clients.

DataSift Open API limits (per account, two independent buckets):
  - api (account & record operations): 120 req/min, 5,000 req/hr
  - map (SiftMap search & filters):    120 req/min, 5,000 req/hr

Default pacing is 650-850ms (~80 req/min sustained) so a continuous worker stays
under the 5,000/hr cap instead of burning 7,200/hr at 120/min.

RateBudget tracks timestamps in Postgres kv_state (when app.state is available)
so gateway, dispatcher, and CLI processes share one rolling-hour count per bucket
per DataSift account, and stops before exhausting the account's hourly limit
(default soft cap: 4,500/hr).

Background work (inside `background()`) gets a smaller share of each window, so a
long batch never starves the operator's live questions on the same account.
"""

from __future__ import annotations

import hashlib
import logging
import os
import random
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field

_log = logging.getLogger(__name__)

# Share of each window a background job may use. The rest stays free for live chat.
BACKGROUND_SHARE = min(1.0, max(0.1, float(os.environ.get("DATASIFT_BACKGROUND_SHARE", "0.7"))))
# Hourly calls per bucket that background work never touches.
INTERACTIVE_RESERVE_HOUR = max(0, int(os.environ.get("DATASIFT_INTERACTIVE_RESERVE_HOUR", "500")))

_BACKGROUND: ContextVar[bool] = ContextVar("datasift_background", default=False)


@contextmanager
def background():
    """Calls made inside this block are background work and use the smaller share."""
    token = _BACKGROUND.set(True)
    try:
        yield
    finally:
        _BACKGROUND.reset(token)


def is_background() -> bool:
    return _BACKGROUND.get()


def account_id() -> str:
    """A short, one-way id for the DataSift key in use. Never the key itself."""
    for name in ("DATASIFT_API_KEY", "REISIFT_API_KEY"):
        value = (os.environ.get(name) or "").strip()
        if value:
            return hashlib.sha256(value.encode()).hexdigest()[:12]
    return ""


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

    @property
    def per_minute(self) -> float:
        """Most calls one process sends per minute through this pacer."""
        gap_ms = (self.min_ms + self.max_ms) / 2
        return 60_000 / gap_ms if gap_ms > 0 else float("inf")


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
        self._mem: dict[str, list[int]] = {}
        self._warned_fallback = False

    def _key(self, group: str, account: str | None = None) -> str:
        account = account_id() if account is None else account
        return f"datasift:rate:{account}:{group}" if account else f"datasift:rate:{group}"

    def limits(self, *, background: bool | None = None) -> tuple[int, int]:
        """(calls per minute, calls per hour) this kind of work may use in one bucket."""
        if not (is_background() if background is None else background):
            return self.per_minute, self.hour_soft_limit
        return (max(1, int(self.per_minute * BACKGROUND_SHARE)),
                max(1, self.hour_soft_limit - INTERACTIVE_RESERVE_HOUR))

    def _warn_state_fallback(self, op: str, exc: Exception) -> None:
        if not self._warned_fallback:
            self._warned_fallback = True
            _log.warning("[throttle] kv_state %s failed (%s); falling back to per-process rate tracking", op, exc)

    @staticmethod
    def _fresh(raw, now: int) -> list[int]:
        cutoff = now - 3600
        return [int(t) for t in raw or [] if isinstance(t, (int, float)) and int(t) > cutoff]

    def _read(self, group: str, now: int, account: str | None = None) -> list[int]:
        key = self._key(group, account)
        raw = None
        if self.use_state:
            st = _load_state()
            if st is not None:
                try:
                    raw = st.get(key)
                except Exception as exc:
                    self._warn_state_fallback("get", exc)
                    raw = None
        if not isinstance(raw, list):
            raw = self._mem.get(key, [])
        return self._fresh(raw, now)

    def _take(self, key: str, decide):
        """Read, decide and write one bucket as a single step across every process."""
        st = _load_state() if self.use_state else None
        if st is not None and hasattr(st, "update"):
            try:
                return st.update(key, lambda raw: decide(raw if isinstance(raw, list) else self._mem.get(key, [])))
            except Exception as exc:
                self._warn_state_fallback("update", exc)
        with self._lock:
            stamps, outcome = decide(self._mem.get(key, []))
            self._mem[key] = stamps
            return outcome

    def record(self, group: str = "api", *, now: float | None = None, background: bool | None = None,
               account: str | None = None) -> None:
        """Record one outbound request; wait if the minute is full, raise if the hourly soft cap is full."""
        bucket = "map" if group == "map" else "api"
        key = self._key(bucket, account)
        per_minute, per_hour = self.limits(background=background)
        while True:
            ts = int(time.time() if now is None else now)

            def decide(raw, ts=ts):
                stamps = self._fresh(raw, ts)
                if len(stamps) >= per_hour:
                    return stamps, ("hour", len(stamps), max(1, (min(stamps) + 3600) - ts))
                recent = [t for t in stamps if t > ts - 60]
                if len(recent) >= per_minute and now is None:
                    return stamps, ("minute", 0, max(1, (min(recent) + 60) - ts))
                return [*stamps, ts], None

            outcome = self._take(key, decide)
            if outcome is None:
                return
            kind, used, wait_s = outcome
            if kind == "hour":
                raise RateLimitError(bucket, used, per_hour, wait_s)
            # Never sleep while holding the shared row; wait, then ask again.
            time.sleep(min(wait_s, 60))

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
# The map bucket has its own limit, so it gets its own pacer.
DEFAULT_MAP_THROTTLE = Throttle()
DEFAULT_RATE_BUDGET = RateBudget()
