"""The lifetime of one Discord invitation. No model or skill runs on this loop."""
from __future__ import annotations

import asyncio
import logging
import queue
import re
import threading
import time
from contextlib import suppress

import discord
from discord.ext import voice_recv

from . import echo, rooms, voice
from .ear import THRESHOLD, TURN_SILENCE, level
from .listening import FRAME, Listener

log = logging.getLogger(__name__)
MAX_FRAMES = 150


class Sink(voice_recv.AudioSink):
    """One bounded queue across the decoder thread boundary, not one callback per packet."""

    def __init__(self, allowed_users: set[str] | None = None):
        super().__init__()
        self.allowed_users = allowed_users
        self.reference: echo.Reference | None = None
        self.filtered = 0
        self.frames = queue.Queue(maxsize=MAX_FRAMES)
        self.overrun = False
        self.last_packet = 0.0
        self.high_water = 0
        self.heard = self.loudest = self.undecrypted = self.turns = 0

    def wants_opus(self):
        return False

    def write(self, user, data):
        uid = getattr(user, "id", None)
        pcm = getattr(data, "pcm", None)
        if not uid or getattr(user, "bot", True) or not pcm or len(pcm) != FRAME:
            return
        if self.allowed_users is not None and str(uid) not in self.allowed_users:
            return
        self.heard += 1
        rms = level(pcm)
        self.loudest = max(self.loudest, rms)
        if self.reference is not None and rms >= THRESHOLD:
            cleaned = self.reference.clean(pcm, rms)
            if cleaned is not pcm:
                self.filtered += 1
            pcm = cleaned
        if self.overrun:
            # Some clients send silence continuously. Only an actual voice should
            # hold the overload fence; these discarded packets never reach Listener.
            if level(pcm) >= THRESHOLD:
                self.last_packet = time.monotonic()
            return
        self.last_packet = time.monotonic()
        try:
            self.frames.put_nowait((str(uid), pcm))
            self.high_water = max(self.high_water, self.frames.qsize())
        except queue.Full:
            # Never splice the beginning and end of a truncated instruction.
            self.overrun = True

    def cleanup(self):
        self.overrun = True

    def summary(self):
        """Counts and loudness only, never words. Tells 'too quiet' from 'could not decrypt'."""
        return (f"mic packets={self.heard} loudest={self.loudest} threshold={THRESHOLD} "
                f"undecrypted={self.undecrypted} turns={self.turns}"
                + (f" echo_filtered={self.filtered}" if self.filtered else ""))


class Playback(discord.AudioSource):
    """Discord pulls frames. Only the producer thread waits on synthesis or backpressure."""

    def __init__(self, item, *, in_room=None):
        self.item = item
        self.reference: echo.Reference | None = None
        self.in_room = in_room
        self.sentences = re.split(r"(?<=[.!?])\s+", item["text"].strip())
        self.delivered = 0
        self.frames = queue.Queue(maxsize=75)
        self.paused = threading.Event()
        self.cancelled = threading.Event()
        self.complete = threading.Event()
        self.ended = threading.Event()
        self.expires = time.monotonic() + rooms.LEASE

    def _put(self, frame):
        while not self.cancelled.is_set():
            try:
                self.frames.put(frame, timeout=0.1)
                return True
            except queue.Full:
                continue
        return False

    def produce(self):
        try:
            for n, sentence in enumerate(self.sentences):
                if self.cancelled.is_set():
                    return
                heard = False
                for frame in voice.stream_frames(sentence, self.item["agent"]):
                    if not self._put(frame):
                        return
                    heard = True
                if not heard or not self._put(n + 1):
                    return
        except Exception as exc:
            log.warning("Voice synthesis interrupted: %s", type(exc).__name__)
        finally:
            self.complete.set()

    def read(self):
        while not self.cancelled.is_set():
            if time.monotonic() >= self.expires or (self.in_room and not self.in_room()):
                # Discord's player thread can outlive a stalled asyncio loop.
                self.cleanup()
                return b""
            if self.paused.is_set():
                return bytes(FRAME)
            try:
                frame = self.frames.get_nowait()
            except queue.Empty:
                return b"" if self.complete.is_set() else bytes(FRAME)
            if isinstance(frame, int):
                # Reached only after Discord consumed the preceding sentence.
                self.delivered = frame
            else:
                if self.reference is not None and len(frame) == FRAME:
                    self.reference.played(self.item["session"], frame)
                return frame
        return b""

    def after(self, error):
        self.ended.set()

    def cleanup(self):
        self.cancelled.set()

    def transcript(self):
        return " ".join(self.sentences[:self.delivered]), " ".join(self.sentences[self.delivered:])


async def connect(channel):
    return await channel.connect(cls=voice_recv.VoiceRecvClient, timeout=20, reconnect=False, self_deaf=False)


class Call:
    """Lease renewal, reconnection, microphone and speaker are tied to this invitation."""

    def __init__(self, channel, connection, link, dispatch, *, allowed_users: set[str] | None = None):
        self.channel = channel
        self.connection = connection
        self.link = link
        self.dispatch = dispatch
        self.allowed_users = allowed_users
        self.reference = echo.for_room(link["room"])
        self._sink: Sink | None = None
        self.listener: Listener | None = None
        self.hearing: asyncio.Task | None = None
        self._player: Playback | None = None
        self.producer: asyncio.Task | None = None
        self.talking: set[str] = set()
        self.fragments: dict[str, tuple[float, str]] = {}
        self.reconnect: asyncio.Task | None = None
        self.retry_at = 0.0
        self.listen_at = 0.0
        self.expires = time.monotonic() + rooms.LEASE

    # Attach both ends to the same room when they are installed. A different
    # bot can own the mic, and either end can be replaced during a call.
    @property
    def sink(self):
        return self._sink

    @sink.setter
    def sink(self, value):
        if value is not None:
            value.reference = self.reference
        self._sink = value

    @property
    def player(self):
        return self._player

    @player.setter
    def player(self, value):
        if value is not None:
            value.reference = self.reference
        self._player = value

    def _in_room(self):
        return bool(self.connection and self.connection.is_connected()
                    and getattr(self.connection.channel, "id", None) == self.channel.id)

    async def _start(self, user, uid):
        self.talking.add(uid)
        if self.player:
            self.player.paused.set()
        await asyncio.to_thread(rooms.speech_start, self.link, user, uid)

    async def _turn(self, user, uid, text):
        if self.sink:
            self.sink.turns += 1
        if time.monotonic() < self.expires and self._in_room() and self.sink and not self.sink.overrun:
            await asyncio.to_thread(self.dispatch, self.link, user, uid, text, self.fragments)

    async def _end(self, user, uid):
        self.talking.discard(uid)
        await asyncio.to_thread(rooms.speech_end, self.link, uid)

    async def _pump(self, sink, listener):
        ticker = asyncio.create_task(listener.run())
        try:
            while not ticker.done() and not sink.overrun and time.monotonic() < self.expires:
                for _ in range(12):
                    try:
                        user, pcm = sink.frames.get_nowait()
                    except queue.Empty:
                        break
                    listener.feed(user, pcm)
                await asyncio.sleep(0.01)
        finally:
            ticker.cancel()
            await asyncio.gather(ticker, return_exceptions=True)
            await listener.close()

    async def _release_mic(self):
        if self.connection and self.connection.is_listening():
            self.connection.stop_listening()
        if self.hearing:
            self.hearing.cancel()
            await asyncio.gather(self.hearing, return_exceptions=True)
        if self.sink:
            print(f"[discord] {self.link['agent']} {self.sink.summary()}", flush=True)
        self.hearing = self.listener = self.sink = None
        self.fragments = {}
        self.talking.clear()

    async def _mic(self, elected):
        if self.sink and self.sink.overrun and elected and self.connection.is_listening():
            if time.monotonic() - self.sink.last_packet < TURN_SILENCE:
                return
            log.warning("%s: dropped an incomplete voice turn after overload", self.link["agent"])
        if self.hearing and (not elected or self.hearing.done() or self.sink.overrun or not self.connection.is_listening()):
            await self._release_mic()
        if elected and not self.hearing:
            self.sink = Sink(allowed_users=self.allowed_users)
            self.listener = Listener(self._start, self._turn, self._end)
            try:
                self.connection.listen(self.sink)
            except Exception as exc:
                self.listen_at = time.monotonic() + 3
                log.warning("Listener unavailable: %s", type(exc).__name__)
                await self._release_mic()
                return
            self.hearing = asyncio.create_task(self._pump(self.sink, self.listener))

    async def _finish(self):
        player = self.player
        if not player:
            return
        player.cleanup()
        if self.connection and not player.ended.is_set():
            self.connection.stop_playing()
        if self.producer:
            self.producer.cancel()
            await asyncio.gather(self.producer, return_exceptions=True)
        # Leave player attached until the outbox confirms; never play it twice on a DB retry.
        await asyncio.to_thread(rooms.played, self.link, player.item, *player.transcript())
        self.player = self.producer = None

    async def _mouth(self, item, pause):
        if self.player:
            self.player.expires = self.expires
            if (not item or item["id"] != self.player.item["id"] or item.get("cut")
                    or self.player.ended.is_set() or self.player.cancelled.is_set()):
                await self._finish()
            elif pause or self.talking:
                self.player.paused.set()
            else:
                self.player.paused.clear()
        elif item and not pause and not self.talking:
            self.player = Playback(item, in_room=self._in_room)
            self.player.expires = self.expires
            if item.get("cut"):
                await self._finish()
                return
            try:
                self.connection.play(self.player, after=self.player.after)
                self.producer = asyncio.create_task(asyncio.to_thread(self.player.produce))
            except Exception:
                await self._finish()
                raise

    async def _repair(self):
        """A slow voice handshake must not stall lease renewal or Discord's heartbeat."""
        if self.connection:
            self.reference.expire(self.link["session"])
            await self._release_mic()
            await self._finish()
            old, self.connection = self.connection, None
            with suppress(Exception):
                await old.disconnect(force=True)
        if self.reconnect and self.reconnect.done():
            attempt, self.reconnect = self.reconnect, None
            self.retry_at = time.monotonic() + 3
            self.connection = attempt.result()
        elif not self.reconnect and time.monotonic() >= self.retry_at:
            self.reconnect = asyncio.create_task(connect(self.channel))

    async def run(self):
        try:
            while True:
                try:
                    self.reference.expire()
                    connected = bool(self.connection and self.connection.is_connected())
                    if connected and self.connection.channel.id != self.channel.id:
                        break  # a move is never permission to speak in the new room
                    sent = time.monotonic()
                    async with asyncio.timeout(rooms.LEASE / 2):
                        status = await asyncio.to_thread(
                            rooms.beat, self.link, listening=connected and sent >= self.listen_at,
                            idle=connected and self.player is None, utterances=tuple(self.talking),
                            progress=(self.player.item["id"], *self.player.transcript()) if self.player else None,
                        )
                    if status.get("expired"):
                        break
                    self.expires = sent + rooms.LEASE
                    if connected and self._in_room():
                        await self._mouth(status["playing"], status["pause"])
                        await self._mic(status["listener"])
                    elif connected:
                        continue  # connection changed during renewal; check for a move before retrying
                    else:
                        await self._repair()
                except Exception as exc:
                    log.warning("%s voice: %s", self.link["agent"], type(exc).__name__)
                    if self.player:
                        self.player.paused.set()
                    if time.monotonic() >= self.expires:
                        break
                await asyncio.sleep(0.25)
        finally:
            await self.close()

    async def close(self):
        self.expires = 0
        if self.reconnect:
            self.reconnect.cancel()
            result, = await asyncio.gather(self.reconnect, return_exceptions=True)
            if not isinstance(result, BaseException):
                self.connection = result
            self.reconnect = None
        if self.player:
            self.player.cleanup()
        try:
            await self._release_mic()
            await self._finish()
        finally:
            self.reference.expire(self.link["session"])
            if self.connection:
                with suppress(Exception):
                    await self.connection.disconnect(force=True)
                self.connection = None
            with suppress(Exception):
                await asyncio.to_thread(rooms.leave, self.link)
