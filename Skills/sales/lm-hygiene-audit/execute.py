#!/usr/bin/env python3
"""
execute.py — generic CSV-driven executor for LM hygiene audit fixes.

Reads an audit CSV (lm-hygiene-YYYY-MM-DD-<phase>.csv), classifies each row
into one of FCRE's approved write patterns, and either prints the plan
(default — dry run) or executes it (--execute).

Approved write patterns (Tyler, April 28, 2026):

  off-board-status (status in {listed, sold}):
      → move card from current phase to Lost Deal column.
      Sequence auto-updates status. No status PATCH from us.

  terminal-on-active (status in {Ghosting Lead, not_interested, Dead Lead, lost_deal}):
      → move card to matching terminal column.
      Sequence auto-updates status.

  unknown-status (status in {close_out, follow_up}):
      → delete all open tasks, then delete card from board.
      Property record stays; just removed from LM board.

  mismatch:
      Per-row decision; currently hand-coded. Single record on Cold:
      3019 3Rd Ave N (status=new_lead in Cold phase) →
        delete non-COLD open tasks, PATCH status → Cold Lead, ensure COLD task.

  wrong-task:
      Per-row decision; currently hand-coded. Single record on Cold:
      212 N Glen Ave (status=Cold Lead, has WARM Follow-Up) →
        delete non-COLD open tasks, ensure COLD task.

Default: DRY RUN. Pass --execute to hit the API.

Important behaviors learned in production:
  - Use DELETE to remove a task (COMPLETE respawns via sequence loop).
  - Card MOVE triggers sequences that update status — don't double-fire by
    PATCHing status separately.
"""

from __future__ import annotations
import argparse
import csv
import sys
from pathlib import Path
from typing import Optional

# Bootstrap: put Shared/clients on the path
HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                     # noqa: E402
from throttle import Throttle                     # noqa: E402

# ── LM board column UUIDs (resolved April 28, 2026) ───────────────────────────

LM_COLUMNS = {
    "new_lead":              "3e25a2cd-b5e9-49c6-b242-640ad29630b4",
    "no_contact_new":        "5e74b242-43b9-4d85-a7bf-bf37f7fea36d",
    "nurture_new":           "1f7a9f1e-d8bf-4863-badb-e8faf26f2457",
    "cold":                  "00e807ec-348b-410c-923d-d1244a5c9cc2",
    "warm":                  "8f3374d8-93c5-487d-8dfa-8acea7fb43c7",
    "hot":                   "1a7d1fda-0fda-4fa0-aa4e-ecb17d1ba915",
    "send_to_acquisitions":  "3c6bee10-00e2-42e3-95a1-a54af71c6fb2",
    "needs_review":          "34656a91-190e-48cd-8ccf-368244000923",
    "became_buyer":          "0a560ba4-fc3d-42be-8fb2-468df5b9c368",
    "ghosting":              "2d886e82-0ce8-4cc3-8abc-cffc04fc452a",
    "not_interested":        "5ec76739-4412-4963-be49-9ba92102848f",
    "dead_lead":             "aced3bdc-aeab-44e6-8701-c88b0e6a2690",
    "lost_deal":             "a87093ba-8a7a-4afa-9f90-0e281436789a",
}

# Phase title → source column UUID lookup (for parsing audit CSV's current_phase)
PHASE_TITLE_TO_COLUMN = {
    "new lead (unqualified)":         LM_COLUMNS["new_lead"],
    "no contact new lead (unqualified)": LM_COLUMNS["no_contact_new"],
    "nurture new lead (unqualified)": LM_COLUMNS["nurture_new"],
    "cold leads (qualified)":         LM_COLUMNS["cold"],
    "warm leads (qualified)":         LM_COLUMNS["warm"],
    "hot leads (qualified)":          LM_COLUMNS["hot"],
    "send to acquisitions":           LM_COLUMNS["send_to_acquisitions"],
    "needs review":                   LM_COLUMNS["needs_review"],
    "became buyer":                   LM_COLUMNS["became_buyer"],
    "ghosting lead":                  LM_COLUMNS["ghosting"],
    "not interested anymore":         LM_COLUMNS["not_interested"],
    "dead lead":                      LM_COLUMNS["dead_lead"],
    "lost deal":                      LM_COLUMNS["lost_deal"],
}

# Terminal status → target column UUID
TERMINAL_STATUS_TO_COLUMN = {
    "Ghosting Lead":  LM_COLUMNS["ghosting"],
    "Dead Lead":      LM_COLUMNS["dead_lead"],
    "not_interested": LM_COLUMNS["not_interested"],
    "lost_deal":      LM_COLUMNS["lost_deal"],
}

OFF_BOARD_TO_LOST_DEAL = {"listed", "sold"}

UNKNOWN_TO_DELETE = {"close_out", "follow_up"}

# Task presets
PRESETS = {
    "Call New Lead":         "44be0968-a2a8-4982-8943-d046a5410378",
    "No Contact New Lead":   "8ebbd085-a223-48bc-9eba-af2bf533fe11",
    "Nurture New Lead":      "94789d91-3a6e-458f-943f-b83f3d088036",
    "COLD Follow-Up":        "ca4b3e92-0277-4324-bd87-1a62bd466939",
    "WARM Follow-Up":        "1624c35e-d2ed-43f3-a2ee-8eec8621eecf",
    "HOT Follow-Up":         "c3473bb2-d6fc-4b89-99d4-758f2a4243e2",
}


# ── Plan classes ──────────────────────────────────────────────────────────────

class Action:
    """One write call."""
    def __init__(self, kind: str, **kwargs):
        self.kind = kind
        self.kwargs = kwargs
    def describe(self) -> str:
        if self.kind == "move_card":
            return (f"  MOVE card {self.kwargs['card_uuid'][:8]}… "
                    f"from {self.kwargs['from_col_name']} → {self.kwargs['to_col_name']}")
        if self.kind == "delete_card":
            return f"  DELETE card {self.kwargs['card_uuid'][:8]}… (off LM board)"
        if self.kind == "delete_open_tasks_not_matching":
            return (f"  DELETE all open tasks NOT matching '{self.kwargs['keep_keyword']}' "
                    f"on property {self.kwargs['property_uuid'][:8]}…")
        if self.kind == "delete_all_open_tasks":
            return f"  DELETE all open tasks on property {self.kwargs['property_uuid'][:8]}…"
        if self.kind == "update_status":
            return (f"  PATCH status → {self.kwargs['target']!r} "
                    f"on property {self.kwargs['property_uuid'][:8]}…")
        if self.kind == "ensure_task":
            return (f"  ENSURE task '{self.kwargs['preset_name']}' exists on "
                    f"property {self.kwargs['property_uuid'][:8]}…")
        return f"  {self.kind}({self.kwargs})"


def plan_for_row(row: dict) -> tuple[Optional[str], list[Action]]:
    """Return (skip_reason, actions). skip_reason is non-empty if we skip the row."""
    issue = row["issue_type"]
    status = row["current_status"]
    phase_title = row["current_phase"]
    card = row["card_uuid"]
    prop = row["record_uuid"]

    src_col = PHASE_TITLE_TO_COLUMN.get(phase_title.lower())
    if not src_col and issue != "no-action":
        return f"unknown current_phase: {phase_title!r}", []

    if issue == "no-action":
        return None, []

    # Off-board-status (listed, sold) → move to Lost Deal
    if issue == "off-board-status" and status in OFF_BOARD_TO_LOST_DEAL:
        return None, [Action(
            "move_card",
            card_uuid=card, from_col=src_col, to_col=LM_COLUMNS["lost_deal"],
            from_col_name=phase_title, to_col_name="Lost Deal",
        )]

    # Terminal-on-active (Ghosting/Dead/not_interested) → move to matching terminal
    if issue == "terminal-on-active" and status in TERMINAL_STATUS_TO_COLUMN:
        target = TERMINAL_STATUS_TO_COLUMN[status]
        target_name = {v: k for k, v in LM_COLUMNS.items()}[target]
        return None, [Action(
            "move_card",
            card_uuid=card, from_col=src_col, to_col=target,
            from_col_name=phase_title, to_col_name=target_name,
        )]

    # Unknown-status (close_out, follow_up) → delete tasks + delete card
    if issue == "unknown-status" and status in UNKNOWN_TO_DELETE:
        return None, [
            Action("delete_all_open_tasks", property_uuid=prop),
            Action("delete_card", card_uuid=card, from_col=src_col,
                   from_col_name=phase_title),
        ]

    # Mismatch — single record on Cold (3019 3Rd Ave N): new_lead status
    if issue == "mismatch" and status == "new_lead":
        return None, [
            Action("delete_open_tasks_not_matching",
                   property_uuid=prop, keep_keyword="COLD"),
            Action("update_status", property_uuid=prop, target="Cold Lead"),
            Action("ensure_task", property_uuid=prop,
                   preset_name="COLD Follow-Up"),
        ]

    # Wrong-task — single record on Cold (212 N Glen Ave): Cold Lead w/ wrong task
    if issue == "wrong-task" and status == "Cold Lead":
        return None, [
            Action("delete_open_tasks_not_matching",
                   property_uuid=prop, keep_keyword="COLD"),
            Action("ensure_task", property_uuid=prop,
                   preset_name="COLD Follow-Up"),
        ]

    return f"unhandled: issue={issue!r}, status={status!r}", []


# ── Action runners ────────────────────────────────────────────────────────────

def execute_action(crm: CRMClient, a: Action, *, dry: bool) -> None:
    if a.kind == "move_card":
        crm.move_card(
            a.kwargs["card_uuid"],
            from_column_uuid=a.kwargs["from_col"],
            to_column_uuid=a.kwargs["to_col"],
            dry_run=dry,
        )
    elif a.kind == "delete_card":
        crm.delete_card(
            a.kwargs["card_uuid"],
            from_column_uuid=a.kwargs["from_col"],
            dry_run=dry,
        )
    elif a.kind == "delete_all_open_tasks":
        tasks = crm.get_tasks(a.kwargs["property_uuid"], completed=False)
        for t in tasks:
            crm.delete_task(t["uuid"], dry_run=dry)
    elif a.kind == "delete_open_tasks_not_matching":
        kw = a.kwargs["keep_keyword"].lower()
        tasks = crm.get_tasks(a.kwargs["property_uuid"], completed=False)
        for t in tasks:
            if kw not in (t.get("title") or "").lower():
                crm.delete_task(t["uuid"], dry_run=dry)
    elif a.kind == "update_status":
        crm.update_status(a.kwargs["property_uuid"], a.kwargs["target"], dry_run=dry)
    elif a.kind == "ensure_task":
        preset_name = a.kwargs["preset_name"]
        preset_uuid = PRESETS[preset_name]
        # Re-fetch open tasks; only create if no matching task already there
        tasks = crm.get_tasks(a.kwargs["property_uuid"], completed=False)
        kw = preset_name.lower().split()[0]   # "COLD", "WARM", "HOT", "Call", etc.
        if not any(kw in (t.get("title") or "").lower() for t in tasks):
            crm.create_task_by_preset(
                a.kwargs["property_uuid"], preset_uuid=preset_uuid, dry_run=dry,
            )


# ── Main ──────────────────────────────────────────────────────────────────────

def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--csv", required=True, help="Audit CSV path")
    p.add_argument("--execute", action="store_true",
                   help="Actually hit the API (default: dry run)")
    args = p.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_absolute():
        csv_path = (FCRE_ROOT / "Administrative/QA/Resources/audits" / args.csv).resolve()

    crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
    mode = "EXECUTE" if args.execute else "DRY RUN"
    print(f"=== {mode} — {csv_path.name} ===\n")

    plans: list[tuple[dict, list[Action]]] = []
    skipped: list[tuple[dict, str]] = []

    with open(csv_path) as f:
        for row in csv.DictReader(f):
            skip, actions = plan_for_row(row)
            if skip:
                skipped.append((row, skip))
            elif actions:
                plans.append((row, actions))

    # Summary by issue type
    by_issue: dict[str, int] = {}
    for row, _ in plans:
        by_issue[row["issue_type"]] = by_issue.get(row["issue_type"], 0) + 1
    print("Plan breakdown by issue_type:")
    for issue, n in sorted(by_issue.items(), key=lambda kv: -kv[1]):
        print(f"  {n:4}  {issue}")
    print(f"  {len(skipped):4}  SKIPPED (unhandled)\n")

    if skipped:
        print("Skipped rows:")
        for row, reason in skipped[:20]:
            print(f"  {reason}  ({row['address']}, {row['city']})")
        print()

    # Execute (or print) each plan
    n_writes = 0
    for row, actions in plans:
        if not args.execute:
            print(f"[{row['issue_type']}] {row['address']}, {row['city']} — {row['current_status']!r}")
            for a in actions:
                print(a.describe())
                n_writes += 1
        else:
            for a in actions:
                try:
                    execute_action(crm, a, dry=False)
                    n_writes += 1
                except Exception as e:
                    print(f"  !! ERROR on {row['address']} action={a.kind}: {e}")

    if not args.execute:
        print(f"\nDRY RUN — {len(plans)} record(s), {n_writes} write(s) planned.")
    else:
        print(f"\nEXECUTE complete — {n_writes} write(s) issued across {len(plans)} record(s).")

    return 0


if __name__ == "__main__":
    sys.exit(main())
