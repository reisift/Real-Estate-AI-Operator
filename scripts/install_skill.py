"""Install a skill on an agent — only after it's been routed to the cheapest model that holds quality.

    python scripts/install_skill.py datasift-record-lookup diggs

Refuses unless Skills/<skill> has:
  - ab_cases.yaml (the A/B cases)
  - a matching latest A/B log entry for these cases, SKILL.md and scripts
  - the tested primary and Sonnet fallback (written by scripts/ab_test_skill.py --apply)
  - every skill it runs as a step already installed on this agent
Then writes its skill.yaml (scripts/skill_manifest.py) and copies Skills/<skill> to
agents/<agent>/.claude/skills/<skill>. Rules: reference/models.md. Afterwards run the changed
assignments' tests and lock them: python scripts/assignments.py accept
"""
from __future__ import annotations

import os
import re
import shutil
import stat
import sys
import time
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parents[1]

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ab_test_skill import BASELINE, fingerprint  # noqa: E402
from skill_paths import find_skill_dir  # noqa: E402


def routing_problems(skill: str) -> list[str]:
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", skill):
        return ["Expected a skill name, not a path"]
    src = find_skill_dir(REPO, skill)
    if src is None or not (src / "SKILL.md").is_file():
        return [f"Skills/.../{skill}/SKILL.md not found"]
    rel = src.relative_to(REPO).as_posix()
    if not (src / "ab_cases.yaml").is_file():
        return [f"no {rel}/ab_cases.yaml — write the A/B cases (see datasift-record-lookup)"]
    models_md = (REPO / "reference" / "models.md").read_text(encoding="utf-8")
    rows = [line for line in models_md.splitlines() if line.startswith("| ") and f"| `{skill}` |" in line]
    text = (src / "SKILL.md").read_text(encoding="utf-8")
    try:
        front = yaml.safe_load(text.split("\n---", 1)[0].removeprefix("---")) if text.startswith("---") else {}
    except yaml.YAMLError as e:
        return [f"SKILL.md frontmatter isn't valid YAML (quote any value containing ': '): {e.problem}"]
    model = (front or {}).get("model") or {}
    primary = model.get("primary")
    if (
        not primary or model.get("fallback") != BASELINE or not rows
        or f"| `{BASELINE}`:" not in rows[-1] or f"| Winner `{primary}`" not in rows[-1]
        or f"<!-- ab:{fingerprint(src, text)} -->" not in rows[-1]
    ):
        return [f"missing or stale {BASELINE} benchmark — run: python scripts/ab_test_skill.py {skill} --apply"]
    return []


def _clear_readonly_and_retry(func, path, _exc) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: Path) -> None:
    """rmtree that survives OneDrive / Windows marking folders read-only."""
    for _ in range(10):
        try:
            shutil.rmtree(path, onexc=_clear_readonly_and_retry)
            return
        except PermissionError:
            time.sleep(0.5)  # OneDrive can hold a lock for a moment
    shutil.rmtree(path, onexc=_clear_readonly_and_retry)


def main() -> int:
    if len(sys.argv) != 3:
        print(__doc__)
        return 1
    skill, agent = sys.argv[1], sys.argv[2].lower()
    agent_dir = REPO / "agents" / agent
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", agent) or not (agent_dir / "agent.yaml").is_file():
        print(f"No agent '{agent}' in agents/")
        return 1
    problems = routing_problems(skill)
    if problems:
        print(f"Not installing {skill} on {agent}. It hasn't been routed to a model yet (reference/models.md):")
        for p in problems:
            print(f"  - {p}")
        return 3
    src = find_skill_dir(REPO, skill)
    assert src is not None  # routing_problems already verified
    sys.path.insert(0, str(REPO))
    from app.skills import import_scripts

    broken = import_scripts(src / "scripts")
    if broken:
        print(f"Not installing {skill} on {agent}. A script failed to import the way the gateway loads it:")
        for item in broken:
            print(f"  - {src.relative_to(REPO).as_posix()}/scripts/{item}")
        return 1
    from app import fingerprint

    skills_dir = agent_dir / ".claude" / "skills"
    missing = [s for s in fingerprint.steps(src) if not (skills_dir / s / "SKILL.md").is_file()]
    if missing:
        print(f"Not installing {skill} on {agent}. It runs these skills as steps, and {agent} doesn't have them:")
        for step in missing:
            print(f"  - python scripts/install_skill.py {step} {agent}")
        return 1
    import skill_manifest

    manifest = skill_manifest.write(skill)
    dest = skills_dir / skill
    if dest.exists():
        remove_tree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns("__pycache__"))
    print(f"Installed {skill} on {agent} ← {src.relative_to(REPO).as_posix()}")
    print(f"  → {dest.relative_to(REPO).as_posix()} (manifest {manifest.relative_to(REPO).as_posix()})")
    import skill_tests

    for gap in skill_tests.undeclared([skill]):
        print(f"Before it can be locked: {gap}. Start from templates/skill/test_example.py.txt")
    print("Next: python scripts/assignments.py accept (runs this skill's tests, then locks it). "
          "Then the adapter in app/skills.py (if new), the agent's CLAUDE.md and TEAM.md, and deploy.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
