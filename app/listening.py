"""Room-local voice input. Only feed() runs in the Discord packet path."""

from __future__ import annotations

import asyncio
import logging
import math
import threading
import time
from collections import deque
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from uuid import uuid4

from .ear import BYTES_PER_SECOND, THRESHOLD, Ear, level, wav
from .scribe import Scribe

log = logging.getLogger(__name__)
FRAME = BYTES_PER_SECOND // 50  # Discord: 20 ms, 48 kHz, stereo, signed 16-bit
CHUNK = FRAME * 5  # Send 100 ms at a time, not 50 websocket messages per second.
ONSET = 0.16
MAX_SPEAKERS = 4
MAX_PARTS = 6  # Per speaker, including the one being transcribed.
LIVE_GRACE = 3.0
BATCH_TIMEOUT = 8.0
_BATCH_SLOTS = threading.BoundedSemaphore(MAX_SPEAKERS)
FloorCallback = Callable[[str, str], Awaitable[None]]
TurnCallback = Callable[[str, str, str], Awaitable[None]]


def _batch(pcm: bytearray) -> str:
    from .voice import transcribe

    # Cancelling to_thread can't interrupt an HTTP request already in progress.
    # Keep the slot until the real request exits, even after a timeout or move.
    slots = _BATCH_SLOTS
    if not slots.acquire(blocking=False):
        raise TimeoutError("Transcription workers busy")
    try:
        return transcribe(wav(pcm))
    finally:
        slots.release()


@dataclass
class _Turn:
    user_id: str
    utterance_id: str
    started: asyncio.Task
    ended: asyncio.Task | None = None
    words: list[str] = field(default_factory=list)
    failed: bool = False


@dataclass
class _Part:
    """One append-only Ear buffer, shared by the live stream and WAV fallback."""

    turn: _Turn
    pcm: bytearray
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    sealed: asyncio.Event = field(default_factory=asyncio.Event)
    last: bool = False

    def seal(self, *, last: bool) -> None:
        self.last = last
        self.sealed.set()
        self.changed.set()

    async def __aiter__(self) -> AsyncIterator[bytes]:
        # A reconnect starts at offset zero on the same piece, not mid-word.
        offset = 0
        while True:
            available = len(self.pcm) - offset
            if available >= CHUNK or (available and self.sealed.is_set()):
                end = offset + min(CHUNK, available)
                yield bytes(memoryview(self.pcm)[offset:end])
                offset = end
            elif self.sealed.is_set():
                return
            else:
                self.changed.clear()
                await self.changed.wait()


@dataclass
class _Speaker:
    last_frame: float
    ear: Ear = field(default_factory=lambda: Ear(min_s=ONSET))
    turn: _Turn | None = None
    parts: deque[_Part] = field(default_factory=deque)
    worker: asyncio.Task | None = None
    skipping: bool = False


class Listener:
    """One listener per invitation. Call feed on the loop and run alongside it."""

    def __init__(self, on_start: FloorCallback, on_turn: TurnCallback, on_end: FloorCallback) -> None:
        self._on_start = on_start
        self._on_turn = on_turn
        self._on_end = on_end
        self._speakers: dict[str, _Speaker] = {}
        self._closed = asyncio.Event()
        self._shutdown: asyncio.Task | None = None
        self._notifying: set[asyncio.Task] = set()

    def feed(self, user_id: str, pcm: bytes) -> None:
        """Admit one frame. No network, WAV encoding, waits or per-frame tasks."""
        if self._closed.is_set() or not user_id or len(pcm) != FRAME:
            return
        rms = level(pcm)
        now = time.monotonic()
        speaker = self._speakers.get(user_id)
        if speaker is None:
            if rms < THRESHOLD:
                return
            if len(self._speakers) >= MAX_SPEAKERS:
                self._tick(now)
                if len(self._speakers) >= MAX_SPEAKERS:
                    return
            speaker = self._speakers[user_id] = _Speaker(now)
        else:
            self._silence(user_id, speaker, now)
        speaker.last_frame = now
        self._record(user_id, speaker, pcm, rms)

    def _record(self, user_id: str, speaker: _Speaker, pcm: bytes, rms: int) -> None:
        ear = speaker.ear
        moment = ear.push(pcm, rms=rms)
        if speaker.skipping:
            if moment and moment.kind == "turn":
                speaker.skipping = False
            return
        if speaker.turn is None:
            if ear.quiet_s >= 0.06:
                ear.reset()  # Separate clicks and short breaths don't add up to speech.
            if ear.voiced_s < ONSET:
                return
            if len(speaker.parts) >= MAX_PARTS:
                # Do not start halfway through an instruction when capacity returns.
                speaker.skipping = True
                log.warning("Voice backlog full; skipping a turn")
                return
            uid = uuid4().hex
            started = asyncio.create_task(self._notify(self._on_start, user_id, uid))
            speaker.turn = _Turn(user_id, uid, started)
            speaker.parts.append(_Part(speaker.turn, ear.pcm))
            if speaker.worker is None or speaker.worker.done():
                speaker.worker = asyncio.create_task(self._drain(speaker))
            return

        part = speaker.parts[-1]
        if moment and moment.kind == "turn":
            part.seal(last=True)
            speaker.turn = None
        elif moment and moment.kind == "part":
            if len(speaker.parts) >= MAX_PARTS:
                # Never dispatch a truncated instruction. Keep its floor until silence.
                speaker.turn.failed = True
                log.warning("Voice backlog full; discarding incomplete turn")
            elif not speaker.turn.failed:
                part.seal(last=False)
                speaker.parts.append(_Part(speaker.turn, ear.pcm))
        elif len(part.pcm) % CHUNK < len(pcm):
            # Wake the sender only when a frame crosses a 100 ms boundary.
            part.changed.set()

    def _silence(self, user_id: str, speaker: _Speaker, now: float) -> None:
        # Discord stops sending packets in silence. Account for each gap once,
        # including when this speaker resumes before the next timer tick.
        elapsed = now - speaker.last_frame
        if elapsed < 0.06 or not speaker.ear.mid_sentence():
            return
        remaining = speaker.ear.silence_s - speaker.ear.quiet_s
        frames = min(int(elapsed * 50), math.ceil(remaining * 50))
        speaker.last_frame += frames / 50
        self._record(user_id, speaker, bytes(frames * FRAME), 0)

    def _tick(self, now: float) -> None:
        for user_id, speaker in tuple(self._speakers.items()):
            self._silence(user_id, speaker, now)
            if not speaker.parts and not speaker.ear.mid_sentence():
                del self._speakers[user_id]

    async def run(self) -> None:
        """Tick each mic independently, even when another user never stops."""
        try:
            while not self._closed.is_set():
                self._tick(time.monotonic())
                try:
                    async with asyncio.timeout(0.04):
                        await self._closed.wait()
                except TimeoutError:
                    pass
        finally:
            await self.close()

    async def _words(self, part: _Part) -> str:
        # The watchdog starts at the *end* of the piece, not at speech onset.
        live = asyncio.create_task(Scribe().transcribe(part))
        try:
            await part.sealed.wait()
            if part.turn.failed:
                return ""
            async with asyncio.timeout(LIVE_GRACE):
                text = await live
            if text:
                return text
        except Exception as exc:
            log.warning("Live transcription failed: %s", type(exc).__name__)
        finally:
            live.cancel()
            await asyncio.gather(live, return_exceptions=True)
        if self._closed.is_set():
            return ""
        try:
            async with asyncio.timeout(BATCH_TIMEOUT):
                return await asyncio.to_thread(_batch, part.pcm)
        except Exception as exc:
            log.warning("Batch transcription failed: %s", type(exc).__name__)
            return ""

    async def _drain(self, speaker: _Speaker) -> None:
        """FIFO per user; a slow fallback cannot hold another user's floor."""
        while speaker.parts and not self._closed.is_set():
            part = speaker.parts[0]
            turn = part.turn
            if turn.failed:
                await part.sealed.wait()
            else:
                text = (await self._words(part) or "").strip()
                if text:
                    turn.words.append(text)
                else:
                    turn.failed = True
            if part.last:
                await asyncio.shield(turn.started)
                if not turn.failed and not self._closed.is_set():
                    await self._notify(self._on_turn, turn.user_id, turn.utterance_id, " ".join(turn.words))
                await self._end(turn)
            speaker.parts.popleft()

    async def _notify(self, callback, *args: str) -> None:
        current = asyncio.current_task()
        assert current is not None
        self._notifying.add(current)
        try:
            async with asyncio.timeout(10):
                await callback(*args)
        except asyncio.CancelledError:
            if current.cancelling():
                raise
            log.warning("Voice callback was cancelled")
        except Exception as exc:
            log.warning("Voice callback failed: %s", type(exc).__name__)
        finally:
            self._notifying.discard(current)

    async def _end(self, turn: _Turn) -> None:
        if turn.ended is None:
            turn.ended = asyncio.create_task(self._notify(self._on_end, turn.user_id, turn.utterance_id))
        await asyncio.shield(turn.ended)

    async def close(self) -> None:
        """Discard pending words on leave/move. Release even an unfinished floor."""
        current = asyncio.current_task()
        assert current is not None
        if self._shutdown is None:
            self._closed.set()
            self._shutdown = asyncio.create_task(self._release(current))
        elif current in self._notifying:
            # A callback may itself handle "leave voice" during shutdown.
            return
        await asyncio.shield(self._shutdown)

    async def _release(self, current: asyncio.Task) -> None:
        turns = {part.turn.utterance_id: part.turn for speaker in self._speakers.values() for part in speaker.parts}
        tasks = {speaker.worker for speaker in self._speakers.values() if speaker.worker is not None}
        tasks.update(turn.started for turn in turns.values())
        tasks.discard(current)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        await asyncio.gather(*(self._end(turn) for turn in turns.values() if turn.ended is not current))
        self._speakers.clear()
