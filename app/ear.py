"""When the speaker breathes, and when the turn is over.

Discord voice and a later phone call both push audio in here. The words are a
separate stream (app/scribe.py). This only decides the timing.
"""

from __future__ import annotations

import audioop
import io
import os
import wave
from dataclasses import dataclass

RATE = 48_000
CHANNELS = 2
WIDTH = 2
BYTES_PER_SECOND = RATE * CHANNELS * WIDTH
# 750 left a normal voice on a quiet mic below the line, and nothing said so. Other people in the
# room are already left out by speaker (discord_audio.Sink), not by loudness.
THRESHOLD = int(os.getenv("VOICE_RMS_THRESHOLD", "400"))
# A breath is not the end of a sentence. The full reply waits this long.
TURN_SILENCE = 1.15
# Prefer a pause after 20s. Split continuous speech well before Scribe's
# automatic commit (~36s), without ending the local turn.
PART_TARGET = 20 * BYTES_PER_SECOND
PART_LIMIT = 24 * BYTES_PER_SECOND


def level(pcm: bytes) -> int:
    return audioop.rms(pcm, WIDTH) if pcm and len(pcm) % WIDTH == 0 else 0


def wav(pcm: bytes | bytearray) -> bytes:
    """Stereo 48 kHz PCM, the shape Discord voice uses, wrapped as wav."""
    buf = io.BytesIO()
    with wave.open(buf, "wb") as handle:
        handle.setnchannels(CHANNELS)
        handle.setsampwidth(WIDTH)
        handle.setframerate(RATE)
        handle.writeframes(pcm)
    return buf.getvalue()


@dataclass
class Moment:
    kind: str  # "breath" or "part" inside the same turn; "turn" only at the end
    pcm: bytes | bytearray = b""

    @property
    def wav(self) -> bytes:
        """For synchronous callers. The listener only encodes on the fallback thread."""
        return wav(self.pcm) if self.pcm else b""


class Ear:
    """A short quiet is a breath. A longer quiet is the end of the turn."""

    def __init__(
        self,
        silence_s: float = TURN_SILENCE,
        min_s: float = 0.35,
        threshold: float = THRESHOLD,
        breath_s: float = 0.2,
        breath_after: float = 1.1,
    ) -> None:
        self.silence_s = silence_s
        self.min_s = min_s
        self.threshold = threshold
        self.breath_s = breath_s
        self.breath_after = breath_after
        self._noise = 80.0
        self.reset()

    def opened(self, pcm: bytes) -> bytes:
        """Speech passes through. Steady room noise becomes silence.

        The floor rides the quiet frames. A fan does not open a turn. A second
        voice still does: it is speech, and this is not supposed to delete it.
        """
        return pcm if not pcm or self._speech(level(pcm)) else bytes(len(pcm))

    def _speech(self, heard: float) -> bool:
        line = max(self.threshold, self._noise * 2.5)
        if heard >= line:
            return True
        self._noise = (self._noise * 0.92) + (heard * 0.08)
        return False

    @property
    def pcm(self) -> bytearray:
        """Append-only for the live reader. A part or turn swaps in a new buffer."""
        return self._pcm

    @property
    def voiced_s(self) -> float:
        return self._voiced / BYTES_PER_SECOND

    @property
    def quiet_s(self) -> float:
        return self._quiet / BYTES_PER_SECOND

    @property
    def spoken_s(self) -> float:
        return (self._total - self._quiet) / BYTES_PER_SECOND

    def mid_sentence(self) -> bool:
        """They have started, and the quiet is still a pause inside the sentence."""
        return self._voiced > 0 and self.quiet_s < self.silence_s

    def push(self, pcm: bytes, *, rms: int | None = None) -> Moment | None:
        if not pcm:
            return None
        size = len(pcm)
        if self._speech(level(pcm) if rms is None else rms):
            # Split *before* the next voiced frame, never into a silent tail.
            part = None
            if len(self._pcm) >= PART_LIMIT or (len(self._pcm) >= PART_TARGET and self.quiet_s >= self.breath_s):
                part = Moment("part", self._pcm)
                self._pcm = bytearray()
            self._voiced += size
            self._total += size
            self._quiet = 0
            self._gave_breath = False
            self._pcm.extend(pcm)
            return part
        if not self._voiced:
            return None
        self._quiet += size
        self._total += size
        self._pcm.extend(bytes(size))
        if self.quiet_s >= self.silence_s:
            turn = Moment("turn", self._pcm) if self.spoken_s >= self.min_s else None
            self.reset()
            return turn
        if self.quiet_s >= self.breath_s and self.spoken_s >= self.breath_after and not self._gave_breath:
            self._gave_breath = True
            return Moment("breath")
        return None

    def reset(self) -> None:
        self._pcm = bytearray()
        self._total = self._voiced = self._quiet = 0
        self._gave_breath = False
