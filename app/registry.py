from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml

from . import config


@dataclass
class Agent:
    name: str
    cwd: Path
    channel: str | None = None  # own chat room; default the agent's name
    icon: str = ""  # Slack emoji the team app posts with, e.g. ":compass:"
    model: str | None = None
    # One map-detail call may open this many SiftMap properties with no confirm code.
    # The next call starts over. It is not a balance that runs down.
    detail_opens_per_pull: int = 1000
    display_name: str | None = None
    role: str = ""
    job_for_operator: str = ""
    introduction: str = ""
    next_teammate: str | None = None
    skills_path: Path | None = None  # override for A/B tests run before a skill is installed
    schedules: list[dict] = field(default_factory=list)  # see app/scheduler.py
    brain: list[str] = field(default_factory=list)  # lane pages always in this agent's prompt
    playbooks: list[str] = field(default_factory=list)  # playbooks/<name>.md this agent runs

    @property
    def label(self) -> str:
        return self.display_name or self.name.title()

    @property
    def model_id(self) -> str:
        return self.model_spec.partition(":")[2]

    @property
    def model_spec(self) -> str:
        """Old manifests must not send agent chat to an old Claude or a skill provider."""
        spec = config.model_spec(self.model)
        return spec if spec.startswith("anthropic:claude-") else config.model_spec()

    @property
    def skills_dir(self) -> Path:
        return self.skills_path or self.cwd / ".claude" / "skills"

    def installed_skills(self) -> list[str]:
        if not self.skills_dir.is_dir():
            return []
        return sorted(
            p.name for p in self.skills_dir.iterdir() if (p / "SKILL.md").is_file()
        )


def _detail_opens(raw: object) -> int:
    if raw is None or raw == "":
        return 1000
    try:
        number = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 1000
    return max(0, number)


def _load_one(folder: Path) -> Agent | None:
    manifest = folder / "agent.yaml"
    if not manifest.exists():
        return None
    data = yaml.safe_load(manifest.read_text(encoding="utf-8")) or {}
    return Agent(
        name=data["name"],
        cwd=folder.resolve(),
        channel=data.get("channel") or data.get("discord_channel"),
        icon=data.get("icon") or "",
        model=data.get("model"),
        detail_opens_per_pull=_detail_opens(data.get("detail_opens_per_pull")),
        display_name=data.get("display_name"),
        role=data.get("role", ""),
        job_for_operator=data.get("job_for_operator", ""),
        introduction=data.get("introduction", ""),
        next_teammate=data.get("next_teammate"),
        schedules=list(data.get("schedules") or []),
        brain=[str(page) for page in data.get("brain") or []],
        playbooks=[str(name) for name in data.get("playbooks") or []],
    )


def playbook_path(name: str) -> Path:
    return config.REPO_ROOT / "playbooks" / f"{name.removesuffix('.md')}.md"


def missing_playbooks(agent: Agent) -> list[str]:
    return [name for name in agent.playbooks if not playbook_path(name).is_file()]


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

