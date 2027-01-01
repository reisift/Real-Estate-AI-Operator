"""Create a chat-only hire with an explicit job and a reviewable learning goal."""
from __future__ import annotations

import argparse
import re
import shutil
import sys
from pathlib import Path
from string import Template

import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import config  # noqa: E402
from app.learning import ensure_identity, identity_conflict  # noqa: E402
from app.registry import load_agents  # noqa: E402


def sentence(value: str) -> str:
    value = " ".join(value.split())
    if not value or len(value) > 300:
        raise argparse.ArgumentTypeError("Use a short, non-empty answer (up to 300 characters).")
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name", help="Lowercase folder ID, for example casey")
    parser.add_argument("--display-name", type=sentence)
    parser.add_argument("--role", type=sentence, required=True, help="Job title")
    parser.add_argument("--job", type=sentence, required=True, help="What help can this person offer today?")
    parser.add_argument("--learn", type=sentence, required=True, help="Question this person should help you answer")
    parser.add_argument("--measure", type=sentence, required=True, help="Evidence that would show improvement")
    parser.add_argument("--reviewer", type=sentence, default="Operator")
    args = parser.parse_args()
    name = args.name
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,39}", name) or re.fullmatch(r"con|prn|aux|nul|(?:com|lpt)[0-9]", name):
        parser.error("Choose a lowercase agent ID starting with a letter, using letters, digits or underscores.")
    display = args.display_name or name.replace("_", " ").title()
    base = (ROOT / config.AGENTS_DIR).resolve()
    dest = base / name
    if base.is_relative_to((ROOT / "brain").resolve()):
        parser.error("Keep agent profiles outside the shared brain. Check AGENTS_DIR.")
    if dest.exists() or dest.is_symlink():
        parser.error(f"{dest} already exists. No files changed.")
    if identity_conflict(dest, name):
        parser.error("That identity is already used by another employee. No files changed.")
    for other in load_agents().values():
        names = {other.name.casefold(), (other.display_name or "").casefold()}
        if names & {name, display.casefold()} or (other.channel or "").lstrip("#").casefold() == name:
            parser.error("Choose a name and channel distinct from the existing team.")

    template = ROOT / "templates" / "agent"
    manifest = yaml.safe_load((template / "agent.yaml").read_text(encoding="utf-8"))
    manifest.update(
        name=name, display_name=display, channel=f"#{name}", role=args.role, job_for_operator=args.job,
        introduction=f"I'm {display}, your {args.role}. I can talk through what you share here.",
        detail_opens_per_pull=0, assignments={}, schedules=[], brain=[], playbooks=[],
    )
    persona = (template / "CLAUDE.md").read_text(encoding="utf-8").replace("Example", display)
    profile = Template((template / "brain" / "learning.md").read_text(encoding="utf-8")).substitute(
        question=args.learn, measure=args.measure, reviewer=args.reviewer,
    )
    # Validate identity before publishing. The registry ignores a folder without agent.yaml.
    files = {
        "CLAUDE.md": persona,
        "brain/learning.md": profile,
        "agent.yaml": yaml.safe_dump(manifest, sort_keys=False, allow_unicode=True),
    }
    published = False
    try:
        dest.mkdir(parents=True, exist_ok=False)
        published = True
        (dest / "brain").mkdir()
        ensure_identity(dest, name, args.reviewer)
        for rel, text in files.items():
            with (dest / rel).open("x", encoding="utf-8") as handle:
                handle.write(text)
    except (OSError, ValueError) as exc:
        if published and dest.exists():
            shutil.rmtree(dest, ignore_errors=True)
        parser.error(f"Could not finish creating {dest}. No files changed. {exc}")
    print(f"Created {dest} (chat only). Review agent.yaml, CLAUDE.md and brain/.")
    print("No skills or schedules added. Follow guides/HOW_TO_ADD_AN_AGENT.md from step 2.")


if __name__ == "__main__":
    main()
