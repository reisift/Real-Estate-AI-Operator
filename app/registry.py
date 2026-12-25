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
    # The next call starts over. It is not a balance that runs down. Omitted means none.
    detail_opens_per_pull: int = 0
    display_name: str | None = None
    role: str = ""
    job_for_operator: str = ""
    introduction: str = ""
    next_teammate: str | None = None
    skills_path: Path | None = None  # override for A/B tests run before a skill is installed
    schedules: list[dict] = field(default_factory=list)  # see app/scheduler.py
    brain: list[str] = field(default_factory=list)  # lane pages always in this agent's prompt
    playbooks: list[str] = field(default_factory=list)  # playbooks/<name>.md this agent runs
    # Per-skill settings for this agent (see ASSIGNMENT_FIELDS). A skill not listed keeps the defaults.
    assignments: dict[str, dict] = field(default_factory=dict)
    # False when `assignments:` in agent.yaml isn't a mapping: nobody can tell what was meant, so
    # every skill stays off until it's fixed.
    assignments_valid: bool = True

    def assignment(self, skill: str) -> dict:
        if not self.assignments_valid:
            return dict(SWITCHED_OFF)
        return self.assignments.get(skill) or {}

    def assigned(self, skill: str) -> bool:
        """Installed and not switched off for this agent. Switching off takes effect on the next call."""
        return skill in self.installed_skills() and self.assignment(skill).get("enabled", True) is not False

    def may_write(self, skill: str) -> bool:
        """Commit, confirm or post through this skill. Installed skills keep writing unless set to false."""
        return self.assignment(skill).get("writes", True) is not False

    def opens_for(self, skill: str) -> int:
        """Paid SiftMap opens per pull for this skill: the assignment's ceiling, never above the agent's."""
        ceiling = self.assignment(skill).get("paid_opens_per_pull")
        return self.detail_opens_per_pull if ceiling is None else min(int(ceiling), self.detail_opens_per_pull)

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
    """An agent opens paid property detail only when its agent.yaml says how many. A bad value means none."""
    if raw is None or raw == "" or isinstance(raw, bool):
        return 0
    try:
        number = int(raw)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return 0
    return max(0, number)


ASSIGNMENT_FIELDS = {
    "enabled": bool,  # false switches the skill off for this agent; the installed copy stays
    "writes": bool,  # false: read and preview only, no commit, confirm or post
    "paid_opens_per_pull": int,  # ceiling under the agent's detail_opens_per_pull
    "note": str,  # why this agent's settings differ
}


# What a setting nobody can read means: the skill is off, never wider than intended.
SWITCHED_OFF = {"enabled": False, "writes": False, "paid_opens_per_pull": 0}


def assignment_problems(name: str, raw: object) -> list[str]:
    if raw is None:
        return []
    if not isinstance(raw, dict):
        return [f"{name}: assignments must map a skill name to its settings, so every skill is off until it's fixed"]
    problems = []
    for skill, settings in raw.items():
        if not isinstance(settings, dict):
            problems.append(f"{name}/{skill}: settings must be a mapping")
            continue
        for key, value in settings.items():
            kind = ASSIGNMENT_FIELDS.get(key)
            if kind is None:
                problems.append(f"{name}/{skill}: unknown setting '{key}' (use {', '.join(ASSIGNMENT_FIELDS)})")
            elif not isinstance(value, kind) or (kind is int and (isinstance(value, bool) or value < 0)):
                problems.append(f"{name}/{skill}: {key} must be {'a whole number >= 0' if kind is int else kind.__name__}")
    return problems


def _assignments(name: str, raw: object) -> dict[str, dict]:
    problems = assignment_problems(name, raw)
    if problems:
        # A malformed assignment is switched off, never widened.
        print(f"[registry] {'; '.join(problems)}", flush=True)
    out: dict[str, dict] = {}
    for skill, settings in (raw or {}).items() if isinstance(raw, dict) else ():
        clean = {k: v for k, v in (settings or {}).items() if k in ASSIGNMENT_FIELDS} if isinstance(settings, dict) else {}
        if any(p.startswith(f"{name}/{skill}:") for p in problems):
            clean = dict(SWITCHED_OFF)
        out[str(skill)] = clean
    return out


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
        assignments=_assignments(data["name"], data.get("assignments")),
        assignments_valid=data.get("assignments") is None or isinstance(data["assignments"], dict),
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

