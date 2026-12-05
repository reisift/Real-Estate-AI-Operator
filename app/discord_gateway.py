"""One Discord gateway connection per agent.

  python -m app.discord_gateway

Each employee is their own bot:
  DISCORD_BOT_TOKEN_ATLAS
  DISCORD_BOT_TOKEN_DIGGS
  DISCORD_BOT_TOKEN_ROMA
  DISCORD_BOT_TOKEN_QUINN
  DISCORD_BOT_TOKEN_CANDYMAN

Rooms:
  #atlas #diggs #roma #quinn #candyman — operator is talking to that agent only.
  #general (and #ai-team) — shared. Every bot can speak to the operator and,
  on a hello, to each other.

The operator's messages in a room are held for DISCORD_DEBOUNCE_SECONDS
(default 4). Another message before that restarts the clock, then the agent
sees the whole burst as one turn.

Each bot hears its own room, because Atlas is not a member of #diggs or #roma.
Only the first bot that has a token hears #general, so a shared-room message
is enqueued once.

With the memory bus on (no DATABASE_URL, or MEMORY_BUS=1) the task queue only
exists in this process, so the dispatcher runs here on a background thread.
With Postgres, run `python -m app.dispatcher` as its own process.

Message Content intent is required on every bot, plus Read Message History so
agents see the conversation:
https://docs.discord.com/developers/reference
"""
from __future__ import annotations

import asyncio
import re
import threading
import time
from dataclasses import dataclass, field

import discord

from . import bus, config, dispatcher
from .hello import is_hello_trigger, start_meet_the_team
from .registry import agent_for_room


def _listener() -> str | None:
    """The one bot that enqueues #general. Agent rooms are heard by that agent."""
    for name in config.DISCORD_AGENTS:
        if config.DISCORD_BOT_TOKENS.get(name):
            return name
    return None


def hears(bot_name: str, kind: str, room_agent: str | None, listener: str | None) -> bool:
    if kind == "agent":
        return bot_name == room_agent
    if kind == "general":
        return bot_name == listener
    return False


def _channel_name(channel: discord.abc.GuildChannel | discord.Thread) -> str:
    parent = getattr(channel, "parent", None)
    named = parent if isinstance(channel, discord.Thread) and parent is not None else channel
    return (getattr(named, "name", "") or "").lstrip("#").lower()


def room_kind(channel_name: str) -> tuple[str, str | None]:
    """('agent', name), ('general', None), or ('ignore', None)."""
    name = (channel_name or "").lstrip("#").lower()
    general = {
        config.DISCORD_GENERAL_CHANNEL.lstrip("#").lower(),
        config.DISCORD_AI_TEAM_CHANNEL.lstrip("#").lower(),
    }
    if name in general:
        return "general", None
    agent = agent_for_room(name)
    if agent:
        return "agent", agent.name
    return "ignore", None


def _mentioned_agent(text: str) -> str | None:
    lowered = (text or "").lower()
    for name in config.DISCORD_AGENTS:
        if re.search(rf"\b{re.escape(name)}\b", lowered):
            return name
    return None


@dataclass
class _Burst:
    channel_id: str
    room: str
    agent: str | None
    messages: list[tuple[str, str]] = field(default_factory=list)
    task: asyncio.Task | None = None


_bursts: dict[str, _Burst] = {}


def _dispatch(burst: _Burst) -> None:
    lines = [text.strip() for _, text in burst.messages if text.strip()]
    if not lines:
        return
    combined = "\n".join(lines)
    reply_to = burst.messages[-1][0]
    chat = {
        "text": combined,
        "channel_id": burst.channel_id,
        "first_message_id": burst.messages[0][0],
    }
    pure_hello = len(lines) == 1 and is_hello_trigger(combined)
    print(
        f"[discord] flush room={burst.room} agent={burst.agent} "
        f"messages={len(lines)} hello={pure_hello}",
        flush=True,
    )
    if burst.room == "agent" and burst.agent:
        if pure_hello:
            bus.enqueue(
                target_agent=burst.agent,
                task_type="introduce_self",
                payload={"greeting": "Hello World", "roster": [], "chain_full": [burst.agent]},
                source="discord",
                slack_channel=burst.channel_id,
                slack_thread=reply_to,
            )
            return
        bus.enqueue(
            target_agent=burst.agent,
            task_type="operator_message",
            payload={**chat, "room": burst.agent},
            source="discord",
            slack_channel=burst.channel_id,
            slack_thread=reply_to,
        )
        return

    if pure_hello:
        start_meet_the_team(burst.channel_id, reply_to)
        return
    target = _mentioned_agent(combined) or "atlas"
    bus.enqueue(
        target_agent=target,
        task_type="operator_message",
        payload={**chat, "room": "general"},
        source="discord",
        slack_channel=burst.channel_id,
        slack_thread=reply_to,
    )


async def _flush_later(channel_id: str) -> None:
    try:
        await asyncio.sleep(config.DISCORD_DEBOUNCE_SECONDS)
    except asyncio.CancelledError:
        return
    burst = _bursts.pop(channel_id, None)
    if burst is not None:
        _dispatch(burst)


class AgentBot(discord.Client):
    def __init__(self, agent_name: str, *, intents: discord.Intents) -> None:
        super().__init__(intents=intents)
        self.agent_name = agent_name

    async def on_ready(self) -> None:
        names = ", ".join(sorted(g.name for g in self.guilds)) or "(not in a server yet)"
        print(f"[discord] {self.agent_name} is {self.user} in: {names}", flush=True)

    async def on_message(self, message: discord.Message) -> None:
        if message.author.bot or message.guild is None:
            return
        kind, agent = room_kind(_channel_name(message.channel))
        if not hears(self.agent_name, kind, agent, _listener()):
            return
        channel_id = str(message.channel.id)
        burst = _bursts.get(channel_id)
        if burst is None:
            burst = _Burst(channel_id=channel_id, room=kind, agent=agent)
            _bursts[channel_id] = burst
        burst.messages.append((str(message.id), message.content or ""))
        if burst.task is not None and not burst.task.done():
            burst.task.cancel()
        burst.task = asyncio.create_task(_flush_later(channel_id))
        print(
            f"[discord] hold bot={self.agent_name} room={kind} agent={agent} "
            f"count={len(burst.messages)} wait={config.DISCORD_DEBOUNCE_SECONDS}s",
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
    if not started:
        raise SystemExit(
            "No Discord bot tokens. Set DISCORD_BOT_TOKEN_ATLAS, "
            "DISCORD_BOT_TOKEN_DIGGS, DISCORD_BOT_TOKEN_ROMA, "
            "DISCORD_BOT_TOKEN_QUINN, and DISCORD_BOT_TOKEN_CANDYMAN."
        )
    await asyncio.gather(*started)


def _start_inprocess_dispatcher() -> None:
    thread = threading.Thread(
        target=lambda: asyncio.run(dispatcher.main()),
        name="dispatcher",
        daemon=True,
    )
    thread.start()
    print("[discord] memory bus on — dispatcher running in-process", flush=True)


def main() -> None:
    if not any(config.DISCORD_BOT_TOKENS.values()):
        print(
            "[discord] no per-agent tokens — sleeping. Set DISCORD_BOT_TOKEN_<AGENT> and restart.",
            flush=True,
        )
        while True:
            time.sleep(3600)
    if bus._use_memory():
        _start_inprocess_dispatcher()
    asyncio.run(_run())


if __name__ == "__main__":
    main()
