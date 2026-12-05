from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import config


@dataclass
class Agent:
    name: str
    cwd: Path
    discord_channel: str | None = None
    model: str | None = None
    display_name: str | None = None
    role: str = ""
    job_for_operator: str = ""
    introduction: str = ""
    next_teammate: str | None = None
    skills_path: Path | None = None  # override for A/B tests run before a skill is installed
    schedules: list[dict] = field(default_factory=list)  # see app/scheduler.py

    @property
    def label(self) -> str:
        return self.display_name or self.name.title()

    @property
    def model_id(self) -> str:
        return self.model or config.AGENT_MODEL

    @property
    def model_spec(self) -> str:
        """Agent-level model: always Anthropic (the default + fallback in reference/models.md)."""
        return self.model_id if ":" in self.model_id else f"anthropic:{self.model_id}"

    @property
    def skills_dir(self) -> Path:
        return self.skills_path or self.cwd / ".claude" / "skills"

    def installed_skills(self) -> list[str]:
        if not self.skills_dir.is_dir():
            return []
        return sorted(
            p.name for p in self.skills_dir.iterdir() if (p / "SKILL.md").is_file()
        )


def _load_one(folder: Path) -> Agent | None:
    manifest = folder / "agent.yaml"
    if not manifest.exists():
        return None
    data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    return Agent(
        name=data["name"],
        cwd=folder.resolve(),
        discord_channel=data.get("discord_channel"),
        model=data.get("model"),
        display_name=data.get("display_name"),
        role=data.get("role", ""),
        job_for_operator=data.get("job_for_operator", ""),
        introduction=data.get("introduction", ""),
        next_teammate=data.get("next_teammate"),
        schedules=list(data.get("schedules") or []),
    )


def load_agents() -> dict[str, Agent]:
    base = (config.REPO_ROOT / config.AGENTS_DIR).resolve()
    agents: dict[str, Agent] = {}
    if not base.is_dir():
        return agents
    for folder in sorted(base.iterdir()):
        if folder.is_dir():
            a = _load_one(folder)
            if a:
                agents[a.name] = a
    return agents


def agent_for_room(channel: str) -> Agent | None:
    """Match a Discord room by configured channel name, then by bare agent name."""
    norm = channel.lstrip("#").lower()
    for a in load_agents().values():
        configured = (a.discord_channel or "").lstrip("#").lower()
        if norm in {configured, a.name.lower()}:
            return a
    return None
