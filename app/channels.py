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


def addressed(room: Room, text: str) -> str | None:
    """The room member the message names, else the room's lead."""
    lowered = (text or "").lower()
    for name in room.members:
        if re.search(rf"\b{re.escape(name)}\b", lowered):
            return name
    return room.lead
