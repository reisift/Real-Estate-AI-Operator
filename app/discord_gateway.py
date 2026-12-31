"""Discord: one gateway connection per agent. Started by `python -m app.gateway` when
CHAT_PLATFORM=discord (the default).

Each employee is their own bot:
  DISCORD_BOT_TOKEN_ATLAS
  DISCORD_BOT_TOKEN_DIGGS
  DISCORD_BOT_TOKEN_REED
  DISCORD_BOT_TOKEN_ROMA
  DISCORD_BOT_TOKEN_QUINN

All bots can receive a message. The bus admits the source ID once, before
debounce, even when the usual lead is offline. Each bot handles its own
invitation; listening and speaking are leased across processes.

Message Content intent is required on every bot, plus Read Message History so agents see
the conversation: https://docs.discord.com/developers/reference
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import time
from contextlib import suppress

from . import packages

packages.prepare_discord()  # before discord.py: text chat must load even when a voice file can't

import discord  # noqa: E402

from . import bus, config, inbox, registry, rooms, scope, state, supervisor, voice  # noqa: E402
from .channels import Room, named_members, room_for, team_members  # noqa: E402

# Voice is an optional add-on (requirements-voice.txt). VOICE_OFF says why it can't run here.
discord_audio, VOICE_OFF = packages.voice()
log = logging.getLogger(__name__)
_NOT_A_TURN = {"mm-hmm", "mm hmm", "mhm", "mm", "uh", "um", "uh-huh", "uh huh", "ah", "hmm"}
_OTHER_ASSISTANT = re.compile(r"^(?:(?:ok(?:ay)?|hey|hi|uh|um)[,\s]+)*(?:google|siri|alexa)\b", re.I)
# "Record my screen" is not a request for a property record.
_RECORDING_WORDS = re.compile(r"\b(?:record|screen|account|page|feature|script|phone|title|usage)\b", re.I)
# Commands that mean "shut up" on their own. Bare "stop" stays out of this list so
# "stop by the house" is still a sentence.
_MASTER_HALT = re.compile(
    r"\b(?:"
    r"stop\s+talking|stop\s+it|stop\s+now|stop\s+right\s+there|stop\s+please|please\s+stop|just\s+stop|"
    r"(?:ok(?:ay)?|yo|hey)[\s,]+stop|"
    r"quit\s+talking|quit\s+it|"
    r"shut\s+up|shut\s+it|"
    r"be\s+quiet|quiet\s+down|"
    r"that(?:'s|\s+is)\s+enough|enough\s+(?:already|of\s+that)|"
    r"never\s*mind|"
    r"cancel\s+(?:that|it)|"
    r"forget\s+(?:it|that)|"
    r"drop\s+it|"
    r"knock\s+it\s+off|"
    r"cut\s+it(?:\s+out)?|"
    r"zip\s+it|can\s+it|"
    r"time\s*out|"
    r"(?:everybody|everyone|all\s+of\s+you|you\s+all|y'?all)\s+(?:stop|quiet|shut\s+up)"
    r")\b",
    re.I,
)
# The whole utterance is the command. "pause the list" does not match.
_MASTER_BARE = re.compile(
    r"(?:stop|quiet|silence|hush|shush|shh|enough|cancel|pause)"
    r"(?:[\s,.!]*(?:stop|quiet|silence|hush|shush|shh|enough|cancel|pause))*[\s,.!]*",
    re.I,
)
_STOP_VERB = (
    r"(?:stop(?:\s+talking|\s+it|\s+now)?|quiet|silence|hush|shush|"
    r"shut\s+up|shut\s+it|cancel|enough|"
    r"hold\s+on|hold\s+up|hang\s+on|cut\s+it(?:\s+out)?|knock\s+it\s+off|"
    r"zip\s+it|can\s+it|pause|time\s*out|"
    r"yo[\s,]+stop|hey[\s,]+stop|please\s+stop|just\s+stop)"
)
# A short rejection is a halt, not a new question. "I didn't ask about the ledger" must not
# start another spend answer. A rejection that names the next job ("I don't care, check Wake") stays.
_REJECTION = re.compile(
    r"\b(?:i\s+(?:do\s+not|don'?t)\s+care|didn'?t\s+ask|did\s+not\s+ask|"
    r"not\s+what\s+i\s+(?:asked|want)|forget\s+(?:it|that)|drop\s+it|"
    r"stop\s+talking|shut\s+up|be\s+quiet)\b",
    re.I,
)
_NEXT_ASK = re.compile(
    r"\b(?:sold|market|county|propert|address|zip|comps?|rehab|doors|siftmap|skip)\b",
    re.I,
)
# Said while an agent is already talking. These are a correction, not a new question.
_FRUSTRATED = re.compile(
    r"(?:"
    r"\b(?:no+\s+no+|nope|nuh[\s-]?uh)\b"
    r"|\b(?:wait|hold\s+on|hold\s+up|hang\s+on|pause)\b"
    r"|\b(?:wrong|not\s+that|that'?s\s+not|you(?:'re| are)\s+(?:wrong|going))\b"
    r"|\b(?:listen|let\s+me\s+(?:talk|finish|speak))\b"
    r"|\byo\b"
    r")",
    re.I,
)
# The line stopped on a word that needs another word. They are still in the sentence.
_OPEN_END = re.compile(
    r"\b(?:and|or|but|so|because|if|when|that|the|a|an|to|of|for|with|about|like|um|uh|just|our|your|my|their|you know)\s*$",
    re.I,
)


_STOP_VERB_RE = re.compile(rf"\b{_STOP_VERB}\b", re.I)
_NAMED_STOP: tuple[str, re.Pattern[str]] | None = None


def _agent_stop_names() -> dict[str, str]:
    """Spoken name → agent folder. In memory only.

    Reading agents/ off disk here blocked the Discord heartbeat: this runs on every
    mic frame while someone is replying, and a stalled path lookup took the whole gateway down.
    """
    roster = {alias: name for alias, name in registry.remembered().items() if name in config.DISCORD_AGENTS}
    return roster | {folder.lower(): folder for folder in config.DISCORD_AGENTS}


def _named_stop_re() -> re.Pattern[str] | None:
    global _NAMED_STOP
    roster = _agent_stop_names()
    if not roster:
        return None
    key = "|".join(sorted(roster))
    if _NAMED_STOP is not None and _NAMED_STOP[0] == key:
        return _NAMED_STOP[1]
    alts = "|".join(re.escape(name) for name in sorted(roster, key=len, reverse=True))
    compiled = re.compile(
        rf"(?:"
        rf"\b(?:hey\s+)?(?P<who>{alts})\b[\s,.]{{0,40}}(?:please\s+)?{_STOP_VERB}\b"
        rf"|\b{_STOP_VERB}\b[\s,.]{{0,40}}(?:please\s+)?(?P<who2>{alts})\b"
        rf")",
        re.I,
    )
    _NAMED_STOP = (key, compiled)
    return compiled


def _rejection_only(text: str) -> bool:
    """True when the line only tells the agent to drop it. A named next job is not a halt."""
    if _REJECTION.search(text or "") is None or _NEXT_ASK.search(text or "") is not None:
        return False
    words = re.findall(r"[a-z0-9']+", (text or "").lower())
    return 0 < len(words) <= 14


def _stop_targets(heard: str, *, busy: bool = False) -> set[str] | None:
    """None = not a stop. Empty set = stop whoever is talking here. Else named agents.

    Applies to every agent now and any new agent under agents/ — names are not hardcoded.
    A named stop wins over "stop talking". "Stop by the house" isn't a command.
    """
    text = heard or ""
    if re.search(r"\bstop\s+by\b", text, re.I):
        return None
    if re.search(r"\b(?:everybody|everyone|all of you|y'all)\b", text, re.I) and _MASTER_HALT.search(text):
        return set()
    if _STOP_VERB_RE.search(text):
        named = _named_stop_re()
        roster = _agent_stop_names()
        match = named.search(text) if named is not None else None
        if match:
            spoken = (match.group("who") or match.group("who2") or "").lower()
            folder = roster.get(spoken)
            return {folder} if folder else set()
    if _MASTER_HALT.search(text) or _MASTER_BARE.fullmatch(text.strip()) or _rejection_only(text):
        return set()
    if busy and (
        re.search(r"\bstop\b", text, re.I) or _FRUSTRATED.search(text) is not None
    ):
        return set()
    return None


def _command(text, busy):
    """Return (who to silence, remaining question). A request after 'wait' always survives."""
    if re.search(r"\bstop (?:training|role[\s-]?play(?:ing)?)\b", text, re.I):
        return None, text
    if re.fullmatch(r"(?:wait|hold on|hold up|hang on)[\s.,!?]*", text, re.I):
        return set(), ""
    prefix = re.match(r"^(?:wait|hold on|hold up|hang on|pause)[\s,.!—:-]+(.+)$", text, re.I)
    if prefix and not prefix[1].lower().startswith(("the ", "until ")):
        return None, prefix[1].strip()
    targets = _stop_targets(text, busy=busy)
    if targets is None:
        return None, text
    named = _named_stop_re()
    match = (named.search(text) if named else None) or _MASTER_HALT.search(text)
    if not match:
        match = re.match(r"^(?:stop|wait|no no|hold on|pause|nope|wrong)\b", text, re.I)
    rest = text[match.end():].lstrip(" .,!?:—-") if match else ""
    if rest and (re.match(r"^(?:how|when|what|which|where|why|is|are|do|did|can|use|instead|actually|i meant|"
                          r"have|ask|give|show|tell|pull|run|check|look|find|search|and|not)\b", rest, re.I)
                 or any(re.match(rf"@?{re.escape(n)}(?![\w-])", rest, re.I) for n in _agent_stop_names())):
        return targets, rest
    if not match and not _rejection_only(text) and ("?" in text or _NEXT_ASK.search(text)):
        return None, text
    return targets, ""


def _worth_saying(text: str) -> bool:
    stripped = (text or "").strip()
    if re.fullmatch(r"\[[^\]]+\]", stripped):
        return False
    words = re.findall(r"[a-z0-9']+", stripped.lower())
    if not words:
        return False
    if " ".join(words) in _NOT_A_TURN or _OTHER_ASSISTANT.match(stripped):
        return False
    if "loom" in words and not scope.in_scope(_RECORDING_WORDS.sub("", stripped)):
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


def _voice_turn(link, operator, uid, text, fragments):
    """Called off-loop once per finalized utterance, never for a partial transcript."""
    text = " ".join(text.split())
    if not _worth_saying(text):
        return
    status = rooms.listening_state(link, text)
    if not status:
        return
    members, busy = status
    # "Stop posting in chat" is a setting, not an interruption or part of a pending question.
    copies = voice.copy_command(text)
    if not copies:
        targets, text = _command(text, busy)
        if targets is not None:
            fragments.pop(operator, None)
            rooms.stop(link, targets)
        if not text:
            return
        now = time.monotonic()
        previous = fragments.pop(operator, None)
        if previous and now - previous[0] < 20:
            text = previous[1] + " " + text
        if _line_open(text):
            if len(text) < 12000:
                fragments[operator] = (now, text)
            return
    order = tuple(name for name in team_members() if name in members) or members
    room = Room("shared" if len(order) > 1 else "agent", link["room"], order)
    called = named_members(room, text)
    destination = rooms.route(link, operator, text, called, lead=room.lead, copies=copies)
    if destination:
        speaker, channel, _ = destination
        inbox.dispatch(room, channel, [(uid, text)], reply_to=None, source="voice",
                       operator_id=operator, voice={**speaker, "listener": link["session"]})


def _channel_name(channel: discord.abc.GuildChannel | discord.Thread) -> str:
    parent = getattr(channel, "parent", None)
    named = parent if isinstance(channel, discord.Thread) and parent is not None else channel
    return (getattr(named, "name", "") or "").lstrip("#").lower()


def _operator_text(message: discord.Message) -> str:
    """Replace <@bot> mentions with agent names so #general routing can see them."""
    text = message.content or ""
    if not message.mentions:
        return text
    with bus.transaction() as tx:
        for user in message.mentions:
            if not user.bot:
                continue
            agent = (tx.get(f"discord:bot:{user.id}") or {}).get("name")
            if agent in config.DISCORD_AGENTS:
                text = text.replace(f"<@{user.id}>", f"@{agent}").replace(f"<@!{user.id}>", f"@{agent}")
    return text


def _intake(agent, message):
    """Every subscribed bot may receive this event. Only one turn or one command per target."""
    room = room_for(_channel_name(message.channel))
    if agent not in room.members:
        return
    text = _operator_text(message)
    if re.search(r"<@!?\d+>", text) and any(user.bot for user in message.mentions):
        # A bot identity may not have registered yet after a restart. Don't let the
        # first gateway guess an owner (or invite the lead) for an unresolved tag.
        if any(user.bot and re.search(rf"<@!?{user.id}>", text) for user in message.mentions):
            return
    channel = str(message.channel.id)
    operator = str(message.author.id)
    if copies := voice.copy_command(text):
        if agent not in voice.invitees(room, text)[:1] or not state.claim_once(f"discord:command:{message.id}:copies"):
            return
        current = getattr(getattr(message.author, "voice", None), "channel", None)
        notice = rooms.chat_copies(str(current.id) if current else None, operator, channel, copies)
        return "copies", notice or "No active voice conversation here. Join voice and use the inviting channel or thread."
    command = voice.command(text)
    if command:
        targets = voice.invitees(room, text)
        if command == "help":
            # Only one reply. The lead can explain how to invite someone outside this channel.
            targets = targets[:1] or [room.lead]
        if agent in targets and state.claim_once(f"discord:command:{message.id}:{agent}"):
            return command
        return
    targets, rest = _command(text, False)
    if targets is not None:
        current = getattr(getattr(message.author, "voice", None), "channel", None)
        if current and state.claim_once(f"discord:stop:{message.id}"):
            rooms.stop_in_room(str(current.id), targets)
        if not rest:
            return
        text = rest
    inbox.dispatch(room, channel, [(str(message.id), text)], reply_to=str(message.id),
                   reply_ref=str(getattr(message.reference, "message_id", "") or ""),
                   source="discord", operator_id=operator, delay=config.CHAT_DEBOUNCE_SECONDS)


def _voice_help(agent: str) -> str:
    if VOICE_OFF:
        return "Voice isn't available where I'm running. Text still works here. Setup: guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md"
    if not voice.voice_ready(agent):
        return "Voice needs an ElevenLabs key and voice ID. Text still works here."
    name = registry.label(agent)
    return (
        f"Join a Discord voice channel, then type `{name}, join me in voice` here. "
        "Spoken replies stay in voice by default. Say or type `chat copies on` or `chat copies off` for this call. "
        f"Reports and files still land here. Type `{name}, leave voice` to disconnect me. "
        "In a team channel, name the teammates you want or type `Everyone, hop in VC`."
    )


class AgentBot(discord.Client):
    def __init__(self, agent_name: str, *, intents: discord.Intents) -> None:
        super().__init__(intents=intents)
        self.agent_name = agent_name
        self.call: discord_audio.Call | None = None
        self._call_task: asyncio.Task | None = None
        self._move = asyncio.Lock()
        self._origin = ""
        self._inviter: int | None = None

    async def on_ready(self) -> None:
        if self.user is not None:
            await asyncio.to_thread(state.put, f"discord:bot:{self.user.id}", {"name": self.agent_name})
        print(f"[discord] {self.agent_name} connected; voice by invitation", flush=True)

    async def on_voice_state_update(self, member, before, after) -> None:
        if member.bot or not self.call or before.channel != self.call.channel or before.channel == after.channel:
            return
        await asyncio.to_thread(rooms.operator_left, self.call.link, str(member.id))

    async def _disconnect(self):
        if self._call_task:
            self._call_task.cancel()
            await asyncio.gather(self._call_task, return_exceptions=True)
            # A task cancelled before its first tick never entered its finally block.
            if self.call and self.call.connection:
                await self.call.close()
        self.call = self._call_task = None
        self._origin = ""
        self._inviter = None

    async def close(self):
        async with self._move:
            await self._disconnect()
        await super().close()

    async def leave_voice(self, message: discord.Message) -> None:
        current = getattr(getattr(message.author, "voice", None), "channel", None)
        if self.call and (str(message.channel.id) == self._origin or current == self.call.channel):
            await self._disconnect()
            await message.channel.send(f"{registry.label(self.agent_name)} left voice.")

    async def enter_voice(self, message: discord.Message) -> None:
        """Only a human's explicit invitation opens a session. Moves start fresh."""
        channel = getattr(getattr(message.author, "voice", None), "channel", None)
        if VOICE_OFF or channel is None or not voice.voice_ready(self.agent_name):
            await message.channel.send(_voice_help(self.agent_name))
            return
        origin = str(message.channel.id)
        if (
            self.call and self.call.channel == channel and self._origin == origin and self._inviter == message.author.id
            and self._call_task and not self._call_task.done() and self.call._in_room() and time.monotonic() < self.call.expires
        ):
            # A second phrasing while the first invite was connecting shouldn't cut off the conversation.
            await message.channel.send(f"{registry.label(self.agent_name)} is already in your voice channel.")
            return
        await self._disconnect()
        connection = None
        try:
            connection = await discord_audio.connect(channel)
            link = await asyncio.to_thread(rooms.join, str(channel.id), self.agent_name, origin, str(message.author.id))
            allowed = None if os.getenv("VOICE_ALLOW_ALL_SPEAKERS") == "1" else {str(message.author.id)}
            self.call = discord_audio.Call(channel, connection, link, _voice_turn, allowed_users=allowed)
            self._origin = origin
            self._inviter = message.author.id
            self._call_task = asyncio.create_task(self.call.run())
        except Exception as exc:
            log.warning("%s could not join voice: %s", self.agent_name, type(exc).__name__)
            if connection:
                with suppress(Exception):
                    await connection.disconnect(force=True)
            await message.channel.send("I couldn't join voice. I'll stay available here.")
            return
        await message.channel.send(
            f"{registry.label(self.agent_name)} joined voice. Say or type `chat copies on` or `chat copies off` for this call."
        )

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None or message.webhook_id:
            return
        command = await asyncio.to_thread(_intake, self.agent_name, message)
        if command == "help":
            await message.channel.send(_voice_help(self.agent_name))
        elif isinstance(command, tuple) and command[0] == "copies":
            await message.channel.send(command[1])
        elif command in ("join", "leave"):
            async with self._move:
                if command == "join":
                    await self.enter_voice(message)
                else:
                    await self.leave_voice(message)


async def _heartbeat(clients):
    """Only the real event loop can feed the watchdog. Measure delay separately from Discord RTT."""
    previous = report = time.monotonic()
    worst = 0.0
    while True:
        supervisor.heartbeat()
        now = time.monotonic()
        worst = max(worst, now - previous - 1)
        previous = now
        if now - report >= 30 or worst >= 1:
            for client in clients:
                sink = client.call.sink if client.call else None
                depth = sink.frames.qsize() if sink else 0
                peak = sink.high_water if sink else 0
                print(f"[discord] {client.agent_name} loop_lag_ms={worst * 1000:.0f} "
                      f"gateway_rtt_ms={client.latency * 1000:.0f} audio_depth={depth} peak={peak}", flush=True)
                if sink:
                    sink.high_water = depth
            worst, report = 0.0, now
        await asyncio.sleep(1)


async def _serve(bot):
    async with bot:
        await bot.start(config.DISCORD_BOT_TOKENS[bot.agent_name])


async def _run() -> None:
    intents = discord.Intents.default()
    intents.message_content = True
    intents.guilds = True
    intents.voice_states = True
    split = os.getenv("CHAT_AGENT") if os.getenv("FLY_PROCESS_GROUP") == "chat" and not bus._use_memory() else None
    names = (split,) if split else config.DISCORD_AGENTS
    clients = [AgentBot(name, intents=intents) for name in names if config.DISCORD_BOT_TOKENS.get(name)]
    registry.remember()
    watchdog = asyncio.create_task(_heartbeat(clients))
    try:
        await asyncio.gather(*(_serve(bot) for bot in clients))
    finally:
        watchdog.cancel()
        await asyncio.gather(watchdog, return_exceptions=True)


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
            print(f"[discord] voice key prepare failed: {type(exc).__name__}: {exc}", flush=True)

    async def execute_transition(self, transition_id: int) -> None:
        await original_execute(self, transition_id)
        session = self.dave_session
        if session is None or transition_id == 0 or not hasattr(session, "execute_transition"):
            return
        try:
            session.execute_transition(transition_id)
            print(f"[discord] voice key applied transition={transition_id}", flush=True)
        except Exception as exc:
            print(f"[discord] voice key apply failed: {type(exc).__name__}: {exc}", flush=True)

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
                if hasattr(self.sink, "undecrypted"):
                    self.sink.undecrypted += 1
                if not getattr(_decode, "_dave_logged", False):
                    _decode._dave_logged = True  # type: ignore[attr-defined]
                    print(f"[discord] voice dave decrypt failed: {type(exc).__name__}: {exc}", flush=True)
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


def _prepare_voice() -> None:
    """Patch the voice libraries, or leave voice off and say why. Never stops text chat."""
    global VOICE_OFF
    if not VOICE_OFF:
        try:
            _wire_dave()
            _guard_opus()
        except Exception as exc:  # noqa: BLE001 - a changed voice library must not take text down
            VOICE_OFF = f"the voice setup failed ({type(exc).__name__})"
    if VOICE_OFF:
        print(f"[discord] voice is off: {VOICE_OFF}. Text chat works. Check: python scripts/verify_setup.py", flush=True)


def run() -> None:
    import logging

    logging.basicConfig(level=logging.WARNING)
    logging.getLogger("discord.voice_state").setLevel(logging.INFO)
    _prepare_voice()
    asyncio.run(_run())


if __name__ == "__main__":
    from .gateway import main

    main()
