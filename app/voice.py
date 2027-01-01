"""ElevenLabs is the ear and the mouth. The employee still thinks in this repo.

Discord voice and a later phone call both use these two calls. app/ear.py decides
when someone has finished a sentence. app/talk.py is the reply.
"""

from __future__ import annotations

import os
import re

import httpx

from . import registry
from .channels import Room
from .speech import for_mouth

TTS = "https://api.elevenlabs.io/v1/text-to-speech/{voice}"
TTS_STREAM = "https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream?output_format=pcm_24000"
STT = "https://api.elevenlabs.io/v1/speech-to-text"
# Flash is the live-conversation model. The slower studio models miss the turn.
MOUTH = "eleven_flash_v2_5"
FRAME = 3840  # 20 ms of 48 kHz stereo, which is what Discord plays
_asides: dict[tuple[str, str], bytes] = {}


# Discord text controls. Match the whole request: a quoted example, a future
# plan or a question about an invitation must never open a microphone.
_GROUP = {"team", "everyone", "everybody", "all", "y'all", "yall"}
_PLEASE = {"please", "pls", "plz", "kindly"}
_PREFIX = {"hello", "hi", "hey", "yo", "ok", "okay", "alright", "can", "could", "would", "will",
           "you", "u", "both", "just"} | _PLEASE
_VOICE = r"(?:voice(?:[ -]?(?:channel|chat|room|call))?|v ?c)"
_ROOM = rf"(?:(?:the|my|our|this|a) )?(?:current )?(?:discord )?{_VOICE}"
_CALL = r"(?:(?:my|our|the|this) (?:discord )?call|discord call|a call(?= with (?:me|us)\b))"
_PREP = r"(?:in|on|into|onto|to|over (?:to|in|on)|in to|on to|for)"
_ENTER = rf"(?:join|rejoin|enter|(?:do you )?mind joining)(?: (?:me|us))?(?: {_PREP})?"
_MOVE = rf"(?:come|hop|jump|pop|drop|step|get|go|connect|switch|move|meet (?:me|us)) (?:back )?{_PREP}"
_TALK = rf"(?:let'?s (?:talk|chat|speak)|(?:talk|chat|speak) (?:to|with) (?:me|us)) {_PREP}"
_JOIN = re.compile(
    # "No, join me ..." corrects a previous reply. Don't discard a general negation.
    r"(?:(?:no )?i mean(?:t)? |no (?=join (?:me|us) )|i (?:need|want|would like) you to |go ahead and )?"
    rf"(?:(?:let'?s )?(?:come (?:and )?)?(?:{_ENTER}|{_MOVE})|{_TALK}) "
    rf"(?:{_ROOM}|{_CALL})(?: on discord)?"
    r"(?: (?:with (?:me|us)|(?:that )?(?:i'm|i am|we're|we are) (?:in|on)))?"
    r"(?: (?:right now|now|again|too|real quick|for a (?:minute|sec(?:ond)?)))?"
)
_HERE = re.compile(
    rf"(?:i'm|i am|we're|we are) (?:already )?(?:in|on) {_ROOM} (?:now )?"
    r"(?:(?:can|could|would|will) you )?(?:please )?(?:come )?join (?:me|us)"
)
_LEAVE = re.compile(rf"(?:leave|exit|disconnect from|hop off) (?:{_VOICE}|call)")
_HELP = re.compile(
    r"(?:come )?join (?:me|us)|how (?:can|do) i invite you|are you text[ -]only"
    rf"|(?:(?:what are|show me) (?:your |the )?)?{_VOICE}(?: (?:help|commands?))?"
    rf"|(?:(?:do you )?(?:have|do|support|use)|(?:talk|chat|speak) (?:in|on)) {_ROOM}"
    rf"|how does {_ROOM} work"
    rf"|(?:how|why|what|which|are you (?:able|set up) to) .*\b(?:join|leave|invite|get you|summon|connect|hop|jump|switch)\b.*\b{_VOICE}"
)
_COPIES = (
    r"(?:the )?(?:(?:discord )?chat (?:copies|messages|replies|mirroring)"
    r"|discord (?:messages|copies)|text copies|(?:voice )?transcripts?)"
)
_COPY_SWITCH = re.compile(
    rf"(?:turn|switch) (on|off) {_COPIES}|(?:(?:turn|switch) )?{_COPIES} (on|off)|(enable|disable) {_COPIES}"
)
_COPY_DEST = r"(?:in|to|on) (?:the )?(?:discord(?: chat)?|chat)"
_COPY_ON = re.compile(
    rf"(?:start posting|post|send|copy) (?:your |the )?(?:replies|answers|responses) {_COPY_DEST}(?: too)?"
)
_COPY_OFF = re.compile(
    rf"(?:keep it )?voice[ -]only|(?:stop posting|(?:don'?t|do not) post)(?: (?:your )?(?:replies|answers|responses))? {_COPY_DEST}"
    rf"|(?:stop sending|(?:don'?t|do not) send)(?: me)? (?:{_COPIES}|messages {_COPY_DEST})"
    rf"|(?:stop messaging|(?:don'?t|do not) message) me {_COPY_DEST}"
)


def _words(text: str) -> list[str]:
    text = (text or "").casefold().replace("’", "'")
    if len(text) > 320 or re.search(r"""[`"“”‘<>]|(?<!\w)'|'(?!\w)|~~|\|\|""", text):
        return []
    text = re.sub(r"\ball right\b", "alright", text)
    text = re.sub(r"\bim\b", "i'm", text)
    text = re.sub(r"\b(?:vocie|vioce|voise|voic|voce)\b", "voice", text)
    text = re.sub(r"\b(?:all(?: (?:\w+ )?)?of you|the (?:whole |entire )?team|you guys)\b", "everyone", text)
    text = re.sub(r"\b(?:can|could) we(?: please)?\b", "let's", text)
    text = re.sub(r"\b(?:can|could) i get you to\b", "please", text)
    return re.findall(r"\w+(?:['-]\w+)*", text)


def _named_words(text: str) -> tuple[list[str], set[str]]:
    """The words with each agent's name folded into its id, and every id on the team."""
    known = registry.team()
    return registry.fold(_words(text), lambda n: re.findall(r"\w+(?:['-]\w+)*", n), known), set(known.values())


def _command_body(text: str) -> str:
    words, team = _named_words(text)
    addresses = {"and", *team} | _GROUP
    while words and (words[0] in addresses or words[0] in _PREFIX):
        words.pop(0)
    while words and (words[-1] in addresses or words[-1] in _PLEASE or words[-1] == "thanks"):
        words.pop()
    return " ".join(words)


def copy_command(text: str) -> str | None:
    """Only a standalone instruction changes Discord copies. Questions are read-only."""
    body = _command_body(text).removeprefix("let's ")
    body = re.sub(r" for this (?:voice )?(?:call|conversation|session|chat)$", "", body)
    if re.fullmatch(rf"(?:is|are) {_COPIES} (?:on|off|enabled|disabled)|{_COPIES} status", body):
        return "status"
    if switch := _COPY_SWITCH.fullmatch(body):
        return "on" if (switch[1] or switch[2] or switch[3]) in ("on", "enable") else "off"
    if _COPY_OFF.fullmatch(body):
        return "off"
    if _COPY_ON.fullmatch(body):
        return "on"
    return None


def command(text: str) -> str | None:
    """Handle explicit, present-tense requests before normal chat and topic filtering."""
    body = _command_body(text)
    if _JOIN.fullmatch(body) or _HERE.fullmatch(body):
        return "join"
    if body == "leave voice" or _LEAVE.fullmatch(body):
        return "leave"
    if _HELP.fullmatch(body):
        return "help"
    return None


def is_join(text: str) -> bool:
    return command(text) == "join"


def is_leave(text: str) -> bool:
    return command(text) == "leave"


def invitees(room: Room, text: str, *, listener: str | None = None) -> list[str]:
    """Explicit names narrow a group invitation. Never substitute the lead for a nonmember."""
    words, team = _named_words(text)
    named = list(dict.fromkeys(w for w in words if w in team))
    if named:
        return [name for name in named if name in room.members]
    if _GROUP.intersection(words):
        return list(room.members)
    target = listener or room.lead
    return [target] if target in room.members else []


def who_joins(room: Room, text: str, listener: str) -> str | None:
    return next(iter(invitees(room, text, listener=listener)), None) if is_join(text) else None


def who_leaves(room: Room, text: str, listener: str) -> str | None:
    return next(iter(invitees(room, text, listener=listener)), None) if is_leave(text) else None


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
    said = for_mouth(text)
    if not key or not voice or not said.strip():
        return None
    response = httpx.post(
        TTS.format(voice=voice),
        headers={"xi-api-key": key, "accept": "audio/mpeg"},
        json={"text": said.strip(), "model_id": MOUTH},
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
    said = for_mouth(text).strip()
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
