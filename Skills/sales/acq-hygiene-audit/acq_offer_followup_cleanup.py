#!/usr/bin/env python3
"""
acq_offer_followup_cleanup.py — clean the 59 records in Acq Offer Follow-Up.

Tyler-approved rules (April 28, 2026):

  Records on OF column for >30 days:
    → Move them off Acq into LM at the right temperature (per AI rule).
    → Process: delete old tasks → update status to target temp →
       delete Acq card → create LM card in target column →
       sequence on LM should add the matching Follow-Up task assigned to Jay;
       if not, create via preset.

  Records on OF column for ≤30 days:
    → Keep on Acq.  If status is legacy MAKE OFFER, set to Cold/Warm/Hot per AI.
    → Ensure exactly one "Offer Follow-Up" task assigned to Tim.

  Records with unknown age (no card.moved-into-OF event, no parseable created date):
    → Reset to fresh: status Cold Lead, delete tasks, move card from OF to
      Appointment / Make Offer (sequence adds Make Offer task assigned to Tim).
      Stays on Acq board.

Reads /tmp/acq_of_full_plan.json (built by the planner script).
Default DRY RUN. Pass --execute.
"""
from __future__ import annotations
import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                     # noqa: E402
from throttle import Throttle                     # noqa: E402

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))

# ── UUIDs ────────────────────────────────────────────────────────────────────
ACQ_OF_COL = "a8ba31c1-6578-4c85-8970-6b8a05499be2"
ACQ_MO_COL = "23bac5cf-aa96-4c86-bf1e-8907c5cc4ec0"

LM_COLS = {
    "Cold": "00e807ec-348b-410c-923d-d1244a5c9cc2",
    "Warm": "8f3374d8-93c5-487d-8dfa-8acea7fb43c7",
    "Hot":  "1a7d1fda-0fda-4fa0-aa4e-ecb17d1ba915",
}
LM_PRESETS = {
    "Cold": "ca4b3e92-0277-4324-bd87-1a62bd466939",  # COLD Follow-Up (auto-assigns Jay)
    "Warm": "1624c35e-d2ed-43f3-a2ee-8eec8621eecf",  # WARM Follow-Up
    "Hot":  "c3473bb2-d6fc-4b89-99d4-758f2a4243e2",  # HOT  Follow-Up
}
LM_TASK_KW = {"Cold": "cold", "Warm": "warm", "Hot": "hot"}

OF_PRESET = "2b12bc3e-1a88-4948-851d-b93e8fff4029"   # Offer Follow-Up (auto-assigns Tim)
MAKE_OFFER_PRESET = "630ee06d-4584-4dc7-bcb5-944e715dd0e8"
TIM_UUID = "2c080eaa-e6d0-47f9-bef7-68c6d9fb4c33"


def move_to_lm(rec: dict) -> dict:
    target = rec["target_temp"]
    target_status = f"{target} Lead"
    out = {"address": rec["address"], "target": target, "errors": []}
    uuid = rec["uuid"]
    # 1. Delete all existing tasks
    for t in rec["tasks"]:
        try: crm.delete_task(t["uuid"], dry_run=False)
        except Exception as e: out["errors"].append(f"del_task: {e}")
    # 2. Update status
    try: crm.update_status(uuid, target_status, dry_run=False)
    except Exception as e: out["errors"].append(f"status: {e}")
    # 3. Delete Acq card
    try: crm.delete_card(rec["card_uuid"], from_column_uuid=ACQ_OF_COL, dry_run=False)
    except Exception as e: out["errors"].append(f"del_card: {e}")
    # 4. Create LM card
    try: crm.create_card(uuid, column_uuid=LM_COLS[target], dry_run=False)
    except Exception as e: out["errors"].append(f"create_card: {e}")
    # 5. Verify task; create if missing
    try:
        tasks = crm.get_tasks(uuid, completed=False)
        kw = LM_TASK_KW[target]
        if not any(kw in (t.get("title") or "").lower() for t in tasks):
            crm.create_task_by_preset(uuid, preset_uuid=LM_PRESETS[target], dry_run=False)
    except Exception as e:
        out["errors"].append(f"task_check: {e}")
    return out


def keep_on_acq(rec: dict) -> dict:
    out = {"address": rec["address"], "target": rec.get("target_temp_keep") or "Cold", "errors": []}
    uuid = rec["uuid"]
    # If legacy status, update to target
    if rec["status"] in ("MAKE OFFER", "underwrite"):
        try: crm.update_status(uuid, f"{out['target']} Lead", dry_run=False)
        except Exception as e: out["errors"].append(f"status: {e}")
    # Delete tasks NOT (Offer Follow-Up by Tim)
    for t in rec["tasks"]:
        is_correct = (t.get("title") == "Offer Follow-Up" and t.get("assigned_to_uuid") == TIM_UUID)
        if not is_correct:
            try: crm.delete_task(t["uuid"], dry_run=False)
            except Exception as e: out["errors"].append(f"del_task: {e}")
    # Verify; create if no correct one
    try:
        tasks = crm.get_tasks(uuid, completed=False)
        if not any(t.get("title") == "Offer Follow-Up"
                   and (t.get("assigned_to_user") or {}).get("uuid") == TIM_UUID
                   for t in tasks):
            crm.create_task_by_preset(uuid, preset_uuid=OF_PRESET, dry_run=False)
    except Exception as e:
        out["errors"].append(f"task_check: {e}")
    return out


def reset_unknown(rec: dict) -> dict:
    """Move from OF column to Appointment / Make Offer; status → Cold Lead."""
    out = {"address": rec["address"], "target": "Cold (reset to MO column)", "errors": []}
    uuid = rec["uuid"]
    # Delete all open tasks
    for t in rec["tasks"]:
        try: crm.delete_task(t["uuid"], dry_run=False)
        except Exception as e: out["errors"].append(f"del_task: {e}")
    # Status → Cold Lead
    try: crm.update_status(uuid, "Cold Lead", dry_run=False)
    except Exception as e: out["errors"].append(f"status: {e}")
    # Move card OF → Make Offer
    try:
        crm.move_card(rec["card_uuid"],
                      from_column_uuid=ACQ_OF_COL,
                      to_column_uuid=ACQ_MO_COL, dry_run=False)
    except Exception as e:
        out["errors"].append(f"move_card: {e}")
    # Verify task; sequence should add Make Offer
    try:
        tasks = crm.get_tasks(uuid, completed=False)
        if not any(t.get("title") == "Make Offer" for t in tasks):
            crm.create_task_by_preset(uuid, preset_uuid=MAKE_OFFER_PRESET, dry_run=False)
        # Clean any duplicates (sequence + manual create can both fire)
        tasks = crm.get_tasks(uuid, completed=False)
        seen_mo = False
        for t in tasks:
            if t.get("title") == "Make Offer" and not seen_mo:
                seen_mo = True
            else:
                crm.delete_task(t["uuid"], dry_run=False)
    except Exception as e:
        out["errors"].append(f"task_check: {e}")
    return out


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--execute", action="store_true")
    args = p.parse_args()

    plan = json.load(open("/tmp/acq_of_full_plan.json"))

    move = [r for r in plan if r.get("days_on_of") is not None and r["days_on_of"] > 30]
    keep = [r for r in plan if r.get("days_on_of") is not None and r["days_on_of"] <= 30]
    unk  = [r for r in plan if r.get("days_on_of") is None]

    # Apply temp_for to keep records (just for status update target)
    REAL_DISTRESSORS = {
        "probate properties","pre probate","lpendens","vacant property",
        "recent deliquent","other lien","bad credit","divorce property",
        "court order","final judgment",
    }
    def temp_for(prior, ai, eq, dlist):
        real_d = any(d in REAL_DISTRESSORS for d in (dlist or []))
        any_d = bool(dlist)
        if ai is not None and ai >= 90 and real_d and eq is not None and eq >= 50:
            return "Hot"
        pt = (prior or "").lower()
        if pt == "hot lead" and (ai is None or ai >= 40): return "Warm"
        if pt == "warm lead" and (ai is None or ai >= 40): return "Warm"
        if ai is None: return "Cold"
        if ai >= 80: return "Warm"
        if ai >= 60 and any_d: return "Warm"
        return "Cold"

    for r in keep:
        ai = r.get("investor_score"); eq = r.get("equity_percent")
        r["target_temp_keep"] = temp_for(r.get("prior_temp"), ai, eq, r.get("distressors"))

    print(f"=== {'EXECUTE' if args.execute else 'DRY RUN'} ===")
    print(f"Move to LM:   {len(move)}")
    print(f"Keep on Acq:  {len(keep)}")
    print(f"Unknown age:  {len(unk)}")
    print()

    if not args.execute:
        for r in move:
            print(f"  MOVE→LM   {r['address'][:35]:35}  → {r['target_temp']}")
        for r in keep[:5]:
            print(f"  KEEP-OF   {r['address'][:35]:35}  status_target={r['target_temp_keep']}")
        if len(keep) > 5: print(f"     …and {len(keep)-5} more keep-on-acq")
        for r in unk:
            print(f"  RESET-MO  {r['address'][:35]:35}  status→Cold Lead, move OF→MO column")
        return 0

    # Execute
    print("Running…\n")
    results = {"move": [], "keep": [], "unk": []}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs_move = [pool.submit(move_to_lm, r) for r in move]
        futs_keep = [pool.submit(keep_on_acq, r) for r in keep]
        futs_unk  = [pool.submit(reset_unknown, r) for r in unk]
        for fut in as_completed(futs_move): results["move"].append(fut.result())
        for fut in as_completed(futs_keep): results["keep"].append(fut.result())
        for fut in as_completed(futs_unk):  results["unk"].append(fut.result())

    for kind, items in results.items():
        ok = sum(1 for it in items if not it["errors"])
        print(f"  {kind}: {ok}/{len(items)} clean")
        for it in items:
            if it["errors"]:
                print(f"    ! {it['address']}: {it['errors']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
