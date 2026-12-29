"""Resolve canonical skill folders under Skills/ (flat or category/<skill>)."""
from __future__ import annotations

from pathlib import Path

# Skills/<category>/<skill>/ — keep in sync with Skills/README.md
CATEGORIES = ("marketing", "sales", "research", "operations")


def skills_root(repo: Path) -> Path:
    return repo / "Skills"


def find_skill_dir(repo: Path, skill: str) -> Path | None:
    """Return Skills/.../<skill> that has SKILL.md, or None."""
    root = skills_root(repo)
    direct = root / skill
    if (direct / "SKILL.md").is_file():
        return direct
    matches: list[Path] = []
    for cat in CATEGORIES:
        candidate = root / cat / skill
        if (candidate / "SKILL.md").is_file():
            matches.append(candidate)
    if not matches:
        # Any nested SKILL.md whose parent is named <skill> (depth 2 under Skills/)
        for skill_md in root.glob("*/*/SKILL.md"):
            if skill_md.parent.name == skill:
                matches.append(skill_md.parent)
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise RuntimeError(
            f"Skill {skill!r} found in multiple places: "
            + ", ".join(p.relative_to(repo).as_posix() for p in matches)
        )
    return None


def require_skill_dir(repo: Path, skill: str) -> Path:
    found = find_skill_dir(repo, skill)
    if found is None:
        raise FileNotFoundError(f"Skills/.../{skill}/SKILL.md not found")
    return found


def iter_skill_dirs(repo: Path) -> list[Path]:
    """Every canonical skill folder (has SKILL.md), sorted by skill name."""
    root = skills_root(repo)
    if not root.is_dir():
        return []
    found: dict[str, Path] = {}
    for skill_md in root.glob("*/SKILL.md"):
        found[skill_md.parent.name] = skill_md.parent
    for skill_md in root.glob("*/*/SKILL.md"):
        name = skill_md.parent.name
        if name in found and found[name] != skill_md.parent:
            raise RuntimeError(
                f"Duplicate skill {name!r}: "
                f"{found[name].relative_to(repo)} and {skill_md.parent.relative_to(repo)}"
            )
        found[name] = skill_md.parent
    return [found[k] for k in sorted(found)]
