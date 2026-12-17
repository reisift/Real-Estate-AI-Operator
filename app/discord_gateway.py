"""Discord: one gateway connection per agent. Started by `python -m app.gateway` when
CHAT_PLATFORM=discord (the default).

Each employee is their own bot:
  DISCORD_BOT_TOKEN_ATLAS
  DISCORD_BOT_TOKEN_DIGGS
  DISCORD_BOT_TOKEN_REED
  DISCORD_BOT_TOKEN_ROMA
  DISCORD_BOT_TOKEN_QUINN

Rooms come from channels.yaml (app/channels.py): the team chat, each agent's own channel,
and shared channels. A room is heard by its first member that has a token, so every message
is enqueued once even when several bots can read the channel.

The operator's messages in a room are held until the channel is quiet for
CHAT_DEBOUNCE_SECONDS (default 4). Each new message from that person pushes the
deadline out. Nothing is sent until the clock runs out, then the burst is one turn.

Message Content intent is required on every bot, plus Read Message History so agents see
the conversation: https://docs.discord.com/developers/reference
"""
from __future__ import annotations

import asyncio
import io
import re
import threading
import time
from dataclasses import dataclass, field

import discord
import discord.ext.voice_recv as voice_recv

from . import config, inbox
from .channels import Room, room_for
from .ear import Ear, level
from .scribe import Scribe
from .talk import conversation_mode, lines


class _TurnStop:
    """True when this voice turn should die. hold keeps a fast read's answer alive."""

    def __init__(self, event: asyncio.Event):
        self.event = event
        self.hold = False

    def __call__(self) -> bool:
        return self.event.is_set() and not self.hold
from .voice import aside, stream_frames, transcribe, voice_ready, warm_aside, who_joins, who_leaves

_ASIDES = ("mm-hmm", "yeah", "uh-huh", "okay")
_NOT_A_TURN = {
    "mm-hmm", "mm hmm", "mhm", "mm", "yeah", "yea", "yep", "right",
    "uh", "um", "uh-huh", "uh huh", "ah", "hmm", "ok", "okay",
}
_STOP_VERB = r"(?:stop(?:\s+talking)?|quiet|shut\s+up|cancel|enough)"
# The line stopped on a word that needs another word. They are still in the sentence.
_OPEN_END = re.compile(
    r"\b(?:and|or|but|so|because|if|when|that|the|a|an|to|of|for|with|about|like|um|uh|just|our|your|my|their|you know)\s*$",
    re.I,
)


def _agent_stop_names() -> dict[str, str]:
    """Spoken name → agent folder name. Live bots + every agents/ folder (new hires included)."""
    names: dict[str, str] = {}
    for folder in config.DISCORD_AGENTS:
        names[folder.lower()] = folder
    for folder, bot in _bots.items():
        names[folder.lower()] = folder
        display = (getattr(bot, "agent_name", "") or folder).lower()
        names[display] = folder
    try:
        from .registry import load_agents

        for folder, agent in load_agents().items():
            names[folder.lower()] = folder
            display = (agent.display_name or "").strip().lower()
            if display:
                names[display] = folder
    except Exception:
        pass
    return names


def _stop_targets(heard: str, *, busy: bool = False) -> set[str] | None:
    """None = not a stop. Empty set = stop whoever is talking here. Else named agents.

    Applies to every agent now and any new agent under agents/ — names are not hardcoded.
    Bare \"stop\" only counts when someone is mid-reply (busy), so \"stop by the house\" is safe.
    """
    text = heard or ""
    roster = _agent_stop_names()
    if roster:
        alts = "|".join(re.escape(n) for n in sorted(roster, key=len, reverse=True))
        named = re.compile(
            rf"(?:"
            rf"\b(?:hey\s+)?(?P<who>{alts})\b[\s,.]{{0,16}}(?:please\s+)?{_STOP_VERB}\b"
            rf"|\b{_STOP_VERB}\b[\s,.]{{0,16}}(?:please\s+)?(?P<who2>{alts})\b"
            rf")",
            re.I,
        )
        match = named.search(text)
        if match:
            spoken = (match.group("who") or match.group("who2") or "").lower()
            folder = roster.get(spoken)
            return {folder} if folder else set()
    # "Stop." / "Stop. Stop." is a stop even when she is only posting in the background.
    if re.fullmatch(
        r"(?:stop|quiet|enough|cancel)(?:[\s,.!]*(?:stop|quiet|enough|cancel))*[\s,.!]*",
        text.strip(),
        re.I,
    ):
        return set()
    # Explicit stop phrases always; bare \"stop\" only while an agent is busy.
    if re.search(
        r"\b(?:stop\s+talking|be\s+quiet|that'?s\s+enough|never\s*mind|cancel\s+that)\b",
        text,
        re.I,
    ):
        return set()
    if busy and re.search(r"\bstop\b", text, re.I):
        return set()
    return None


def _worth_saying(text: str) -> bool:
    stripped = (text or "").strip()
    if re.fullmatch(r"\[[^\]]+\]", stripped):
        return False
    words = re.findall(r"[a-z0-9']+", stripped.lower())
    if not words:
        return False
    if len(words) == 1 and words[0] in _NOT_A_TURN:
        return False
    return True


def _line_open(text: str) -> bool:
    """True when the words stop in the middle of a thought."""
    stripped = (text or "").strip()
    if not _worth_saying(stripped):
        return False
    if stripped.endswith(("...", ",", ";", ":", "—", "-")):
        return True
    return _OPEN_END.search(stripped) is not None


# Discord user id → agent name, filled as each bot comes online.
# Used so @Atlas / @Diggs in #general route like typing the name.
_bot_user_ids: dict[int, str] = {}
# Agent name → the live bot, so the room listener can send another employee into voice.
_bots: dict[str, AgentBot] = {}


def listener(room: Room) -> str | None:
    """The one bot that enqueues this room's messages."""
    for name in room.members:
        if config.DISCORD_BOT_TOKENS.get(name):
            return name
    return None


def _channel_name(channel: discord.abc.GuildChannel | discord.Thread) -> str:
    parent = getattr(channel, "parent", None)
    named = parent if isinstance(channel, discord.Thread) and parent is not None else channel
    return (getattr(named, "name", "") or "").lstrip("#").lower()


def _operator_text(message: discord.Message) -> str:
    """Replace <@bot> mentions with agent names so #general routing can see them."""
    text = message.content or ""
    for user in message.mentions:
        agent = _bot_user_ids.get(user.id)
        if not agent:
            continue
        text = text.replace(f"<@{user.id}>", f"@{agent}").replace(f"<@!{user.id}>", f"@{agent}")
    return text


@dataclass
class _Burst:
    channel_id: str
    room: Room
    messages: list[tuple[str, str]] = field(default_factory=list)
    ready_at: float = 0.0
    task: asyncio.Task | None = None


# One burst per channel per person, so two people typing don't share a clock.
_bursts: dict[tuple[str, int], _Burst] = {}


async def _flush_later(key: tuple[str, int]) -> None:
    """Sleep until this burst's deadline. A newer message moves the deadline; this loop waits again."""
    while True:
        burst = _bursts.get(key)
        if burst is None:
            return
        wait = burst.ready_at - time.monotonic()
        if wait > 0:
            await asyncio.sleep(wait)
            continue
        burst = _bursts.get(key)
        if burst is None:
            return
        if burst.ready_at > time.monotonic():
            continue
        _bursts.pop(key, None)
        inbox.dispatch(
            burst.room,
            burst.channel_id,
            burst.messages,
            reply_to=burst.messages[-1][0],
            source="discord",
        )
        return


class AgentBot(discord.Client):
    def __init__(self, agent_name: str, *, intents: discord.Intents) -> None:
        super().__init__(intents=intents)
        self.agent_name = agent_name
        self._pcm: asyncio.Queue[bytes] = asyncio.Queue()
        self._ear = Ear()
        self._scribe = Scribe()
        self._hear_task: asyncio.Task | None = None
        self._keep_task: asyncio.Task | None = None
        self._replying = False
        self._greeting = False
        self._next: tuple[str, bytes] | None = None
        self._breath = False
        self._cut = asyncio.Event()
        self._last_aside = 0.0
        self._since_aside = 0.0
        self._hot = 0.0
        self._deaf_until = 0.0
        self._training = False
        self._practice: list[dict] = []
        self._talk: list[dict] = []
        self._last_heard = ""
        self._pending = ""
        self._pending_wav = b""
        self._pending_at = 0.0
        self._aside_i = 0
        self._sat = False
        self._setup_note = False
        self._unsetup = 0.0
        self._away = False
        self._pkt = 0
        _bots[agent_name] = self

    async def on_ready(self) -> None:
        if self.user is not None:
            _bot_user_ids[self.user.id] = self.agent_name
        names = ", ".join(sorted(g.name for g in self.guilds)) or "(not in a server yet)"
        print(f"[discord] {self.agent_name} is {self.user} in: {names}", flush=True)
        voices = [repr(channel.name) for guild in self.guilds for channel in guild.voice_channels]
        print(f"[discord] {self.agent_name} voice rooms: {', '.join(voices) or '(none)'}", flush=True)
        named = self._voice_named()
        if named is not None:
            # on_ready must return. The voice handshake is other gateway events.
            asyncio.create_task(self.sit(named, greet=True))

    def _voice_named(self) -> discord.VoiceChannel | None:
        """The voice channel with this employee's name. That is the room he sits in."""
        for guild in self.guilds:
            for channel in guild.voice_channels:
                if _channel_name(channel) == self.agent_name:
                    return channel
        return None

    def _text_for(self, voice: discord.VoiceChannel) -> discord.abc.Messageable:
        name = _channel_name(voice)
        for channel in voice.guild.text_channels:
            if _channel_name(channel) == name:
                return channel
        return voice

    async def sit(self, channel: discord.VoiceChannel, *, greet: bool) -> None:
        """Join that voice room and listen. A phone call later uses the same reply, not this join."""
        import discord.ext.voice_recv as voice_recv

        self._away = False
        label = self.agent_name.capitalize()
        print(f"[discord] {self.agent_name} joining voice #{channel.name}", flush=True)
        try:
            if self.voice_clients:
                voice = self.voice_clients[0]
                if getattr(voice.channel, "id", None) != channel.id:
                    await voice.move_to(channel)
            else:
                voice = await channel.connect(
                    cls=voice_recv.VoiceRecvClient, timeout=20.0, reconnect=False, self_deaf=False
                )
            if not voice.is_listening():
                voice.listen(_Sink(self))
        except Exception as exc:
            print(f"[discord] voice {self.agent_name} join failed: {type(exc).__name__}: {exc}", flush=True)
            return
        try:
            await self._scribe.open()
        except Exception as exc:
            print(f"[discord] voice {self.agent_name} live ear failed: {type(exc).__name__}", flush=True)
        if self._hear_task is None or self._hear_task.done():
            self._hear_task = asyncio.create_task(self._hear(channel))
        if self._keep_task is None or self._keep_task.done():
            self._keep_task = asyncio.create_task(self._keep(channel))
        asyncio.create_task(self._warm())
        print(f"[discord] {self.agent_name} listening in voice #{channel.name}", flush=True)
        if greet and not self._sat:
            self._sat = True
            await self._say(channel, f"{label} here. I can hear you.")

    async def _keep(self, channel: discord.VoiceChannel) -> None:
        """One bad voice packet stops the library's listener. Sit back down.

        Also speaks background-skill nudges when idle so a finished job is not silent.
        """
        from . import jobs

        empty_logs = 0
        while True:
            await asyncio.sleep(2)
            if self._away:
                continue
            if self.agent_name == "reed" and self._pkt == 0:
                empty_logs += 1
                if empty_logs in (1, 15):
                    print("[discord] reed is in voice and has not received microphone audio", flush=True)
            else:
                empty_logs = 0
            if not self._replying and not self._playing():
                nudge = jobs.take_nudge(self.agent_name)
                if nudge:
                    try:
                        await self._say(channel, nudge)
                    except Exception as exc:
                        print(f"[discord] voice {self.agent_name} nudge failed: {type(exc).__name__}", flush=True)
            voice = self.voice_clients[0] if self.voice_clients else None
            if voice is None or not voice.is_connected():
                await self.sit(channel, greet=False)
                continue
            if voice.is_listening():
                continue
            try:
                voice.listen(_Sink(self))
                print(f"[discord] {self.agent_name} listening again in #{channel.name}", flush=True)
            except Exception as exc:
                print(f"[discord] voice {self.agent_name} listen failed: {type(exc).__name__}", flush=True)

    async def _warm(self) -> None:
        for phrase in _ASIDES:
            try:
                await asyncio.to_thread(warm_aside, phrase, self.agent_name)
            except Exception as exc:
                print(f"[discord] voice {self.agent_name} aside failed: {type(exc).__name__}", flush=True)
                return

    async def _hear(self, channel: discord.VoiceChannel) -> None:
        while True:
            try:
                pcm = await asyncio.wait_for(self._pcm.get(), timeout=0.15)
            except TimeoutError:
                # Discord sends nothing when you stop. That silence is the end of the turn.
                if self._ear.spoken_s > 0:
                    await self._on_audio(channel, b"\x00" * int(48_000 * 2 * 2 * 0.15))
            else:
                await self._on_audio(channel, pcm)
            self._take_turns(channel)
            self._release_pending(channel)

    def _take_turns(self, channel: discord.VoiceChannel) -> None:
        while True:
            try:
                heard = self._scribe.turns.get_nowait()
            except asyncio.QueueEmpty:
                return
            if not _worth_saying(heard):
                continue
            # Her own mouth feeds the mic. Those words are not the operator.
            if time.monotonic() < getattr(self, "_drop_heard_until", 0.0):
                if _stop_targets(heard, busy=True) is not None:
                    self._halt()
                else:
                    print(f"[discord] voice {self.agent_name} ignored echo: {heard[:80]}", flush=True)
                continue
            # Scribe can close on a breath. The ear is still inside the sentence.
            if self._ear.mid_sentence():
                self._hold(heard)
                continue
            self._begin(channel, heard)

    async def _on_audio(self, channel: discord.VoiceChannel, pcm: bytes) -> None:
        self._pkt += 1
        seconds = len(pcm) / (48_000 * 2 * 2)
        if self._pkt == 1 or self._pkt % 50 == 0:
            print(
                f"[discord] voice {self.agent_name} mic packets={self._pkt} level={int(level(pcm))}",
                flush=True,
            )
        voice = self.voice_clients[0] if self.voice_clients else None
        now = time.monotonic()
        # Speakers keep sounding after Discord says he stopped. That tail is his voice, not yours.
        if voice is not None and voice.is_playing():
            self._deaf_until = now + 0.6
            self._drop_heard_until = now + 2.5
        pcm_raw = pcm
        loud_raw = level(pcm_raw) >= max(self._ear.threshold, 900)
        # Echo guard used to DROP the mic entirely — so "Roma stop" while she talked never landed.
        # Always feed loud frames to the scribe and watch the partial for a stop.
        if now < self._deaf_until and not self._cut.is_set():
            if loud_raw:
                await self._scribe.send(pcm_raw)
                if self._replying and _stop_targets(self._scribe.partial, busy=True) is not None:
                    self._halt()
            return
        pcm = self._ear.opened(pcm)
        loud = level(pcm) >= self._ear.threshold
        if not voice_ready(self.agent_name):
            if loud and not self._setup_note:
                self._unsetup += seconds
                if self._unsetup >= 0.4:
                    self._setup_note = True
                    await self._needs_voice_setup(channel)
            return
        # Stop must win while she is thinking or mid-sentence — not only after a long barge-in.
        if self._replying and _stop_targets(self._scribe.partial, busy=True) is not None:
            self._halt()
            return
        # A short blip used to cut him off mid-sentence. Talk over him for most of a second.
        # Silence while he is only thinking is not an interruption — except stop (above).
        playing = voice is not None and voice.is_playing()
        if self._replying and playing and level(pcm) >= 1400:
            self._hot += seconds
            need = 0.35 if _stop_targets(self._scribe.partial, busy=True) is not None else 0.9
            if self._hot >= need:
                self._halt()
        elif not playing:
            self._hot = 0.0
        if loud and self._pending_at:
            self._pending_at = 0.0
        if loud and self._breath:
            self._breath = False
        if loud:
            self._since_aside += seconds
            if self._since_aside >= 5 and self._scribe.turn_p < 0.35:
                self._since_aside = 0.0
                self._react()
        await self._scribe.send(pcm)
        # Thinking (not playing): still turn "stop" into a halt as soon as the scribe commits.
        if self._replying and not playing:
            self._take_turns(channel)
        moment = self._ear.push(pcm)
        if moment is None:
            return
        if moment.kind == "breath":
            self._breath = True
            self._react()
            return
        self._breath = False
        heard = self._scribe.partial.strip()
        self._begin(channel, heard, moment.wav)

    def _stop_mouth(self) -> None:
        voice = self.voice_clients[0] if self.voice_clients else None
        if voice is not None and voice.is_playing():
            voice.stop_playing()

    def _halt(self) -> None:
        """Hard stop: cut speech, drop queued follow-ups, abort the in-flight reply."""
        print(f"[discord] voice {self.agent_name} halted", flush=True)
        try:
            from . import jobs

            jobs.mute_posts(self.agent_name)
        except Exception:
            pass
        self._cut.set()
        held = getattr(self, "_stop", None)
        if held is not None:
            held.hold = False
        self._stop_mouth()
        self._next = None
        self._pending = ""
        self._pending_wav = b""
        self._pending_at = 0.0
        self._hot = 0.0

    def _apply_stop(self, heard: str) -> bool:
        """True when this utterance was a stop command (handled; do not reply as content)."""
        busy = self._replying or self._playing() or any(
            bot._replying or bot._playing() for bot in _bots.values()
        )
        targets = _stop_targets(heard, busy=busy)
        if targets is None:
            return False
        if targets:
            for name in targets:
                bot = _bots.get(name)
                if bot is not None:
                    bot._halt()
            return True
        # Unnamed stop in this room — cut whoever is mid-reply/thinking, else yourself.
        talking = [bot for bot in _bots.values() if bot._replying or bot._playing()]
        for bot in talking or [self]:
            bot._halt()
        return True

    def _flush_next(self, channel: discord.VoiceChannel) -> None:
        nxt = self._next
        self._next = None
        if nxt:
            self._begin(channel, nxt[0], nxt[1])

    def _hold(self, heard: str) -> None:
        """Keep the words. They have not finished the sentence."""
        heard = " ".join((heard or "").split())
        if not heard:
            return
        prior = " ".join((self._pending or "").split())
        if prior and prior.lower() not in heard.lower() and heard.lower() not in prior.lower():
            self._pending = f"{prior} {heard}"
        else:
            self._pending = heard or prior
        self._pending_at = 0.0

    def _absorb(self, heard: str) -> str:
        heard = " ".join((heard or "").split())
        prior = " ".join((self._pending or "").split())
        if not prior:
            return heard
        if not heard or heard.lower() in prior.lower():
            return prior
        if prior.lower() in heard.lower():
            return heard
        return f"{prior} {heard}"

    def _release_pending(self, channel: discord.VoiceChannel) -> None:
        """An open ending that stays quiet was the end after all."""
        if not self._pending or not self._pending_at or self._replying or self._ear.mid_sentence():
            return
        if time.monotonic() - self._pending_at < 0.75:
            return
        heard, wav = self._pending, self._pending_wav
        self._pending = ""
        self._pending_at = 0.0
        self._begin(channel, heard, wav, allow_open=True)

    def _same_line(self, heard: str) -> bool:
        prev = " ".join(self._last_heard.lower().split())
        now = " ".join((heard or "").lower().split())
        if not prev or not now:
            return False
        return now == prev or now in prev or prev in now

    def _playing(self) -> bool:
        voice = self.voice_clients[0] if self.voice_clients else None
        return voice is not None and voice.is_playing()

    def _begin(self, channel: discord.VoiceChannel, heard: str, wav: bytes = b"", *, allow_open: bool = False) -> None:
        heard = self._absorb(heard)
        if self._apply_stop(heard):
            return
        if _line_open(heard) and not allow_open:
            self._pending = heard
            if wav:
                self._pending_wav = wav
            self._pending_at = time.monotonic()
            return
        if self._replying:
            # A finished sentence that arrives while he is only thinking replaces that turn.
            # Talking over playback still cuts him off.
            # A fast read already in hand (the Hot column) gets said, then this line runs.
            if heard and self._same_line(heard):
                return
            held = getattr(self, "_stop", None)
            if held is not None and held.hold and not self._playing() and not self._greeting:
                self._next = (heard, wav)
                self._pending = ""
                self._pending_at = 0.0
                return
            if self._greeting or self._cut.is_set() or (not self._playing() and _worth_saying(heard)):
                self._next = (heard, wav)
                self._pending = ""
                self._pending_at = 0.0
                self._cut.set()
                self._stop_mouth()
            return
        if not _worth_saying(heard) and not wav:
            return
        if heard and self._same_line(heard):
            return
        self._last_heard = heard.strip()
        self._pending = ""
        self._pending_at = 0.0
        self._pending_wav = b""
        self._replying = True
        self._breath = False
        self._since_aside = 0.0
        self._hot = 0.0
        self._cut.clear()
        self._ear.reset()
        asyncio.create_task(self._reply(channel, heard, wav))

    async def _reply(self, channel: discord.VoiceChannel, heard: str, wav: bytes) -> None:
        text = self._text_for(channel)
        try:
            if not _worth_saying(heard) and wav:
                try:
                    heard = await asyncio.to_thread(transcribe, wav)
                except Exception as exc:
                    detail = type(exc).__name__
                    resp = getattr(exc, "response", None)
                    if resp is not None:
                        detail = f"{detail} status={getattr(resp, 'status_code', '?')} body={(getattr(resp, 'text', '') or '')[:160]}"
                    print(f"[discord] voice {self.agent_name} hear failed: {detail}", flush=True)
                    return
            if not _worth_saying(heard):
                return
            print(f"[discord] voice {self.agent_name} heard: {heard[:160]}", flush=True)
            # Discord is an operator place. A later phone leg passes operator_place=False.
            self._training, mode = conversation_mode(heard, self._training, operator_place=True)
            if mode != "training":
                self._practice.clear()
            print(f"[discord] voice {self.agent_name} mode={mode}", flush=True)
            if mode == "training":
                try:
                    await text.send(f"Heard: {heard}")
                except Exception:
                    pass
            spoken: list[str] = []
            found: list[dict] = []
            stop = _TurnStop(self._cut)
            self._stop = stop
            async for sentence in lines(
                self.agent_name,
                heard,
                str(getattr(text, "id", "")),
                mode=mode,
                practice=list(self._practice),
                talk=list(self._talk),
                attachments=found,
                stop=stop,
            ):
                if self._cut.is_set() and not stop.hold:
                    break
                while found:
                    await self._post_found(text, found.pop(0))
                spoken.append(sentence)
                await self._play(sentence)
                if self._cut.is_set() and not stop.hold:
                    break
            while found:
                await self._post_found(text, found.pop(0))
            if spoken and mode == "operator":
                self._talk.append({"role": "user", "content": f"Operator: {heard}"})
                self._talk.append({"role": "assistant", "content": " ".join(spoken)})
                self._talk = self._talk[-12:]
            if spoken and mode == "training":
                self._practice.append({"role": "user", "content": f"Them: {heard}"})
                self._practice.append({"role": "assistant", "content": " ".join(spoken)})
                try:
                    await text.send(" ".join(spoken))
                except Exception:
                    pass
        finally:
            self._replying = False
            self._stop = None
            self._ear.reset()
            self._flush_next(channel)

    def _react(self) -> None:
        now = time.monotonic()
        if now - self._last_aside < 4 or self._replying:
            return
        phrase = _ASIDES[self._aside_i % len(_ASIDES)]
        pcm = aside(phrase, self.agent_name)
        if not pcm:
            return
        voice = self.voice_clients[0] if self.voice_clients else None
        if voice is None or voice.is_playing():
            return
        self._last_aside = now
        self._aside_i += 1
        self._since_aside = 0.0
        source = _LivePCM()
        source.push(pcm)
        source.finish()
        voice.play(source)

    async def _post_found(self, text_channel, item: dict) -> None:
        """A skill's digest, in the text channel, so the spoken reply is not the only copy."""
        if text_channel is None:
            return
        body = item.get("text") or ""
        try:
            while body:
                await text_channel.send(body[:1900])
                body = body[1900:]
            file = item.get("file") or {}
            raw = file.get("content")
            if raw:
                data = raw.encode() if isinstance(raw, str) else raw
                await text_channel.send(file=discord.File(io.BytesIO(data), filename=file.get("name") or "result.txt"))
        except Exception as exc:
            print(f"[discord] voice {self.agent_name} post failed: {type(exc).__name__}", flush=True)

    async def _needs_voice_setup(self, channel: discord.VoiceChannel) -> None:
        """They started talking and ElevenLabs is blank. Say so in text. The mouth cannot."""
        label = self.agent_name.capitalize()
        body = (
            f"{label} is in this voice channel, but ElevenLabs is not set up, so I can't hear you or answer out loud. "
            "Add ELEVENLABS_API_KEY and ELEVENLABS_VOICE_ID to .env, then restart the gateway. "
            "Text chat in this channel still works. Steps: guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md"
        )
        text = self._text_for(channel)
        try:
            await text.send(body)
        except Exception as exc:
            print(f"[discord] voice {self.agent_name} setup note failed: {type(exc).__name__}", flush=True)

    async def _say(self, channel: discord.VoiceChannel, text: str) -> None:
        self._greeting = True
        self._replying = True
        self._cut.clear()
        try:
            await self._play(text)
        finally:
            self._greeting = False
            self._replying = False
            self._flush_next(channel)

    async def _play(self, text: str) -> None:
        voice = self.voice_clients[0] if self.voice_clients else None
        if voice is None or self._cut.is_set():
            return
        source = _LivePCM()
        started = False
        loop = asyncio.get_running_loop()
        frames: asyncio.Queue[bytes | None] = asyncio.Queue()

        def produce() -> None:
            try:
                for frame in stream_frames(text, self.agent_name):
                    if self._cut.is_set():
                        break
                    loop.call_soon_threadsafe(frames.put_nowait, frame)
            except Exception as exc:
                code = getattr(getattr(exc, "response", None), "status_code", None)
                extra = f" {code}" if code else ""
                print(f"[discord] voice {self.agent_name} speak failed: {type(exc).__name__}{extra}", flush=True)
            finally:
                loop.call_soon_threadsafe(frames.put_nowait, None)

        worker = asyncio.create_task(asyncio.to_thread(produce))
        try:
            while True:
                try:
                    frame = await asyncio.wait_for(frames.get(), timeout=15)
                except TimeoutError:
                    print(f"[discord] voice {self.agent_name} mouth timed out", flush=True)
                    break
                if frame is None or self._cut.is_set():
                    break
                if not started:
                    self._stop_mouth()
                    voice.play(source)
                    started = True
                source.push(frame)
        finally:
            source.finish()
            await worker
            if started and not self._cut.is_set():
                try:
                    await asyncio.wait_for(source.drained.wait(), timeout=20)
                except TimeoutError:
                    pass

    async def leave_voice(self, message: discord.Message) -> None:
        """Disconnect and stay out until someone asks him back in."""
        self._away = True
        self._stop_mouth()
        voice = self.voice_clients[0] if self.voice_clients else None
        if voice is not None:
            try:
                await voice.disconnect(force=True)
            except Exception as exc:
                print(f"[discord] voice {self.agent_name} leave failed: {type(exc).__name__}", flush=True)
        label = self.agent_name.capitalize()
        try:
            await message.channel.send(f"{label} left the voice channel.")
        except Exception:
            pass

    async def enter_voice(self, message: discord.Message) -> None:
        """Join the voice channel this person is in and listen."""
        state = message.author.voice
        channel = state.channel if state is not None else None
        if channel is None:
            await message.channel.send("You're not in a voice channel.")
            return
        await self.sit(channel, greet=True)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        room = room_for(_channel_name(message.channel))
        if room.kind == "ignore" or listener(room) != self.agent_name:
            return
        text = _operator_text(message)
        target = who_leaves(room, text, self.agent_name)
        if target:
            bot = _bots.get(target) or self
            await bot.leave_voice(message)
            return
        target = who_joins(room, text, self.agent_name)
        if target:
            bot = _bots.get(target) or self
            await bot.enter_voice(message)
            return
        channel_id = str(message.channel.id)
        key = (channel_id, message.author.id)
        burst = _bursts.get(key)
        if burst is None:
            burst = _Burst(channel_id=channel_id, room=room)
            _bursts[key] = burst
        burst.messages.append((str(message.id), text))
        # Each new line pushes the deadline. Nothing is sent until this stays quiet.
        burst.ready_at = time.monotonic() + config.CHAT_DEBOUNCE_SECONDS
        if burst.task is None or burst.task.done():
            burst.task = asyncio.create_task(_flush_later(key))
        print(
            f"[discord] hold bot={self.agent_name} room=#{room.name} kind={room.kind} "
            f"count={len(burst.messages)} clock reset, quiet={config.CHAT_DEBOUNCE_SECONDS}s",
            flush=True,
        )


async def _run() -> None:
    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    intents.voice_states = True
    started = []
    for name in config.DISCORD_AGENTS:
        token = config.DISCORD_BOT_TOKENS.get(name, "")
        if not token:
            print(f"[discord] {name} has no token yet", flush=True)
            continue
        started.append(AgentBot(name, intents=intents).start(token))
    await asyncio.gather(*started)


class _LivePCM(discord.AudioSource):
    """Frames the mouth is still generating. Discord pulls 20 ms at a time."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._lock = threading.Lock()
        self._closed = False
        self.drained = asyncio.Event()
        self._loop = asyncio.get_running_loop()

    def push(self, pcm: bytes) -> None:
        with self._lock:
            self._buf.extend(pcm)

    def finish(self) -> None:
        with self._lock:
            self._closed = True
            empty = not self._buf
        if empty:
            self._loop.call_soon_threadsafe(self.drained.set)

    def read(self) -> bytes:
        with self._lock:
            if len(self._buf) >= 3840:
                frame = bytes(self._buf[:3840])
                del self._buf[:3840]
                return frame
            if self._closed:
                self._loop.call_soon_threadsafe(self.drained.set)
                return b""
        return b"\x00" * 3840


class _Sink(voice_recv.AudioSink):
    """Hands each microphone packet to the bot. The ear decides when a sentence ended."""

    def __init__(self, bot: AgentBot) -> None:
        super().__init__()
        self._bot = bot

    def wants_opus(self) -> bool:
        return False

    def write(self, user: object, data: object) -> None:
        if user is not None and getattr(user, "bot", False):
            return
        pcm = getattr(data, "pcm", None) or b""
        if not pcm:
            self._bot._empty = getattr(self._bot, "_empty", 0) + 1
            if self._bot._empty == 1 or self._bot._empty % 50 == 0:
                print(
                    f"[discord] voice {self._bot.agent_name} empty mic packets={self._bot._empty}",
                    flush=True,
                )
            return
        self._bot.loop.call_soon_threadsafe(self._bot._pcm.put_nowait, pcm)

    def cleanup(self) -> None:
        return None


def ready() -> str | None:
    """None when the bots can start, else what's missing."""
    if any(config.DISCORD_BOT_TOKENS.values()):
        return None
    return "no Discord bot tokens. Set DISCORD_BOT_TOKEN_<AGENT> (guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md)"


def _wire_dave() -> None:
    """discord.py 2.7 acks a DAVE key change and never tells davey 0.2 to use it.

    Without that, every microphone frame stays encrypted and the transcript is noise.
    """
    import struct

    import discord.gateway as gateway
    import discord.voice_state as voice_state

    socket = gateway.DiscordVoiceWebSocket
    if getattr(socket.received_binary_message, "_dave_wired", False):
        return
    original_binary = socket.received_binary_message
    original_execute = voice_state.VoiceConnectionState._execute_transition

    async def received_binary_message(self, msg: bytes) -> None:
        await original_binary(self, msg)
        if len(msg) < 5:
            return
        op = msg[2]
        if op not in (socket.MLS_ANNOUNCE_COMMIT_TRANSITION, socket.MLS_WELCOME):
            return
        session = self._connection.dave_session
        if session is None or not hasattr(session, "prepare_transition"):
            return
        transition_id = struct.unpack_from(">H", msg, 3)[0]
        try:
            session.prepare_transition(transition_id, self._connection.dave_protocol_version)
            print(f"[discord] voice key prepared transition={transition_id}", flush=True)
        except Exception as exc:
            print(f"[discord] voice key prepare failed: {type(exc).__name__}", flush=True)

    async def execute_transition(self, transition_id: int) -> None:
        await original_execute(self, transition_id)
        session = self.dave_session
        if session is None or transition_id == 0 or not hasattr(session, "execute_transition"):
            return
        try:
            session.execute_transition(transition_id)
            print(f"[discord] voice key applied transition={transition_id}", flush=True)
        except Exception as exc:
            print(f"[discord] voice key apply failed: {type(exc).__name__}", flush=True)

    received_binary_message._dave_wired = True  # type: ignore[attr-defined]
    socket.received_binary_message = received_binary_message  # type: ignore[method-assign]
    voice_state.VoiceConnectionState._execute_transition = execute_transition  # type: ignore[method-assign]


def _guard_opus() -> None:
    """A bad Discord packet must not kill the listener. Drop it and keep the sentence going."""
    from discord.ext.voice_recv.opus import PacketDecoder
    from discord.opus import OpusError

    original = PacketDecoder._decode_packet
    if getattr(original, "_guarded", False):
        return

    def _decode(self, packet):
        # Discord wraps the opus frame in DAVE. Decoding that wrapper is what Scribe calls static.
        data = getattr(packet, "decrypted_data", None) or b""
        vc = self.sink.voice_client
        conn = getattr(vc, "_connection", None)
        user_id = vc._get_id_from_ssrc(self.ssrc) if vc is not None else None
        if data and conn is not None and conn.can_encrypt:
            if not user_id:
                if not getattr(_decode, "_ssrc_logged", False):
                    _decode._ssrc_logged = True  # type: ignore[attr-defined]
                    print("[discord] voice packet has no speaker yet", flush=True)
                return packet, b""
            try:
                import davey

                packet.decrypted_data = conn.dave_session.decrypt(user_id, davey.MediaType.audio, data)
            except Exception as exc:
                if not getattr(_decode, "_dave_logged", False):
                    _decode._dave_logged = True  # type: ignore[attr-defined]
                    print(f"[discord] voice dave decrypt failed: {type(exc).__name__}", flush=True)
                return packet, b""
        try:
            return original(self, packet)
        except OpusError as exc:
            from discord.opus import Decoder

            self._decoder = Decoder()
            if not getattr(_decode, "_logged", False):
                _decode._logged = True  # type: ignore[attr-defined]
                print(f"[discord] voice bad packet reset decoder: {exc}", flush=True)
            return packet, b""

    _decode._guarded = True  # type: ignore[attr-defined]
    PacketDecoder._decode_packet = _decode  # type: ignore[method-assign]


def run() -> None:
    import logging

    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("discord.voice_state").setLevel(logging.INFO)
    _wire_dave()
    _guard_opus()
    asyncio.run(_run())


if __name__ == "__main__":
    from .gateway import main

    main()
