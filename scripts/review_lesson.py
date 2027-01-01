"""Approve or refuse one proposed lesson. In chat, the same decisions go through app/lesson_chat.py.

A refusal saves no lesson. An approval copies only the exact stored lesson text.
Memory-mode queues live in the running process. This command cannot see them.
Durable DATABASE_URL storage survives a restart. A --reviewer flag is not authentication.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import learning  # noqa: E402


def _fail(message: str, code: int = 2) -> None:
    print(message, file=sys.stderr)
    raise SystemExit(code)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="Show pending proposals for this company")
    decide = sub.add_parser("decide", help="Approve or refuse one proposal")
    decide.add_argument("proposal_id")
    decide.add_argument("decision", choices=("approve", "refuse"))
    decide.add_argument("--reviewer", default="", help="Must match LEARNING_ACTOR; the flag alone is not authority")
    decide.add_argument("--lesson", help="Must match the stored lesson exactly when approving")
    args = parser.parse_args()

    if problem := learning.cli_storage_problem():
        _fail(problem)

    actor = os.environ.get("LEARNING_ACTOR", "").strip()
    if args.command == "list":
        if not actor:
            _fail("LEARNING_ACTOR is required to list pending lessons. A missing reviewer sees nothing.")
        print(json.dumps(learning.pending_for_reviewer(actor), indent=2, ensure_ascii=False))
        return

    if not actor:
        _fail("LEARNING_ACTOR is required. A --reviewer flag alone cannot authenticate a reviewer.")
    if args.reviewer and args.reviewer.strip().casefold() != actor.casefold():
        _fail("The --reviewer flag does not match LEARNING_ACTOR.")
    result = learning.decide(
        args.proposal_id, args.decision, reviewer=actor, lesson=args.lesson, actor=actor,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    if not result.get("ok"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
