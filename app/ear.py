"""When the speaker breathes, and when the turn is over.

Discord voice and a later phone call both push audio in here. The words are a
separate stream (app/scribe.py). This only decides the timing.
"""

from __future__ import annotations

import io
import math
import wave
from dataclasses import dataclass

RATE = 48_000
CHANNELS = 2
WIDTH = 2
# A breath is not the end of a sentence. The full reply waits this long.
TURN_SILENCE = 1.15


def level(pcm: bytes) -> float:
    if len(pcm) < 2:
        return 0.0
    count = len(pcm) // 2
    total = 0
    for index in range(0, count * 2, 2):
        sample = int.from_bytes(pcm[index : index + 2], "little", signed=True)
        total += sample * sample
    return math.sqrt(total / count)


def wav(pcm: bytes) -> bytes:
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
    kind: str  # "breath" while they are still in the turn, "turn" when they stopped
    wav: bytes = b""


class Ear:
    """A short quiet is a breath. A longer quiet is the end of the turn."""

    def __init__(
        self,
        silence_s: float = TURN_SILENCE,
        min_s: float = 0.35,
        threshold: float = 400,
        breath_s: float = 0.2,
        breath_after: float = 1.1,
    ) -> None:
        self.silence_s = silence_s
        self.min_s = min_s
        self.threshold = threshold
        self.breath_s = breath_s
        self.breath_after = breath_after
        self._pcm = bytearray()
        self._heard = False
        self._quiet = 0.0
        self._gave_breath = False
        self._noise = 80.0

    def opened(self, pcm: bytes) -> bytes:
        """Speech passes through. Steady room noise becomes silence.

        The floor rides the quiet frames. A fan does not open a turn. A second
        voice still does: it is speech, and this is not supposed to delete it.
        """
        if not pcm:
            return pcm
        heard = level(pcm)
        line = max(self.threshold, self._noise * 2.5)
        if heard >= line:
            return pcm
        self._noise = (self._noise * 0.92) + (heard * 0.08)
        return b"\x00" * len(pcm)

    @property
    def spoken_s(self) -> float:
        if not self._heard:
            return 0.0
        total = len(self._pcm) / (RATE * CHANNELS * WIDTH)
        return max(0.0, total - self._quiet)

    def mid_sentence(self) -> bool:
        """They have started, and the quiet is still a pause inside the sentence."""
        return self._heard and self._quiet < self.silence_s

    def push(self, pcm: bytes) -> Moment | None:
        if not pcm:
            return None
        seconds = len(pcm) / (RATE * CHANNELS * WIDTH)
        if level(pcm) >= self.threshold:
            self._heard = True
            self._quiet = 0.0
            self._gave_breath = False
            self._pcm.extend(pcm)
            return None
        if not self._heard:
            return None
        self._quiet += seconds
        self._pcm.extend(pcm)
        if self._quiet >= self.silence_s:
            spoken = self.spoken_s
            raw = bytes(self._pcm)
            self.reset()
            if spoken < self.min_s:
                return None
            return Moment("turn", wav(raw))
        if self._quiet >= self.breath_s and self.spoken_s >= self.breath_after and not self._gave_breath:
            self._gave_breath = True
            return Moment("breath")
        return None

    def reset(self) -> None:
        self._pcm.clear()
        self._heard = False
        self._quiet = 0.0
        self._gave_breath = False
