#!/usr/bin/env python3
"""
lookup_prev_status.py — for MAKE OFFER records in Needs Review, walk the
activity log to find the most recent prior status (typically Cold/Warm/Hot
Lead) so we can route them back to the right active phase.

Resumable: writes results to a JSON map after each record. Re-running skips
already-processed records.

Output: /tmp/make_offer_prev.json  (uuid → prior status string or null)
"""
from __future__ import annotations
import csv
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

OUT = Path("/tmp/make_offer_prev.json")
crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))

# Statuses we consider real lead temperatures (the routing target).
# Match on lowercased substrings since activity log lowercases values.
TEMPERATURE_STATUSES = {
    "cold lead":              "cold",
    "warm lead":              "warm",
    "hot lead":               "hot",
    "no contact new lead":    "no contact new lead",
    "new_lead":               "new lead",
    "ghosting lead":          "ghosting",
    "dead lead":              "dead",
    "not_interested":         "not interested",
    "lost_deal":              "lost deal",
}


def prev_temperature(rec_uuid: str) -> str | None:
    """Walk activity log newest-first; return the most recent status TRANSITION
    where the TO value was a real lead temperature. That tells us what
    temperature this record was at before it got pushed to underwriting/offer.
    Pulls more pages because some records have long histories (sequence noise)."""
    events = crm.get_activity_log(rec_uuid, limit=100, max_pages=3)
    status_events = [e for e in events if e.get("event_type") == "property.status.updated"]
    status_events.sort(key=lambda e: e.get("timestamp", ""), reverse=True)
    for e in status_events:
        s = e.get("payload", {}).get("property", {}).get("status", [])
        if len(s) == 2:
            to = (s[1] or "").lower()
            if to in TEMPERATURE_STATUSES:
                return to
    return None


def load_progress() -> dict[str, str | None]:
    if OUT.exists():
        return json.loads(OUT.read_text())
    return {}


def save_progress(d: dict) -> None:
    OUT.write_text(json.dumps(d))


def main() -> int:
    csv_path = FCRE_ROOT / "Administrative/QA/Resources/audits/lm-hygiene-2026-04-28-needs-review.csv"
    with open(csv_path) as f:
        rows = [r for r in csv.DictReader(f) if r["current_status"] == "MAKE OFFER"]

    progress = load_progress()
    todo = [r for r in rows if r["record_uuid"] not in progress]
    print(f"Total MAKE OFFER: {len(rows)}.  Already done: {len(progress)}.  TODO: {len(todo)}")

    if not todo:
        print("\nAll done. Distribution:")
        from collections import Counter
        c = Counter((v or "NONE").lower() for v in progress.values())
        for k, n in c.most_common():
            print(f"  {n:4}  {k!r}")
        return 0

    # Process in parallel, save after each completion
    done_count = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(prev_temperature, r["record_uuid"]): r for r in todo}
        for fut in as_completed(futures):
            r = futures[fut]
            try:
                prev = fut.result()
            except Exception as e:
                prev = f"ERROR: {e}"
            progress[r["record_uuid"]] = prev
            done_count += 1
            if done_count % 10 == 0:
                save_progress(progress)
                print(f"  …{done_count}/{len(todo)} done", flush=True)

    save_progress(progress)
    print(f"\nDone — processed {done_count} records this run.")
    from collections import Counter
    c = Counter((v or "NONE").lower() for v in progress.values())
    print("\nDistribution across all MAKE OFFER records:")
    for k, n in c.most_common():
        print(f"  {n:4}  {k!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
