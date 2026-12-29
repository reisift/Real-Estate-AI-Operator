"""A short in-memory reference of the Discord frames the room actually played.

All bots in this gateway share the room. No microphone history, persisted audio
or model calls. A frame with insufficient evidence of echo passes unchanged.
"""
from __future__ import annotations

import audioop
import math
import threading
import time
from collections import deque
from weakref import WeakValueDictionary

from .ear import RATE, THRESHOLD, WIDTH, level

# Each frame is 20 ms. Keep at most 800 ms of output, including the tail after playback.
_FRAMES = 40
_STEP = 8
_BUDGET = _FRAMES / 50
_rooms: WeakValueDictionary[str, Reference] = WeakValueDictionary()


def for_room(room: str) -> Reference:
    """Called on the gateway loop when an invitation is created."""
    if (current := _rooms.get(room)) is None:
        current = Reference()
        _rooms[room] = current
    return current


def _coarse(frame: bytes) -> bytes:
    mono = audioop.tomono(frame, WIDTH, .5, .5)
    return audioop.ratecv(mono, WIDTH, 1, RATE, RATE // _STEP, None, 1, 6)[0]


class Reference:
    def __init__(self):
        self._recent = deque(maxlen=_FRAMES)
        self._lock = threading.Lock()

    def played(self, session: str, frame: bytes):
        short = _coarse(frame)
        if not any(short):  # findfit needs a nonzero first window. Preserve timing through silence.
            short = b"\x01\x00" * (len(short) // WIDTH)
        with self._lock:
            self._recent.append((time.monotonic(), session, frame, short))

    def expire(self, session: str | None = None):
        """Also run on the room heartbeat, so a muted mic never pins old audio."""
        cutoff = time.monotonic() - _BUDGET
        with self._lock:
            if session is not None:
                self._recent = deque((f for f in self._recent if f[1] != session), maxlen=_FRAMES)
            while self._recent and self._recent[0][0] < cutoff:
                self._recent.popleft()

    def clean(self, pcm: bytes, rms: int) -> bytes:
        """Match delay on a short mono signal, then fit the actual stereo samples.
        Subtract just the matched waveform. An independent voice can still interrupt.
        """
        cutoff = time.monotonic() - _BUDGET
        with self._lock:
            recent = [entry for entry in self._recent if entry[0] >= cutoff]
        if not recent or not rms:
            return pcm
        residual, frame = _subtract(pcm, recent)
        # Keep the input unless the fitted reference explains most of its energy.
        remaining = level(residual)
        if remaining > .60 * rms:
            return pcm
        # A second, quieter path can come from a nearby surface. Search only
        # close to the first delay, and only when the residual could open the mic.
        if remaining >= THRESHOLD:
            reduced, _ = _subtract(residual, recent[max(0, frame - 1):frame + 3])
            if level(reduced) <= .9 * remaining:
                residual = reduced
                remaining = level(residual)
        # Lossy playback and mic encoding leave a faint copy of the speech.
        # Soften that remainder by about 4 dB only for a strong match.
        if remaining < .40 * rms:
            return audioop.mul(residual, WIDTH, .62)
        return residual


def _subtract(pcm: bytes, recent: list) -> tuple[bytes, int]:
    """Remove the best matching copy of the played sound and return its frame."""
    needle = _coarse(pcm)
    if not audioop.rms(needle, WIDTH):
        return pcm, 0
    short = b"".join(e[3] for e in recent)
    offset, _ = audioop.findfit(short, needle)
    # Refine only within one downsampling step either side, in stereo.
    frame_size = len(pcm)
    radius = 2 * WIDTH * _STEP
    start = max(0, offset * radius - radius)
    stop = offset * radius + frame_size + radius
    first = start // frame_size
    data = b"".join(e[2] for e in recent[first:1 + stop // frame_size])
    local = start % frame_size
    window = data[local:local + stop - start]
    if len(window) < frame_size:
        return pcm, 0
    pos, _ = audioop.findfit(window, pcm)
    match = window[pos * WIDTH:pos * WIDTH + frame_size]
    gain = audioop.findfactor(pcm, match)
    if not math.isfinite(gain) or not 0.01 <= abs(gain) <= 2:
        return pcm, 0
    residual = audioop.add(pcm, audioop.mul(match, WIDTH, -gain), WIDTH)
    return residual, (start + pos * WIDTH) // frame_size
