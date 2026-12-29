"""Offline PCM → fake Scribe/WAV → callbacks. Run: python scripts/test_listening.py"""

from __future__ import annotations

import asyncio
import base64
import io
import json
import sys
import threading
import unittest
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import ear, listening, scribe


def frame(level: int) -> bytes:
    return level.to_bytes(2, "little", signed=True) * (listening.FRAME // 2)


VOICE = frame(3000)
OTHER = frame(5000)
QUIET = frame(0)


class Socket:
    """A controllable duplex stream. No connection or credential lookup."""

    def __init__(self, text: str | None, *, drop=False, early=False):
        self.text = text
        self.drop = drop
        self.early = early
        self.audio = bytearray()
        self.events = asyncio.Queue()
        self.sent = asyncio.Event()
        self.committed = asyncio.Event()
        self.closed = asyncio.Event()
        self.reading = False

    def emit(self, kind: str, text: str) -> None:
        self.events.put_nowait(json.dumps({"message_type": kind, "text": text}))

    async def send(self, raw: str) -> None:
        message = json.loads(raw)
        assert message["message_type"] == "input_audio_chunk"
        assert message["sample_rate"] == 48_000
        self.audio.extend(base64.b64decode(message["audio_base_64"]))
        if not self.sent.is_set():
            self.sent.set()
            self.emit("partial_transcript", "partial: do NOT send")
            if self.drop:
                self.events.put_nowait(None)
            if self.early:
                self.emit("committed_transcript", "unfinished")
        if message["commit"]:
            assert not self.committed.is_set()
            self.committed.set()
            if self.text is not None:
                self.emit("committed_transcript", self.text)
                self.emit("committed_transcript", "duplicate")

    async def __aiter__(self):
        self.reading = True
        try:
            while (message := await self.events.get()) is not None:
                yield message
        finally:
            self.reading = False

    async def close(self):
        self.closed.set()


class EarTests(unittest.TestCase):
    def test_legacy_timing_and_lazy_wav(self):
        mic = ear.Ear(silence_s=1, min_s=0.3, breath_after=0.3)
        self.assertEqual(mic.opened(frame(200)), QUIET)
        self.assertEqual(mic.opened(VOICE), VOICE)
        self.assertIsNone(mic.push(VOICE * 20))
        self.assertEqual(mic.push(QUIET * 12).kind, "breath")
        self.assertTrue(mic.mid_sentence())
        self.assertIsNone(mic.push(VOICE * 10))
        with patch.object(ear, "wav", wraps=ear.wav) as encode:
            done = mic.push(QUIET * 50)
            self.assertEqual(done.kind, "turn")
            encode.assert_not_called()
            self.assertTrue(done.wav.startswith(b"RIFF"))
        self.assertFalse(mic.mid_sentence())
        self.assertIsNone(mic.push(QUIET))

    def test_a_normal_voice_on_a_quiet_mic_is_heard_and_room_noise_is_not(self):
        # At 750 this speaker sat in the call and was never heard, with nothing in the log.
        mic = ear.Ear(min_s=listening.ONSET)
        for _ in range(100):
            self.assertIsNone(mic.push(frame(40)))
        for _ in range(25):
            mic.push(frame(500))
        self.assertGreaterEqual(mic.voiced_s, listening.ONSET)
        self.assertEqual(mic.push(QUIET * 60).kind, "turn")
        room = ear.Ear(min_s=listening.ONSET)
        for _ in range(200):
            self.assertIsNone(room.push(frame(250)))
        self.assertEqual(room.voiced_s, 0)

    def test_live_contract_and_keyterms(self):
        params = parse_qs(urlsplit(scribe.URL).query)
        self.assertEqual(params["model_id"], ["scribe_v3_live"])
        self.assertEqual(params["num_channels"], ["2"])
        self.assertEqual(params["audio_format"], ["pcm_48000"])
        self.assertEqual(params["commit_strategy"], ["manual"])
        self.assertIn("Sold Properties", params["keyterms"])
        self.assertIn("DataSift", params["keyterms"])


class ListeningTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.events = []
        self.changed = asyncio.Event()
        self.batch = Mock(return_value="")
        self.connect = self.enterContext(patch.object(scribe.Scribe, "_connect", return_value=None))
        # Don't even import app.config (it normally loads the operator's dotenv).
        self.enterContext(patch.dict(sys.modules, {"app.voice": SimpleNamespace(transcribe=self.batch)}))
        self.listener = listening.Listener(self.callback("start"), self.callback("turn"), self.callback("end"))
        self.addAsyncCleanup(self.listener.close)

    def callback(self, kind):
        async def record(*args):
            self.events.append((kind, *args))
            self.changed.set()

        return record

    async def wait(self, event):
        await asyncio.wait_for(event.wait(), timeout=2)

    async def ended(self, count=1):
        while sum(event[0] == "end" for event in self.events) < count:
            self.changed.clear()
            await self.wait(self.changed)

    def feed(self, pcm, count, user="a"):
        for _ in range(count):
            self.listener.feed(user, pcm)

    def lines(self, user="a"):
        return [event[-1] for event in self.events if event[0] == "turn" and event[1] == user]

    async def test_onset_breath_and_one_rms_per_real_frame(self):
        socket = Socket("How far back?")
        self.connect.return_value = socket
        with patch.object(ear.audioop, "rms", wraps=ear.audioop.rms) as rms:
            self.feed(VOICE, 5)
            self.feed(QUIET, 10)
            self.feed(VOICE, 7)
            await asyncio.sleep(0)
            self.assertFalse(self.events)
            self.connect.assert_not_called()
            self.feed(VOICE, 1)
            await self.wait(socket.sent)
            self.assertEqual([e[0] for e in self.events], ["start"])
            self.feed(QUIET, 25)
            self.feed(VOICE, 25)
            await asyncio.sleep(0)
            self.assertFalse(socket.committed.is_set())
            self.feed(QUIET, 58)
            await self.ended()
            self.assertEqual(rms.call_count, 5 + 10 + 7 + 1 + 25 + 25 + 58)
        self.assertEqual([e[0] for e in self.events], ["start", "turn", "end"])
        self.assertEqual(len({e[1:3] for e in self.events}), 1)
        self.assertEqual(self.lines(), ["How far back?"])
        self.assertTrue(socket.audio.startswith(VOICE * 8 + QUIET * 25 + VOICE * 25))
        self.assertTrue(socket.closed.is_set())
        self.batch.assert_not_called()

    async def test_independent_clocks_and_overlapping_speakers(self):
        a, b = Socket("First"), Socket("Second")
        self.connect.side_effect = [a, b]
        self.feed(VOICE, 10)
        self.feed(OTHER, 10, "b")
        await self.wait(b.sent)
        # No closing packets from A. B is still speaking.
        self.listener._speakers["a"].last_frame -= 1.3
        runner = asyncio.create_task(self.listener.run())
        await self.ended()
        self.assertEqual(self.lines(), ["First"])
        self.assertFalse(b.committed.is_set())
        self.feed(OTHER, 15, "b")
        self.feed(QUIET, 58, "b")
        await self.ended(2)
        self.assertEqual(self.lines("b"), ["Second"])
        self.assertTrue(a.audio.startswith(VOICE * 10))
        self.assertTrue(b.audio.startswith(OTHER * 10))
        self.assertEqual(len({e[2] for e in self.events}), 2)
        await self.listener.close()
        await asyncio.wait_for(runner, 1)

    async def test_timeout_late_commit_and_slow_batch_cannot_reorder_turns(self):
        a, b, again = Socket(None), Socket("Other user"), Socket("Next thought")
        self.connect.side_effect = [a, b, again]
        started, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        threads = []

        def encode(pcm):
            threads.append(threading.get_ident())
            return ear.wav(pcm)

        def batch(audio):
            threads.append(threading.get_ident())
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=2)
            return "Whole first thought"

        self.batch.side_effect = batch
        self.enterContext(patch.object(listening, "wav", encode))
        self.enterContext(patch.object(scribe, "COMMIT_TIMEOUT", 0.03))
        self.feed(VOICE, 15)
        self.listener._speakers["a"].last_frame -= 1.3
        with self.assertLogs("app.listening", "WARNING"):
            self.feed(VOICE, 15)  # A new turn starts before the tick and first fallback.
            self.feed(QUIET, 58)
            await self.wait(started)
        try:
            self.assertTrue(a.closed.is_set())
            a.emit("committed_transcript", "late")
            self.feed(OTHER, 15, "b")
            self.feed(QUIET, 58, "b")
            await self.ended()
            self.assertEqual(self.lines("b"), ["Other user"])
            self.assertFalse(self.lines())
        finally:
            release.set()
        await self.ended(3)
        self.assertEqual(self.lines(), ["Whole first thought", "Next thought"])
        self.assertEqual([e[0] for e in self.events if e[1] == "a"], ["start", "start", "turn", "end", "turn", "end"])
        self.assertEqual(len({e[2] for e in self.events}), 3)
        self.assertEqual(len(threads), 2)
        self.assertNotIn(threading.get_ident(), threads)
        self.batch.assert_called_once()

    async def test_long_turn_with_mixed_live_and_batch_pieces(self):
        first, last = Socket("Check Citrus"), Socket("not Wake.")
        self.connect.side_effect = [first, None, last]
        self.batch.return_value = "for last year,"
        frames = ear.PART_LIMIT // listening.FRAME
        self.feed(VOICE, frames)
        self.feed(OTHER, frames)
        self.feed(VOICE, 200)
        self.assertLessEqual(max(len(part.pcm) for part in self.listener._speakers["a"].parts), ear.PART_LIMIT)
        self.feed(QUIET, 58)
        await self.ended()
        self.assertEqual(self.lines(), ["Check Citrus for last year, not Wake."])
        self.assertEqual([e[0] for e in self.events], ["start", "turn", "end"])
        self.assertEqual(first.audio, VOICE * frames)
        with wave.open(io.BytesIO(self.batch.call_args.args[0]), "rb") as recording:
            self.assertEqual((recording.getframerate(), recording.getnchannels(), recording.getsampwidth()), (48_000, 2, 2))
            self.assertEqual(recording.readframes(recording.getnframes()), OTHER * frames)
        self.assertEqual(last.audio, VOICE * 200 + QUIET * 58)

    async def test_dropped_socket_replays_only_this_piece(self):
        dropped, healthy = Socket(None, drop=True), Socket("Reconnected")
        self.connect.side_effect = [dropped, healthy]
        self.feed(VOICE, 60)
        self.feed(QUIET, 58)
        await self.ended()
        self.assertTrue(dropped.closed.is_set() and healthy.closed.is_set())
        self.assertFalse(dropped.committed.is_set())
        self.assertEqual(healthy.audio, VOICE * 60 + QUIET * 58)
        self.assertEqual(self.lines(), ["Reconnected"])
        self.batch.assert_not_called()

    async def test_early_commit_cannot_trigger_a_turn(self):
        early = Socket(None, early=True)
        self.connect.return_value = early
        self.batch.return_value = "The complete question"
        self.feed(VOICE, 30)
        await self.wait(early.closed)
        self.assertFalse(self.lines())
        with self.assertLogs("app.listening", "WARNING"):
            self.feed(VOICE, 20)
            self.feed(QUIET, 58)
            await self.ended()
        self.assertEqual(self.lines(), ["The complete question"])

    async def test_never_dispatch_a_turn_with_a_missing_piece(self):
        self.enterContext(patch.object(ear, "PART_LIMIT", 20 * listening.FRAME))
        self.connect.side_effect = [Socket("Run"), None, Socket("Another question")]
        self.batch.side_effect = TimeoutError
        with self.assertLogs("app.listening", "WARNING"):
            self.feed(VOICE, 35)
            self.feed(QUIET, 58)
            await self.ended()
        self.assertEqual([e[0] for e in self.events], ["start", "end"])
        self.feed(VOICE, 15)
        self.feed(QUIET, 58)
        await self.ended(2)
        self.assertEqual(self.lines(), ["Another question"])

    async def test_watchdog_and_empty_fallback_release_floor(self):
        blocked = Socket(None)
        self.connect.return_value = blocked
        self.enterContext(patch.object(listening, "LIVE_GRACE", 0.05))
        with self.assertLogs("app.listening", "WARNING"):
            self.feed(VOICE, 15)
            self.feed(QUIET, 58)
            await self.ended()
        self.assertTrue(blocked.closed.is_set())
        self.assertEqual([e[0] for e in self.events], ["start", "end"])
        self.batch.assert_called_once()

    async def test_timed_out_batch_keeps_its_worker_slot_but_not_the_floor(self):
        release = threading.Event()
        self.enterContext(patch.object(listening, "_BATCH_SLOTS", threading.BoundedSemaphore(1)))
        self.enterContext(patch.object(listening, "BATCH_TIMEOUT", 0.05))

        def slow_batch(_audio):
            release.wait(timeout=2)
            return "too late"

        self.batch.side_effect = slow_batch
        try:
            with self.assertLogs("app.listening", "WARNING"):
                self.feed(VOICE, 12)
                self.feed(QUIET, 58)
                await self.ended()
                self.feed(VOICE, 12)
                self.feed(QUIET, 58)
                await self.ended(2)
        finally:
            release.set()
        self.batch.assert_called_once()
        self.assertEqual([e[0] for e in self.events], ["start", "end", "start", "end"])

    async def test_limits_are_per_speaker_and_idle_slots_are_reused(self):
        for i in range(listening.MAX_SPEAKERS + 2):
            self.feed(VOICE, 10, str(i))
        self.assertEqual(len(self.listener._speakers), listening.MAX_SPEAKERS)
        for i in range(listening.MAX_SPEAKERS):
            self.feed(QUIET, 58, str(i))
        await self.ended(listening.MAX_SPEAKERS)
        await asyncio.gather(*(s.worker for s in self.listener._speakers.values()))
        self.feed(OTHER, 12, "new")
        self.assertIn("new", self.listener._speakers)
        with patch.object(ear, "PART_LIMIT", 15 * listening.FRAME), self.assertLogs("app.listening", "WARNING"):
            self.feed(OTHER, 15 * (listening.MAX_PARTS + 1), "new")
        self.assertEqual(len(self.listener._speakers["new"].parts), listening.MAX_PARTS)
        self.feed(QUIET, 58, "new")
        await self.ended(listening.MAX_SPEAKERS + 1)
        self.assertFalse(self.lines("new"))

    async def test_close_discards_words_and_drains_tasks(self):
        tasks = asyncio.all_tasks()
        socket = Socket(None)
        self.connect.return_value = socket
        runner = asyncio.create_task(self.listener.run())
        self.feed(VOICE, 15)
        await self.wait(socket.sent)
        await self.listener.close()
        await self.listener.close()
        await asyncio.wait_for(runner, 1)
        self.feed(VOICE, 15)
        self.assertTrue(socket.closed.is_set())
        self.assertFalse(socket.reading)
        self.assertEqual([e[0] for e in self.events], ["start", "end"])
        self.assertFalse(self.listener._speakers)
        self.assertFalse(asyncio.all_tasks() - tasks)
        self.batch.assert_not_called()

    async def test_concurrent_leave_during_socket_close(self):
        socket = Socket("old room")
        closing, release = asyncio.Event(), asyncio.Event()

        async def handshake():
            closing.set()
            await release.wait()
            socket.closed.set()

        socket.close = handshake
        self.connect.return_value = socket
        self.feed(VOICE, 15)
        self.feed(QUIET, 58)
        await self.wait(closing)
        first = asyncio.create_task(self.listener.close())
        second = asyncio.create_task(self.listener.close())
        try:
            await asyncio.sleep(0)
            await asyncio.sleep(0)
            self.assertFalse(first.done() or second.done())
        finally:
            release.set()
        await asyncio.gather(first, second)
        self.assertTrue(socket.closed.is_set())
        self.assertEqual([e[0] for e in self.events], ["start", "end"])
        self.batch.assert_not_called()

    async def test_callback_failure_then_leave_from_callback(self):
        self.connect.side_effect = [Socket("Test"), Socket("Leave voice")]

        async def on_turn(*args):
            await self.callback("turn")(*args)
            if args[-1] == "Test":
                raise RuntimeError("gateway exception")
            await self.listener.close()

        self.listener._on_turn = on_turn
        with self.assertLogs("app.listening", "WARNING"):
            self.feed(VOICE, 12)
            self.feed(QUIET, 58)
            await self.ended()
        self.feed(VOICE, 12)
        self.feed(QUIET, 58)
        await self.ended(2)
        await asyncio.wait_for(self.listener.close(), 1)
        self.assertEqual([e[0] for e in self.events], ["start", "turn", "end"] * 2)


if __name__ == "__main__":
    unittest.main()
