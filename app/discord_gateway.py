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
import time
from dataclasses import dataclass, field

import discord

from . import config, inbox
from .channels import Room, room_for

# Discord user id → agent name, filled as each bot comes online.
# Used so @Atlas / @Diggs in #general route like typing the name.
_bot_user_ids: dict[int, str] = {}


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

    async def on_ready(self) -> None:
        if self.user is not None:
            _bot_user_ids[self.user.id] = self.agent_name
        names = ", ".join(sorted(g.name for g in self.guilds)) or "(not in a server yet)"
        print(f"[discord] {self.agent_name} is {self.user} in: {names}", flush=True)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        room = room_for(_channel_name(message.channel))
        if room.kind == "ignore" or listener(room) != self.agent_name:
            return
        channel_id = str(message.channel.id)
        key = (channel_id, message.author.id)
        burst = _bursts.get(key)
        if burst is None:
            burst = _Burst(channel_id=channel_id, room=room)
            _bursts[key] = burst
        burst.messages.append((str(message.id), _operator_text(message)))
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
    started = []
    for name in config.DISCORD_AGENTS:
        token = config.DISCORD_BOT_TOKENS.get(name, "")
        if not token:
            print(f"[discord] {name} has no token yet", flush=True)
            continue
        started.append(AgentBot(name, intents=intents).start(token))
    await asyncio.gather(*started)


def ready() -> str | None:
    """None when the bots can start, else what's missing."""
    if any(config.DISCORD_BOT_TOKENS.values()):
        return None
    return "no Discord bot tokens. Set DISCORD_BOT_TOKEN_<AGENT> (guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md)"


def run() -> None:
    asyncio.run(_run())


if __name__ == "__main__":
    from .gateway import main

    main()
