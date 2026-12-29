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

from . import config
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
    return {"team": {"channels": channels, "lead": str(team.get("lead") or "atlas").lower()}, "shared": shared}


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


def _aliases(room: Room) -> list[tuple[str, set[str]]]:
    agents = load_agents()
    rows: list[tuple[str, set[str]]] = []
    for name in room.members:
        agent = agents.get(name)
        aliases = {name}
        if agent and agent.display_name:
            aliases.add(agent.display_name.lower())
        rows.append((name, aliases - {""}))
    return rows


def _member_named(aliases: list[tuple[str, set[str]]], word: str) -> str | None:
    for name, words in aliases:
        if word in words:
            return name
    return None


def named_members(room: Room, text: str) -> list[str]:
    """Agents this message is specifically for.

    `@diggs` anywhere, or a name leading the message ("diggs, …" / "hey roma and quinn").
    A name later in the sentence is about them, not to them: "what did Atlas say?" names nobody.
    A request to have a colleague do work isn't a change of speaker."""
    lowered = MENTION_TOKEN.sub(" ", (text or "").lower())
    aliases = _aliases(room)
    called: list[str] = []
    # "Atlas, have @Roma ... and @Diggs ..." still belongs to Atlas.
    direct = re.split(r"\b(?:have|ask|get|let|delegate to|send (?:this|it) to)\s+@?(?="
                      + "|".join(re.escape(n) + r"\b" for n in room.members) + ")", lowered, maxsplit=1)[0]
    for match in re.finditer(r"@([a-z0-9_-]+)", direct):
        name = _member_named(aliases, match.group(1))
        if name and name not in called:
            called.append(name)
    words = re.findall(r"[a-z0-9_-]+", direct)
    leading = []
    for word in words:
        if word in _ADDRESS_SKIP:
            continue
        name = _member_named(aliases, word)
        if name:
            leading.append(name)
            continue
        break
    return list(dict.fromkeys(leading + called))


def addressed(room: Room, text: str) -> str | None:
    """The room member the message names, else the configured lead."""
    named = named_members(room, text)
    return named[0] if named else room.lead
