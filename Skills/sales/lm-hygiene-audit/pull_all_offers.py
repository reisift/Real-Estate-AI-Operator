#!/usr/bin/env python3
"""
pull_all_offers.py — fetch all records with offers and their offer event timeline.
Resumable via /tmp/all_offers_progress.json.
"""
from __future__ import annotations
import json
import sys
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
CLIENTS = HERE.parents[4] / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                # noqa: E402
from crm_filters import CRMFilters           # noqa: E402
from throttle import Throttle                # noqa: E402

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf = CRMFilters()

PROGRESS = Path("/tmp/all_offers_progress.json")
OUT = Path("/tmp/all_offers_summary.json")
EVENT_TYPES = ["property.offer.added", "property.offer.updated",
               "deal.created", "deal.updated", "deal.deleted"]


def load_progress() -> dict:
    if PROGRESS.exists(): return json.loads(PROGRESS.read_text())
    return {}


def save_progress(d: dict) -> None:
    PROGRESS.write_text(json.dumps(d))


def fetch_offer_events(uuid: str) -> dict:
    events = crm.get_activity_log(uuid, event_types=EVENT_TYPES, limit=100, max_pages=2)
    return {"events": events}


def main():
    print("Pulling records with offer_count >= 1…")
    records = []
    offset = 0
    while True:
        r = cf.apply_filter({"offer_count":[1,None]}, limit=200, offset=offset)
        rows = r.get("results") or []
        records.extend(rows)
        total = r.get("count") or 0
        if len(records) >= total or not rows: break
        offset += 200
    print(f"  {len(records)} records with offers")

    progress = load_progress()
    todo = [r for r in records if r["uuid"] not in progress]
    print(f"  Already enriched: {len(progress)}. TODO: {len(todo)}")

    if todo:
        done = 0
        with ThreadPoolExecutor(max_workers=16) as pool:
            futures = {pool.submit(fetch_offer_events, r["uuid"]): r for r in todo}
            for fut in as_completed(futures):
                rec = futures[fut]
                try:
                    progress[rec["uuid"]] = fut.result()
                except Exception as e:
                    progress[rec["uuid"]] = {"_error": str(e)[:120]}
                done += 1
                if done % 50 == 0:
                    save_progress(progress)
                    print(f"    …{done}/{len(todo)}", flush=True)
        save_progress(progress)

    # Build summary
    summary = []
    for rec in records:
        uuid = rec["uuid"]
        data = progress.get(uuid, {})
        events = data.get("events") or []
        added = sorted([e for e in events if e.get("event_type") == "property.offer.added"],
                       key=lambda e: e.get("timestamp",""))
        all_events = sorted([e for e in events if e.get("event_type") in ("property.offer.added","property.offer.updated")],
                            key=lambda e: e.get("timestamp",""))
        if not added:
            continue
        first = added[0]
        first_status = first.get("payload",{}).get("property",{}).get("status")
        if isinstance(first_status, list): first_status = first_status[-1]
        current_status = first_status
        if all_events:
            last_s = all_events[-1].get("payload",{}).get("property",{}).get("status")
            if isinstance(last_s, list): current_status = last_s[-1]
            elif last_s: current_status = last_s
        summary.append({
            "uuid": uuid,
            "address": (rec.get("address") or {}).get("street","?"),
            "city": (rec.get("address") or {}).get("city",""),
            "zip": (rec.get("address") or {}).get("postal_code","").split("-")[0],
            "property_status": rec.get("status"),
            "initial_offer_date": first.get("timestamp",""),
            "initial_offer_status": first_status,
            "current_offer_status": current_status,
        })

    OUT.write_text(json.dumps(summary, indent=2, default=str))
    print(f"\nSummary records: {len(summary)}")

    # By month + initial status
    by_month = defaultdict(lambda: Counter())
    for o in summary:
        m = (o.get("initial_offer_date") or "")[:7]
        s = (o.get("initial_offer_status") or "unknown").lower()
        if m: by_month[m][s] += 1

    print(f"\n{'Month':10}  {'Total':>5}  Initial Offer Status Breakdown")
    print("-"*80)
    grand = 0
    status_totals = Counter()
    for m in sorted(by_month):
        st = by_month[m]
        total = sum(st.values())
        grand += total
        for s,n in st.items(): status_totals[s] += n
        breakdown = ", ".join(f"{s}: {n}" for s,n in sorted(st.items(), key=lambda kv:-kv[1]))
        print(f"  {m}      {total:>5}    {breakdown}")
    print("-"*80)
    print(f"  TOTAL          {grand}")

    print(f"\nInitial offer status totals across all months:")
    for s,n in status_totals.most_common():
        print(f"  {n:5}  {s}")

    print(f"\nCurrent offer status distribution (most recent):")
    cur = Counter((o.get("current_offer_status") or "unknown").lower() for o in summary)
    for s,n in cur.most_common():
        print(f"  {n:5}  {s}")


if __name__ == "__main__":
    main()
