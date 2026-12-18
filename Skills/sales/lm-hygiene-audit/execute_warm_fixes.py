#!/usr/bin/env python3
"""
execute_warm_fixes.py — HISTORICAL ONE-OFF (April 28, 2026 Warm audit).

This script applied four hand-coded fixes for the original Warm audit run.
It is preserved for the audit trail only. For any future Warm cleanup,
use the generic CSV-driven executor: execute.py --csv <warm-audit.csv>.

Hard-coded actions the operator approved:
  1. 5631 Obrien Ln       — complete COLD task, add WARM task
  2. 2114 53Rd St S       — update status → Warm Lead, complete COLD task, add WARM task
  3. 1711 San Mateo Dr    — delete duplicate WARM task
  4. 2564 Langdon Ave S   — complete HOT task (WARM already exists)

LESSON LEARNED FROM THIS RUN: completing a Follow-Up task triggers a sequence
loop that respawns a new task of the same type. Use delete_task for QA cleanup
where the intent is "remove this task entirely." See REFERENCE.md.
"""

from __future__ import annotations
import argparse
import sys
from pathlib import Path

# Bootstrap: put Shared/clients on the path
HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                     # noqa: E402
from throttle import Throttle                     # noqa: E402

WARM_PRESET_UUID = "1624c35e-d2ed-43f3-a2ee-8eec8621eecf"

# Action plan — explicit per record
ACTIONS = [
    {
        "label": "5631 Obrien Ln, Jacksonville",
        "property_uuid": "2c09aa68-62ad-45de-b744-e62013ee4e37",
        "card_uuid": "c8d07bdc-27db-4789-b186-da09ce6a8d6c",
        "status_update": None,          # status already correct
        "complete_task_uuids": ["eeb46a21-bf6f-4a3b-ba92-6c66f90fc986"],
        "delete_task_uuids":   [],
        "create_warm_task":    True,
    },
    {
        "label": "2114 53Rd St S, Gulfport",
        "property_uuid": "e01f9a16-aaaf-46ec-b538-31c31531b8ce",
        "card_uuid": "807ca1c1-dd6f-49f5-9c7d-716265f85653",
        "status_update": "Warm Lead",
        "complete_task_uuids": ["8a9b6717-064e-430c-b595-955c59e40273"],
        "delete_task_uuids":   [],
        "create_warm_task":    True,
    },
    {
        "label": "1711 San Mateo Dr, Dunedin",
        "property_uuid": "a4e0694f-028a-4193-875b-cd6d2f0c4b60",
        "card_uuid": "cf62c3cf-6c64-4c34-aeae-d630b24f4b3a",
        "status_update": None,
        "complete_task_uuids": [],
        # Both tasks are WARM Follow-Up duplicates with identical due date.
        # Delete the second one (keeps the original).
        "delete_task_uuids":   ["ffd555c0-41ee-4a91-b6cf-e3d703788783"],
        "create_warm_task":    False,
    },
    {
        "label": "2564 Langdon Ave S, St Petersburg",
        "property_uuid": "8032e585-3eb5-4fe6-a8b3-4d73cf428e5a",
        "card_uuid": "b78bfd12-9632-4539-89cf-faebb7b294af",
        "status_update": None,
        "complete_task_uuids": ["5a993a76-43c2-44c8-947d-151673263848"],  # HOT task
        "delete_task_uuids":   [],
        "create_warm_task":    False,    # WARM already exists
    },
]


def run(execute: bool) -> int:
    crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
    mode = "EXECUTE" if execute else "DRY RUN"
    print(f"=== {mode} ===\n")

    for action in ACTIONS:
        label = action["label"]
        puuid = action["property_uuid"]
        print(f"--- {label} ({puuid}) ---")

        # Step 1: status update if needed
        if action["status_update"]:
            target = action["status_update"]
            print(f"  PATCH status → {target!r}")
            r = crm.update_status(puuid, target, dry_run=not execute)
            if execute:
                print(f"    response: {r}")

        # Step 2: complete tasks
        for tuuid in action["complete_task_uuids"]:
            print(f"  POST complete task {tuuid}")
            r = crm.complete_task(tuuid, dry_run=not execute)
            if execute:
                print(f"    response: {r}")

        # Step 3: delete tasks
        for tuuid in action["delete_task_uuids"]:
            print(f"  DELETE task {tuuid}")
            r = crm.delete_task(tuuid, dry_run=not execute)
            if execute:
                print(f"    response: {r}")

        # Step 4: create WARM Follow-Up task if needed
        if action["create_warm_task"]:
            print("  POST create-by-preset (WARM Follow-Up)")
            r = crm.create_task_by_preset(
                puuid, preset_uuid=WARM_PRESET_UUID, dry_run=not execute,
            )
            if execute:
                print(f"    response: {r}")

        # Step 5: re-fetch state so the operator can verify
        if execute:
            rec = crm.get_record(puuid)
            tasks = crm.get_tasks(puuid, completed=False)
            print(f"  → final state: status={rec.get('status')!r}, "
                  f"open_tasks={len(tasks)}")
            for t in tasks:
                print(f"      - {t.get('title')!r}  (uuid={t.get('uuid')})")
        print()

    print(f"=== {mode} complete ===")
    return 0


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--execute", action="store_true",
                   help="Actually hit the API (default: dry run)")
    args = p.parse_args()
    return run(execute=args.execute)


if __name__ == "__main__":
    sys.exit(main())
