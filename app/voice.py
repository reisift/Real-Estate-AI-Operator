"""ElevenLabs is the ear and the mouth. The employee still thinks in this repo.

Discord voice and a later phone call both use these two calls. app/ear.py decides
when someone has finished a sentence. app/talk.py is the reply.
"""

from __future__ import annotations

import os
import re

import httpx

from .channels import Room, named_members

JOIN = ("join", "me", "on", "voice")
LEAVE = ("leave", "voice")
TTS = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
TTS_STREAM = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream?output_format=pcm_24000"
STT = "https://api.elevenlabs.io/v1/speech-to-text"
# Flash is the live-conversation model. The slower studio models miss the turn.
MOUTH = "eleven_flash_v2_5"
FRAME = 3840  # 20 ms of 48 kHz stereo, which is what Discord plays
_asides: dict[tuple[str, str], bytes] = {}


def is_join(text: str) -> bool:
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    return words[-len(JOIN) :] == list(JOIN)


def who_joins(room: Room, text: str, listener: str) -> str | None:
    """The employee who should enter the voice channel, or None."""
    if not is_join(text):
        return None
    named = named_members(room, text)
    if named:
        return named[0]
    return listener


def is_leave(text: str) -> bool:
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    return words[-len(LEAVE) :] == list(LEAVE)


def who_leaves(room: Room, text: str, listener: str) -> str | None:
    """The employee who should disconnect, or None."""
    if not is_leave(text):
        return None
    named = named_members(room, text)
    if named:
        return named[0]
    return listener


def voice_id(agent: str = "") -> str:
    """That employee's voice, or the shared one when they don't have their own."""
    specific = os.environ.get(f"ELEVENLABS_VOICE_ID_{(agent or '').upper()}", "").strip()
    return specific or os.environ.get("ELEVENLABS_VOICE_ID", "").strip()


def voice_ready(agent: str = "") -> bool:
    """True when this employee can hear and speak. Text chat does not need this."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    return bool(key and voice_id(agent))


def speak(text: str, agent: str = "") -> bytes | None:
    """MP3 bytes, or None when the key or the voice is not set."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice = voice_id(agent)
    if not key or not voice or not text.strip():
        return None
    response = httpx.post(
        TTS.format(voice=voice),
        headers={"xi-api-key": key, "accept": "audio/mpeg"},
        json={"text": text.strip(), "model_id": MOUTH},
        timeout=30,
    )
    response.raise_for_status()
    return response.content


def transcribe(audio: bytes) -> str:
    """Text from one wav utterance, or empty when the key is missing or nothing was said."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if not key or not audio:
        return ""
    response = httpx.post(
        STT,
        headers={"xi-api-key": key},
        files={"file": ("utterance.wav", audio, "audio/wav")},
        data={"model_id": "scribe_v2", "language_code": "en"},
        timeout=60,
    )
    if response.is_error:
        raise httpx.HTTPStatusError(
            f"ElevenLabs STT {response.status_code}: {(response.text or '')[:200]}",
            request=response.request,
            response=response,
        )
    return str(response.json().get("text") or "").strip()


def _discord_pcm(mono_24k: bytes) -> bytes:
    """24 kHz mono from ElevenLabs, doubled in time and split to a stereo pair."""
    out = bytearray()
    for index in range(0, len(mono_24k) - 1, 2):
        sample = mono_24k[index : index + 2]
        out.extend(sample * 4)
    return bytes(out)


def stream_frames(text: str, agent: str = ""):
    """20 ms stereo frames, in the order the mouth produces them."""
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    voice = voice_id(agent)
    said = (text or "").strip()
    if not key or not voice or not said:
        return
    pending = b""
    ready = bytearray()
    with httpx.stream(
        "POST",
        TTS_STREAM.format(voice=voice),
        headers={"xi-api-key": key},
        json={"text": said, "model_id": MOUTH},
        timeout=30,
    ) as response:
        response.raise_for_status()
        for chunk in response.iter_bytes():
            pending += chunk
            even = len(pending) - (len(pending) % 2)
            if even:
                ready.extend(_discord_pcm(pending[:even]))
                pending = pending[even:]
            while len(ready) >= FRAME:
                yield bytes(ready[:FRAME])
                del ready[:FRAME]
    if ready:
        ready.extend(b"\x00" * (FRAME - len(ready)))
        yield bytes(ready)


def warm_aside(phrase: str, agent: str = "") -> None:
    """A short reaction, rendered once and kept. Playing it later does not wait on the network."""
    key = (phrase, voice_id(agent))
    if key in _asides or not key[1]:
        return
    pcm = b"".join(stream_frames(phrase, agent))
    if pcm:
        _asides[key] = pcm


def aside(phrase: str, agent: str = "") -> bytes:
    return _asides.get((phrase, voice_id(agent)), b"")
