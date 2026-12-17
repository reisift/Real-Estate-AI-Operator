#!/usr/bin/env python3
"""
find_missing_leads.py — find LM board records that are NOT in the Leads Summary
Google Sheet and extract their canonical lead data for backfill.

Resumable: writes per-record extraction to /tmp/missing_leads_progress.json.

Output: /tmp/missing_leads_to_insert.json — list of records ready for sheet
insertion, sorted by Date New Lead descending (matches sheet convention).
"""
from __future__ import annotations
import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                # noqa: E402
from crm_filters import CRMFilters           # noqa: E402
from throttle import Throttle                # noqa: E402

import gspread                               # noqa: E402
from google.oauth2.service_account import Credentials  # noqa: E402

LM_BOARD = "70d71cb7-b2c0-412b-887c-9d172f32c35d"
SHEET_ID = "16NtvfYw_90MkarBcd2nnCHdVUxW72y1mRCq8S16tg2s"
SHEET_TAB = "Leads Summary"
SERVICE_ACCOUNT = FCRE_ROOT / "Administrative" / "KPIs" / "fcre-kpi-bot" / "service_account.json"
PROGRESS = Path("/tmp/missing_leads_progress.json")
OUT_JSON = Path("/tmp/missing_leads_to_insert.json")

TEMPERATURES = {"cold lead": "COLD", "warm lead": "WARM", "hot lead": "HOT"}

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf = CRMFilters()


# ── Address normalization ─────────────────────────────────────────────────────

DIRECTIONALS = {
    "e": "e", "w": "w", "n": "n", "s": "s",
    "ne": "ne", "nw": "nw", "se": "se", "sw": "sw",
    "east": "e", "west": "w", "north": "n", "south": "s",
}
STREET_SUFFIXES = {
    "st", "street", "rd", "road", "ave", "avenue", "blvd", "boulevard",
    "ln", "lane", "dr", "drive", "ct", "court", "cir", "circle",
    "pl", "place", "pkwy", "parkway", "way", "ter", "terrace",
    "trl", "trail", "hwy", "highway",
}


def normalize_address(addr: str) -> str:
    """Lowercase, strip punctuation, drop suffix words and directionals.
    Result is suitable for fuzzy matching: '1464 Jasmine St' → '1464 jasmine'."""
    if not addr: return ""
    a = addr.lower()
    # Strip commas + everything after first comma (drop city/state/zip if present)
    if "," in a:
        a = a.split(",")[0]
    # Replace non-alphanumeric with space
    a = re.sub(r"[^a-z0-9]+", " ", a).strip()
    parts = a.split()
    # Drop directionals and suffixes
    cleaned = []
    for p in parts:
        if p in DIRECTIONALS: continue
        if p in STREET_SUFFIXES: continue
        cleaned.append(p)
    return " ".join(cleaned)


# ── Sheet & board reads ───────────────────────────────────────────────────────

def read_sheet_addresses() -> set[str]:
    creds = Credentials.from_service_account_file(
        str(SERVICE_ACCOUNT),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly"],
    )
    gc = gspread.authorize(creds)
    ws = gc.open_by_key(SHEET_ID).worksheet(SHEET_TAB)
    rows = ws.get_all_values()
    addrs = set()
    for row in rows[1:]:
        if len(row) > 2 and row[2].strip():
            addrs.add(normalize_address(row[2]))
    # Also include any corrected addresses we know from R248
    return addrs


def pull_lm_board_records() -> list[dict]:
    out = []
    offset = 0
    while True:
        r = cf.apply_filter({"any_boards": [LM_BOARD]}, limit=200, offset=offset)
        rows = r.get("results") or []
        out.extend(rows)
        total = r.get("count") or len(rows)
        if len(out) >= total or not rows: break
        offset += 200
    return out


# ── Extraction ────────────────────────────────────────────────────────────────

def parse_ts(ts: str) -> str | None:
    return ts.split(" ")[0] if ts else None


def extract_canonical(uuid: str) -> dict:
    out = {
        "uuid": uuid,
        "current_status": None,
        "date_added_sift": None,
        "date_new_lead": None,
        "date_qualified": None,
        "first_qualified_temp": None,
        "date_not_interested": None,
        "date_dead_lead": None,
        "date_ghosting_lead": None,
        "date_lost_deal": None,
    }
    full = crm.get_record(uuid)
    out["current_status"] = full.get("status")
    addr = full.get("address") or {}
    out["address"] = addr.get("street")
    out["city"] = addr.get("city")
    out["state"] = addr.get("state")
    out["zip"] = (addr.get("postal_code", "") or "").split("-")[0]
    out["county"] = addr.get("county")
    out["lists"] = full.get("lists", [])
    out["dataflik_id"] = full.get("dataflik_id")

    events = crm.get_activity_log(uuid, limit=200, max_pages=3)
    if events:
        out["date_added_sift"] = parse_ts(sorted(events, key=lambda e: e.get("timestamp", ""))[0].get("timestamp", ""))

    se = sorted([e for e in events if e.get("event_type") == "property.status.updated"],
                key=lambda e: e.get("timestamp", ""))
    for e in se:
        s = e.get("payload", {}).get("property", {}).get("status", [])
        if len(s) != 2: continue
        to = (s[1] or "").lower().strip()
        ts = parse_ts(e.get("timestamp", ""))
        if to == "new_lead": out["date_new_lead"] = ts  # latest
        if to in TEMPERATURES and out["date_qualified"] is None:
            out["date_qualified"] = ts
            out["first_qualified_temp"] = TEMPERATURES[to]
        if to == "not_interested" and out["date_not_interested"] is None: out["date_not_interested"] = ts
        elif to == "dead lead" and out["date_dead_lead"] is None: out["date_dead_lead"] = ts
        elif to == "ghosting lead" and out["date_ghosting_lead"] is None: out["date_ghosting_lead"] = ts
        elif to == "lost_deal" and out["date_lost_deal"] is None: out["date_lost_deal"] = ts
    return out


# ── Main ──────────────────────────────────────────────────────────────────────

def load_progress() -> dict:
    if PROGRESS.exists():
        return json.loads(PROGRESS.read_text())
    return {}


def save_progress(d: dict) -> None:
    PROGRESS.write_text(json.dumps(d))


def main():
    print("Reading Leads Summary addresses…")
    sheet_addrs = read_sheet_addresses()
    print(f"  {len(sheet_addrs)} normalized sheet addresses")

    print("Pulling LM board records…")
    lm_records = pull_lm_board_records()
    print(f"  {len(lm_records)} LM board records")

    # Find missing
    missing = []
    for rec in lm_records:
        addr = (rec.get("address") or {}).get("street") or ""
        norm = normalize_address(addr)
        if norm and norm not in sheet_addrs:
            missing.append(rec)
    print(f"  → {len(missing)} on LM board but NOT in Leads Summary")

    # Resume cache
    progress = load_progress()
    todo = [r for r in missing if r["uuid"] not in progress]
    print(f"  Already enriched: {len(progress)}.  TODO: {len(todo)}")

    if todo:
        done = 0
        with ThreadPoolExecutor(max_workers=8) as pool:
            futures = {pool.submit(extract_canonical, r["uuid"]): r for r in todo}
            for fut in as_completed(futures):
                rec = futures[fut]
                try:
                    result = fut.result()
                except Exception as e:
                    result = {"uuid": rec["uuid"], "_error": str(e)[:120]}
                progress[result["uuid"]] = result
                done += 1
                if done % 25 == 0:
                    save_progress(progress)
                    print(f"    …{done}/{len(todo)}", flush=True)
        save_progress(progress)

    # Sort by Date New Lead desc (newest first, matching sheet convention)
    sortable = [r for r in progress.values() if not r.get("_error")]
    sortable.sort(key=lambda r: r.get("date_new_lead") or "0000-00-00", reverse=True)
    OUT_JSON.write_text(json.dumps(sortable, indent=2))

    # Stats
    print(f"\nMissing records summary:")
    print(f"  Total missing:                    {len(missing)}")
    print(f"  Successfully extracted:           {len(sortable)}")
    print(f"  With Date New Lead:               {sum(1 for r in sortable if r.get('date_new_lead'))}")
    print(f"  Qualified (have first temp):      {sum(1 for r in sortable if r.get('first_qualified_temp'))}")
    print(f"\nOutput: {OUT_JSON}")

    # Quick status mix
    from collections import Counter
    statuses = Counter(r.get("current_status") for r in sortable)
    print(f"\nCurrent status mix of missing leads:")
    for s, n in statuses.most_common():
        print(f"  {n:4}  {s}")


if __name__ == "__main__":
    main()
