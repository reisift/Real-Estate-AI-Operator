"""Which agents work in which chat room. One map for Discord and Slack (channels.yaml).

  team    the main team chat: every agent; hello world runs the whole chain
  agent   one agent's own channel (agent.yaml `channel:`, default the agent's name)
  shared  a channel only some agents work in (channels.yaml `shared:`)
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

import yaml

from . import config, registry
from .registry import load_agents

CHANNELS_FILE = config.REPO_ROOT / "channels.yaml"
# Mention tokens: <@123> and <@U123> (people), <#C123|name> (channels), <!here> (Slack).
MENTION_TOKEN = re.compile(r"<[@#!][^>]*>")


@dataclass(frozen=True)
class Room:
    kind: str  # "team" | "agent" | "shared" | "ignore"
    name: str
    members: tuple[str, ...] = ()

    @property
    def lead(self) -> str | None:
        return self.members[0] if self.members else None


def norm(channel: str | None) -> str:
    return (channel or "").strip().lstrip("#").lower()


def load() -> dict:
    """channels.yaml as {team: {channels, lead}, shared: {name: [agents]}}, with defaults filled in."""
    try:
        data = yaml.safe_load(CHANNELS_FILE.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        data = {}
    team = data.get("team") or {}
    channels = [norm(c) for c in (team.get("channels") or ["general", "ai-team"])]
    # Older installs named the team rooms with environment variables; keep honoring them.
    for legacy in ("DISCORD_GENERAL_CHANNEL", "DISCORD_AI_TEAM_CHANNEL"):
        if os.environ.get(legacy) and norm(os.environ[legacy]) not in channels:
            channels.append(norm(os.environ[legacy]))
    shared = {norm(name): [str(a).lower() for a in (members or [])] for name, members in (data.get("shared") or {}).items()}
    lead = str(team.get("lead") or "").strip().lower()
    if not lead:  # Nobody chosen: whoever opens the introductions owns unnamed work.
        lead = next(iter(registry.in_order()), "")
    return {"team": {"channels": channels, "lead": lead}, "shared": shared}


def team_members() -> tuple[str, ...]:
    """Every agent, lead first."""
    lead = load()["team"]["lead"]
    names = list(load_agents())
    return tuple([lead] + [n for n in names if n != lead] if lead in names else names)


def room_for(channel_name: str) -> Room:
    name = norm(channel_name)
    data = load()
    if name in data["team"]["channels"]:
        return Room("team", name, team_members())
    if name in data["shared"]:
        return Room("shared", name, tuple(data["shared"][name]))
    for agent in load_agents().values():
        if name in {norm(agent.channel), agent.name.lower()}:
            return Room("agent", name, (agent.name,))
    return Room("ignore", name)


_ADDRESS_SKIP = {"hey", "hi", "hello", "yo", "ok", "okay", "and", "please"}


_HELPERS = r"(?:have|ask|get|let|consult|delegate to|send (?:this|it) to|check with|loop in|bring in)"


def named_members(room: Room, text: str) -> list[str]:
    """Agents this message is specifically for.

    `@name` anywhere, or a name leading the message ("name, …" / "hey one and two").
    A name later in the sentence is about them, not to them: "what did <name> say?" names nobody.
    A request to have a colleague do work isn't a change of speaker."""
    lowered = MENTION_TOKEN.sub(" ", (text or "").lower().replace("’", "'"))
    known = registry.names(room.members)
    if not known:
        return []
    anyone = registry.pattern(room.members)

    def who(said: str) -> str:
        return known.get(" ".join(said.split()), "")

    # "One, have @Two ... and @Three ..." still belongs to One.
    direct = re.split(rf"\b{_HELPERS}\s+@?(?={anyone}(?![\w-]))", lowered, maxsplit=1)[0]
    called = [who(m[1]) for m in re.finditer(rf"@({anyone})(?![\w-])", direct)]
    leading: list[str] = []
    rest = direct
    skip = re.compile(rf"[^\w]*(?:{'|'.join(sorted(_ADDRESS_SKIP))})(?![\w-])")
    name = re.compile(rf"[^\w]*({anyone})(?![\w-])")
    while True:
        if hit := name.match(rest):
            leading.append(who(hit[1]))
        elif not (hit := skip.match(rest)):
            break
        rest = rest[hit.end():]
    return [n for n in dict.fromkeys(leading + called) if n]


def addressed(room: Room, text: str) -> str | None:
    """The room member the message names, else the configured lead."""
    named = named_members(room, text)
    return named[0] if named else room.lead
