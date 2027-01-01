"""Give existing employees a Brain identity folder without changing their configuration.

Creates only missing files. Never overwrites agent.yaml, CLAUDE.md, skills, schedules or an
existing learning page. Employees without a learning goal keep their prior prompt.
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.learning import ensure_identity, reviewer_for  # noqa: E402
from app.registry import load_agents  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("agents", nargs="*", help="Agent ids to initialize. Default: every installed employee.")
    args = parser.parse_args()
    team = load_agents()
    wanted = args.agents or sorted(team)
    missing = [name for name in wanted if name not in team]
    if missing:
        parser.error("Unknown agent: " + ", ".join(missing))
    created = []
    for name in wanted:
        agent = team[name]
        before = {p.relative_to(agent.cwd).as_posix() for p in agent.cwd.rglob("*") if p.is_file()}
        path = ensure_identity(agent.cwd, agent.name, reviewer_for(agent))
        after = {p.relative_to(agent.cwd).as_posix() for p in agent.cwd.rglob("*") if p.is_file()}
        if after - before:
            created.append(f"{name}: {path.relative_to(agent.cwd).as_posix()}")
    if created:
        print("Initialized:")
        print("\n".join(created))
    else:
        print("No files changed. Existing Brain folders were left in place.")


if __name__ == "__main__":
    main()
