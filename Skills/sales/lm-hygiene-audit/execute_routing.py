#!/usr/bin/env python3
"""
execute_routing.py — read a routing CSV (one row per record with a
target_column_uuid) and move every card to its target column.

The source column for every record is the Needs Review column on the LM
board (since this routing CSV was built from a Needs Review audit). The
SiftLine sequences Tyler set up handle status updates, task clearing, and
card removal for terminal columns.

Default: DRY RUN. Pass --execute to hit the API.
"""
from __future__ import annotations
import argparse
import csv
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                      # noqa: E402
from throttle import Throttle                      # noqa: E402

NEEDS_REVIEW_COLUMN = "34656a91-190e-48cd-8ccf-368244000923"


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--csv", required=True)
    p.add_argument("--execute", action="store_true")
    p.add_argument("--workers", type=int, default=8)
    args = p.parse_args()

    csv_path = Path(args.csv)
    if not csv_path.is_absolute():
        csv_path = (FCRE_ROOT / "Administrative/QA/Resources/audits" / args.csv).resolve()

    crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
    mode = "EXECUTE" if args.execute else "DRY RUN"
    print(f"=== {mode} — {csv_path.name} ===\n")

    with open(csv_path) as f:
        rows = [r for r in csv.DictReader(f)
                if r["target_column_uuid"] and r["card_uuid"]]

    print(f"Records to move: {len(rows)}")

    def move_one(r):
        try:
            crm.move_card(
                r["card_uuid"],
                from_column_uuid=NEEDS_REVIEW_COLUMN,
                to_column_uuid=r["target_column_uuid"],
                dry_run=not args.execute,
            )
            return True, r, None
        except Exception as e:
            return False, r, str(e)[:120]

    if not args.execute:
        for r in rows[:20]:
            print(f"  MOVE card {r['card_uuid'][:8]}…  {r['address'][:30]:30}  → {r['target_column_name']}")
        if len(rows) > 20:
            print(f"  …and {len(rows)-20} more")
        print(f"\nDRY RUN — {len(rows)} card moves planned.")
        return 0

    ok = 0
    fails = []
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        futures = [pool.submit(move_one, r) for r in rows]
        for fut in as_completed(futures):
            success, r, err = fut.result()
            if success:
                ok += 1
            else:
                fails.append((r, err))

    print(f"Moves OK: {ok}/{len(rows)}")
    if fails:
        print(f"Failures: {len(fails)}")
        for r, err in fails[:10]:
            print(f"  {r['address']} ({r['card_uuid'][:8]}): {err}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())
