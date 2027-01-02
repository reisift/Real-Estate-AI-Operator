"""Check the configured playbook owner's proposed provider assignments, offline. No installations."""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
BOOK = "multi-skip-trace-and-score"


def recipe(path, *, sources=None, validator=None, score_only=False):
    blocks = re.findall(r"^~~~yaml\s*\n(.*?)^~~~\s*$", path.read_text(encoding="utf-8"), re.S | re.M)
    if len(blocks) != 1:
        raise ValueError("Expected one provider recipe in the playbook.")
    config = yaml.safe_load(blocks[0])
    if score_only and sources is not None:
        raise ValueError("Choose sources or scoring only.")
    selected = config["sources"] if sources is None else sources
    if score_only:
        selected = []
    if not isinstance(selected, list) or (not selected and not score_only):
        raise ValueError("Choose at least one source or explicitly request scoring only.")
    steps = [*selected, config["validator"] if validator is None else validator]
    if any(not isinstance(s, str) or not re.fullmatch(r"[a-z][a-z0-9-]*", s) for s in steps):
        raise ValueError("Invalid skill name.")
    if len(set(steps)) != len(steps):
        raise ValueError("Only one invocation per selected provider. Check the validator too.")
    return steps


def plan(agents, steps):
    owners = [a for a in agents.values() if BOOK in a.playbooks]
    if len(owners) != 1:
        raise ValueError("Assign this playbook to one employee before planning.")
    owner = owners[0]
    installed = set(owner.installed_skills())
    rows = []
    for i, skill in enumerate(steps):
        state = "missing"
        if skill in installed:
            state = "enabled" if owner.assigned(skill) else "disabled"
        rows.append({"owner": owner.name, "skill": skill, "assignment": state,
                     "role": "validator" if i == len(steps)-1 else "source"})
    return rows


def finish_record(items, day, **options):
    """One private combined preview per property. Never post each source first."""
    import trace_family
    return trace_family.finish(items, day, **options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group()
    choice.add_argument("--sources", nargs="+")
    choice.add_argument("--score-only", action="store_true")
    parser.add_argument("--validator")
    args = parser.parse_args()
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"
    sys.path.insert(0, str(ROOT))
    from app.registry import load_agents

    try:
        steps = recipe(ROOT / "playbooks" / (BOOK + ".md"), **vars(args))
        rows = plan(load_agents(), steps)
    except (KeyError, ValueError, yaml.YAMLError) as exc:
        parser.error(str(exc))
    print("Assignment preview only. No credential checks, provider calls or spend.")
    for row in rows:
        print(row["owner"], row["role"], row["skill"], row["assignment"], sep="  ")


if __name__ == "__main__":
    main()
