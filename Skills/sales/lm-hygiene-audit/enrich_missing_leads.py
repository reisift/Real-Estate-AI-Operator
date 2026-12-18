#!/usr/bin/env python3
"""
enrich_missing_leads.py — second-pass enrichment of the missing-leads JSON.

Adds:
  - Source defaults to 'smrtPhone'
  - Campaign defaults to 'FTM'
  - Currently Listed defaults to blank
  - List/Problem: most recent `property.lists.added` event BEFORE the latest
    `new_lead` transition. Picks one list name from that event using a
    distressor-priority ladder.
  - Re-verifies LM board membership (the operator cleaned up 7 records since last scan)

Output: /tmp/missing_leads_to_insert_enriched.json
"""
from __future__ import annotations
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
CLIENTS = HERE.parents[4] / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                # noqa: E402
from crm_filters import CRMFilters           # noqa: E402
from throttle import Throttle                # noqa: E402

LM_BOARD = "70d71cb7-b2c0-412b-887c-9d172f32c35d"

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf = CRMFilters()

# Priority ladder for choosing one list out of multi-list events.
# Lower index = higher priority. Reflects distressor motivation strength.
LIST_PRIORITY = [
    "Pre Probate", "Probate",
    "Pre-Foreclosures - Lis Pendens",
    "Pre-Foreclosures - Notice of Default",
    "Pre-Foreclosures - Final Judgement",
    "Foreclosure", "Lis Pendens",
    "Tax Delinquent", "Tax Liens",
    "Code Violations",
    "Vacant",
    "Divorce",
    "Bankruptcy", "Inheritance",
    "High Equity", "Absentee Owners",
    "Senior",
    "Low Credit Score", "Bad Credit", "Low Income",
    "Judgements", "Judgement",
]


def pick_priority_list(names: list[str]) -> str:
    """Given a list of list-names from an event, pick the highest-priority one."""
    if not names: return ""
    # Try exact match against priority ladder first
    for priority_name in LIST_PRIORITY:
        for n in names:
            if n.lower() == priority_name.lower():
                return n
    # Try substring match
    for priority_name in LIST_PRIORITY:
        for n in names:
            if priority_name.lower() in n.lower():
                return n
    # Fallback: first list name
    return names[0]


def most_recent_list_before_new_lead(events: list[dict]) -> str:
    """Find the most recent `property.lists.added` event whose timestamp is
    before the latest `new_lead` status transition. Return a list name."""
    # Find latest new_lead transition timestamp
    new_lead_ts = None
    for e in events:
        if e.get("event_type") != "property.status.updated": continue
        s = e.get("payload", {}).get("property", {}).get("status", [])
        if len(s) == 2 and (s[1] or "").lower().strip() == "new_lead":
            ts = e.get("timestamp", "")
            if not new_lead_ts or ts > new_lead_ts:
                new_lead_ts = ts

    list_events = [e for e in events
                   if e.get("event_type") == "property.lists.added"
                   and e.get("payload", {}).get("lists")]
    list_events.sort(key=lambda e: e.get("timestamp", ""), reverse=True)

    # If we have a new_lead reference, find most recent list event before it
    if new_lead_ts:
        for e in list_events:
            if e.get("timestamp", "") <= new_lead_ts:
                return pick_priority_list(e["payload"]["lists"])

    # No new_lead reference OR no list event before it — use most recent overall
    if list_events:
        return pick_priority_list(list_events[0]["payload"]["lists"])
    return ""


def pull_lm_board_uuids() -> set[str]:
    """Re-fetch current LM board membership."""
    out = set()
    offset = 0
    while True:
        r = cf.apply_filter({"any_boards": [LM_BOARD]}, limit=200, offset=offset)
        rows = r.get("results") or []
        for rec in rows:
            out.add(rec["uuid"])
        total = r.get("count") or len(rows)
        if len(out) >= total or not rows: break
        offset += 200
    return out


def enrich_one(rec: dict) -> dict:
    uuid = rec["uuid"]
    out = dict(rec)
    try:
        events = crm.get_activity_log(uuid, limit=300, max_pages=4)
        out["list_problem"] = most_recent_list_before_new_lead(events)
    except Exception as e:
        out["list_problem"] = ""
        out["_list_error"] = str(e)[:120]
    out["source"] = "smrtPhone"
    out["campaign"] = "FTM"
    out["currently_listed"] = ""
    return out


def main():
    missing = json.loads(Path("/tmp/missing_leads_to_insert.json").read_text())
    print(f"Loaded {len(missing)} missing records from cache.")

    # Re-check LM board membership
    print("Re-checking current LM board membership…")
    current_lm = pull_lm_board_uuids()
    print(f"  Current LM board: {len(current_lm)} records")

    still_on_lm = [r for r in missing if r["uuid"] in current_lm]
    dropped = [r for r in missing if r["uuid"] not in current_lm]
    print(f"  Still on LM board: {len(still_on_lm)}")
    print(f"  Dropped (cleaned up or moved off by the operator): {len(dropped)}")

    # Enrich
    enriched_cache = Path("/tmp/missing_leads_enrich_progress.json")
    progress = json.loads(enriched_cache.read_text()) if enriched_cache.exists() else {}
    todo = [r for r in still_on_lm if r["uuid"] not in progress]
    print(f"  Already enriched: {len(progress)}.  TODO: {len(todo)}")

    if todo:
        done = 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = [pool.submit(enrich_one, r) for r in todo]
            for fut in as_completed(futures):
                try:
                    result = fut.result()
                    progress[result["uuid"]] = result
                except Exception as e:
                    print(f"  enrich error: {e}")
                done += 1
                if done % 50 == 0:
                    enriched_cache.write_text(json.dumps(progress))
                    print(f"    …{done}/{len(todo)}", flush=True)
        enriched_cache.write_text(json.dumps(progress))

    # Combine and sort by Date New Lead desc (newest first)
    final = [progress[uuid] for uuid in [r["uuid"] for r in still_on_lm] if uuid in progress]
    final.sort(key=lambda r: r.get("date_new_lead") or "0000-00-00", reverse=True)
    out_path = Path("/tmp/missing_leads_to_insert_enriched.json")
    out_path.write_text(json.dumps(final, indent=2))

    # Stats
    from collections import Counter
    list_count = Counter(r.get("list_problem") or "(blank)" for r in final)
    print(f"\nEnriched {len(final)} records.")
    print("\nTop List/Problem values picked:")
    for lst, n in list_count.most_common(15):
        print(f"  {n:4}  {lst}")
    print(f"\nOutput: {out_path}")


if __name__ == "__main__":
    main()
