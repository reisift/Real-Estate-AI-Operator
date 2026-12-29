"""Supervise the Fly chat machine's Discord gateways, one OS process per bot."""
from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from dataclasses import dataclass

_STARTUP_SECONDS = 90
_STALL_SECONDS = 30
_STABLE_SECONDS = 300
_MAX_BACKOFF = 60
_SHUTDOWN_SECONDS = 3
_watchdog_armed = False


def arm_watchdog() -> None:
    """Child only. Linux's default alarm action works even if Python holds the GIL."""
    global _watchdog_armed
    signal.signal(signal.SIGALRM, signal.SIG_DFL)
    signal.alarm(_STARTUP_SECONDS)
    _watchdog_armed = True


def heartbeat() -> None:
    """Call every few seconds on the Discord event loop, even while idle or reconnecting."""
    if _watchdog_armed:
        signal.alarm(_STALL_SECONDS)


@dataclass
class _Child:
    name: str
    process: subprocess.Popen | None = None
    started: float = 0
    restart_at: float = 0
    backoff: int = 1

    def tick(self, now: float) -> None:
        """Never wait for one child or its backoff while checking the others."""
        if self.process is not None:
            code = self.process.poll()
            if code is None:
                return
            self.process = None
            if now - self.started >= _STABLE_SECONDS:
                self.backoff = 1
            reason = "heartbeat timeout" if -code == getattr(signal, "SIGALRM", None) else f"exit={code}"
        elif now >= self.restart_at:
            try:
                self.process = subprocess.Popen(
                    [sys.executable, "-m", "app.gateway"],
                    env={**os.environ, "CHAT_AGENT": self.name},
                    start_new_session=True,
                )
            except OSError as exc:
                reason = f"spawn failed ({type(exc).__name__})"
            else:
                self.started = now
                print(f"[supervisor] {self.name} started pid={self.process.pid}", flush=True)
                return
        else:
            return

        self.restart_at = now + self.backoff
        print(f"[supervisor] {self.name} {reason}, restarting in {self.backoff}s", flush=True)
        self.backoff = min(2 * self.backoff, _MAX_BACKOFF)


def _shutdown(children: list[_Child]) -> None:
    # SIGINT lets asyncio.run cancel the gateway. Give all children the same
    # grace window, not one timeout per bot, before Fly stops the machine.
    processes = [child.process for child in children if child.process is not None]
    for process in processes:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
    deadline = time.monotonic() + _SHUTDOWN_SECONDS
    for process in processes:
        try:
            process.wait(timeout=max(0, deadline - time.monotonic()))
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def run(names: tuple[str, ...]) -> None:
    children = [_Child(name) for name in names]
    stopping = False

    def stop(signum, frame):
        nonlocal stopping
        stopping = True

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGINT, signal.SIGTERM)}
    try:
        while not stopping:
            for child in children:
                if stopping:
                    break
                child.tick(time.monotonic())
            if not stopping:
                time.sleep(0.5)
    finally:
        _shutdown(children)
        for sig, handler in previous.items():
            signal.signal(sig, handler)
