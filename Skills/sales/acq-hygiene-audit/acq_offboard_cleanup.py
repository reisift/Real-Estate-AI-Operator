#!/usr/bin/env python3
"""
acq_offboard_cleanup.py — sweep off-board statuses off the Acquisitions board.

Per the operator's approval (April 28, 2026):
  Records with terminal statuses sitting on Acq columns shouldn't be there.
  - For status = under_contract  → move card to "Under Contract" column
    (the operator's sequence then moves the card to the Transactions board)
  - For all other off-board statuses (listed, sold, lost_deal, Dead Lead,
    Ghosting Lead, closed, not_interested, close_out, follow_up):
      → delete all open tasks
      → DELETE the card from its current Acq column (no send-back-to-LM)

Status itself is NOT changed — terminal statuses stay as-is so we preserve
the reason the deal was lost.

Default: DRY RUN. Pass --execute to hit the API.
"""
from __future__ import annotations
import argparse
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                     # noqa: E402
from crm_filters import CRMFilters                # noqa: E402
from throttle import Throttle                     # noqa: E402

ACQ_BOARD = "673ad17b-5e83-437a-98b5-60f06b0acaac"
UNDER_CONTRACT_COL = "cee50edf-c4b3-43f7-ab7f-af3c284ce833"

# Statuses that mean: this record shouldn't be on the Acq board.
# under_contract is handled separately (moved to UC column, not deleted).
OFF_BOARD_STATUSES = {
    "listed", "sold", "lost_deal", "closed",
    "Dead Lead", "Ghosting Lead", "not_interested",
    "close_out", "follow_up",
}

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf  = CRMFilters()


def list_acq_records() -> list[dict]:
    out = []
    offset = 0
    while True:
        r = cf.apply_filter({"any_boards":[ACQ_BOARD]}, limit=200, offset=offset)
        rows = r.get("results") or []
        out.extend(rows)
        total = r.get("count") or len(out)
        if len(out) >= total or not rows: break
        offset += 200
    return out


def process_one(rec: dict, execute: bool) -> dict:
    uuid = rec["uuid"]
    status = rec.get("status")
    addr = (rec.get("address") or {}).get("street", "?")
    out = {"uuid": uuid, "address": addr, "status": status, "action": None,
           "tasks_deleted": 0, "card_action": None, "error": None}

    if not status:
        out["action"] = "skip — no status"
        return out

    # Find the Acq card (need its column to delete)
    cards = crm.get_cards(uuid)
    acq_card = next((c for c in cards if (c.get("board") or {}).get("uuid") == ACQ_BOARD), None)
    if not acq_card:
        out["action"] = "skip — no Acq card"
        return out
    card_uuid = acq_card["uuid"]
    src_col = (acq_card.get("column") or {}).get("uuid")
    src_col_title = (acq_card.get("column") or {}).get("title", "?")

    if status == "under_contract":
        # Already on UC? skip
        if src_col == UNDER_CONTRACT_COL:
            out["action"] = "skip — already in Under Contract column"
            return out
        # Move to Under Contract column (sequence will move to Transactions)
        out["action"] = f"MOVE card to Under Contract  (was in {src_col_title})"
        if execute:
            try:
                crm.move_card(card_uuid, from_column_uuid=src_col,
                              to_column_uuid=UNDER_CONTRACT_COL, dry_run=False)
                out["card_action"] = "moved"
            except Exception as e:
                out["error"] = f"move_card: {type(e).__name__}: {str(e)[:100]}"
        return out

    if status not in OFF_BOARD_STATUSES:
        out["action"] = "skip — status is on-board"
        return out

    # Off-board cleanup: delete all open tasks, then delete card
    out["action"] = f"DELETE tasks + DELETE card  (status={status!r}, was in {src_col_title})"
    if execute:
        tasks = crm.get_tasks(uuid, completed=False)
        for t in tasks:
            try:
                crm.delete_task(t["uuid"], dry_run=False)
                out["tasks_deleted"] += 1
            except Exception as e:
                out["error"] = (out["error"] or "") + f"delete_task: {e}; "
        try:
            crm.delete_card(card_uuid, from_column_uuid=src_col, dry_run=False)
            out["card_action"] = "deleted"
        except Exception as e:
            out["error"] = (out["error"] or "") + f"delete_card: {e}"
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--execute", action="store_true")
    args = p.parse_args()

    print(f"Mode: {'EXECUTE' if args.execute else 'DRY RUN'}\n")
    print("Pulling Acq board records…")
    records = list_acq_records()
    print(f"  Got {len(records)} records.\n")

    # Filter to candidates
    candidates = [r for r in records
                  if r.get("status") in OFF_BOARD_STATUSES or r.get("status") == "under_contract"]
    print(f"Candidates for cleanup: {len(candidates)}\n")

    move_count = delete_count = skip_count = err_count = 0
    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(process_one, r, args.execute) for r in candidates]
        for fut in as_completed(futures):
            res = fut.result()
            action = res.get("action") or ""
            if "MOVE" in action: move_count += 1
            elif "DELETE" in action: delete_count += 1
            else: skip_count += 1
            if res.get("error"): err_count += 1
            mark = "→" if not res.get("error") else "!"
            print(f"  {mark} {res['address'][:35]:35}  status={res['status']!r:18}  {action}")
            if res.get("error"):
                print(f"      ERROR: {res['error']}")

    print("\nSummary:")
    print(f"  MOVE to Under Contract:  {move_count}")
    print(f"  DELETE off Acq board:    {delete_count}")
    print(f"  Skipped:                 {skip_count}")
    print(f"  Errors:                  {err_count}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
