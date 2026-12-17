#!/usr/bin/env python3
"""
qc_leads_summary.py — QC the FCRE KPIs "Leads Summary" tab against DataSift.

For each row: fuzzy-search address → pull activity log → extract canonical
dates and current status → compare with what's in the sheet → emit a row in
the discrepancy CSV showing every column that needs an update.

Resumable: writes per-row results to /tmp/leads_summary_qc.json as it goes.
Re-running picks up from where it left off.

Outputs:
  /tmp/leads_summary_qc.json                  resumable cache (per-row)
  Resources/audits/leads-summary-qc-<date>.csv  discrepancy report
"""
from __future__ import annotations
import csv
import json
import sys
import os
from datetime import datetime, date
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                # noqa: E402
from throttle import Throttle                # noqa: E402

import gspread                               # noqa: E402
from google.oauth2.service_account import Credentials  # noqa: E402

# ── Config ───────────────────────────────────────────────────────────────────
SHEET_ID = "16NtvfYw_90MkarBcd2nnCHdVUxW72y1mRCq8S16tg2s"
SHEET_TAB = "Leads Summary"
SERVICE_ACCOUNT = FCRE_ROOT / "Administrative" / "KPIs" / "fcre-kpi-bot" / "service_account.json"
CACHE = Path("/tmp/leads_summary_qc.json")
CSV_OUT = FCRE_ROOT / "Administrative" / "QA" / "Resources" / "audits" / f"leads-summary-qc-{date.today().isoformat()}.csv"

# Status → temperature mapping for the "first qualified" detection
TEMPERATURES = {"cold lead": "COLD", "warm lead": "WARM", "hot lead": "HOT"}
TERMINAL_STATUSES = {
    "not_interested":   "Date Not Interested",
    "dead lead":        "Date Dead Lead",
    "ghosting lead":    "Date Ghosting Lead",
    "lost_deal":        "Date Lost Deal",
}

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))


# ── Helpers ──────────────────────────────────────────────────────────────────

def parse_sheet_date(s: str) -> str | None:
    """Sheet uses M/D/YYYY or MM/DD/YYYY. Return ISO YYYY-MM-DD or None."""
    if not s or not s.strip(): return None
    for fmt in ("%m/%d/%Y", "%m/%d/%y", "%-m/%-d/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(s.strip(), fmt).date().isoformat()
        except ValueError:
            continue
    # Manually parse if format is e.g. "3/30/2026"
    try:
        parts = s.strip().split("/")
        if len(parts) == 3:
            m, d, y = int(parts[0]), int(parts[1]), int(parts[2])
            if y < 100: y += 2000
            return date(y, m, d).isoformat()
    except Exception:
        pass
    return None


def parse_ts(ts: str) -> str | None:
    """Activity log timestamp '2026-03-30 15:03:44' → '2026-03-30'."""
    if not ts: return None
    try:
        return ts.split(" ")[0]
    except Exception:
        return None


def load_cache() -> dict:
    if CACHE.exists():
        return json.loads(CACHE.read_text())
    return {}


def save_cache(d: dict) -> None:
    CACHE.write_text(json.dumps(d))


# ── Sheet read ────────────────────────────────────────────────────────────────

def read_sheet() -> list[dict]:
    creds = Credentials.from_service_account_file(
        str(SERVICE_ACCOUNT),
        scopes=["https://www.googleapis.com/auth/spreadsheets.readonly",
                "https://www.googleapis.com/auth/drive.readonly"],
    )
    gc = gspread.authorize(creds)
    ws = gc.open_by_key(SHEET_ID).worksheet(SHEET_TAB)
    rows = ws.get_all_values()
    header = rows[0]
    out = []
    for idx, row in enumerate(rows[1:], start=2):  # row 2 onward in sheet
        d = {header[i]: (row[i] if i < len(row) else "") for i in range(len(header))}
        d["__row"] = idx
        out.append(d)
    return out


# ── Per-record DataSift lookup ───────────────────────────────────────────────

def search_all_property_types(address_prefix: str, limit: int = 10) -> list[dict]:
    """Search records page WITHOUT property_type filter — returns both clean AND incomplete records.
    Mirror of crm.search_by_address but with the property_type filter omitted."""
    body = {
        "limit": limit, "offset": 0, "ordering": "-list_count",
        "query": {"must": {"search": f"address_prefix:{address_prefix}"}},
    }
    resp = crm._request(
        "/api/internal/property/",
        method="POST", body=body, method_override="GET",
    )
    return resp.get("results") or resp.get("data") or []


def lookup_record(address: str) -> dict | None:
    if not address or not address.strip():
        return None
    addr = address.strip()
    try:
        # Search ALL property types (clean + incomplete)
        hits = search_all_property_types(addr, limit=10)
    except Exception:
        try:
            hits = crm.search_by_address(addr, limit=5)
        except Exception:
            return None
    if not hits:
        return None
    # Prefer record with non-null status (the actively managed one)
    chosen = next((h for h in hits if h.get("status")), hits[0])
    return chosen


def extract_canonical(uuid: str) -> dict:
    """Pull activity log and extract the canonical dates + current status."""
    out = {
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
    try:
        full = crm.get_record(uuid)
        out["current_status"] = full.get("status")
    except Exception:
        return out

    try:
        events = crm.get_activity_log(uuid, limit=200, max_pages=3)
    except Exception:
        return out

    # Earliest timestamp (Date Added Sift): use any property.created or oldest event
    if events:
        sorted_evts = sorted(events, key=lambda e: e.get("timestamp", ""))
        out["date_added_sift"] = parse_ts(sorted_evts[0].get("timestamp", ""))

    # Status events chronological
    status_evts = [e for e in events if e.get("event_type") == "property.status.updated"]
    status_evts.sort(key=lambda e: e.get("timestamp", ""))

    for e in status_evts:
        s = e.get("payload", {}).get("property", {}).get("status", [])
        if len(s) != 2: continue
        to = (s[1] or "").lower().strip()
        ts = parse_ts(e.get("timestamp", ""))
        # MOST RECENT "new_lead" — overwrite as we walk chronologically forward.
        # Tyler-approved rule: records get reset and re-entered as new leads;
        # the spreadsheet should reflect the latest entry, not the original.
        if to == "new_lead":
            out["date_new_lead"] = ts
        # FIRST qualification → Cold/Warm/Hot (preserved — first temp is what matters)
        if to in TEMPERATURES and out["date_qualified"] is None:
            out["date_qualified"] = ts
            out["first_qualified_temp"] = TEMPERATURES[to]
        # First terminal
        for term_status, _ in TERMINAL_STATUSES.items():
            if to == term_status:
                key = f"date_{term_status.replace(' ', '_')}"
                # Map: not_interested → date_not_interested
                if term_status == "not_interested" and out["date_not_interested"] is None:
                    out["date_not_interested"] = ts
                elif term_status == "dead lead" and out["date_dead_lead"] is None:
                    out["date_dead_lead"] = ts
                elif term_status == "ghosting lead" and out["date_ghosting_lead"] is None:
                    out["date_ghosting_lead"] = ts
                elif term_status == "lost_deal" and out["date_lost_deal"] is None:
                    out["date_lost_deal"] = ts
    return out


def temperature_from_status(s: str) -> str | None:
    if not s: return None
    sl = s.lower().strip()
    if sl == "cold lead": return "COLD"
    if sl == "warm lead": return "WARM"
    if sl == "hot lead":  return "HOT"
    return None


# ── Discrepancy logic ────────────────────────────────────────────────────────

def compare(sheet_row: dict, sift: dict) -> dict:
    """Return a discrepancy dict for the row."""
    out = {
        "row": sheet_row["__row"],
        "address": sheet_row.get("Address", ""),
        "zip": sheet_row.get("Zip Code", ""),
        "sift_uuid": sift.get("uuid", "") if isinstance(sift, dict) and "uuid" in sift else "",
        "current_sift_status": sift.get("current_status", "") if sift else "",
        "discrepancies": [],
    }

    if not sift:
        out["discrepancies"].append("NOT FOUND IN DATASIFT")
        return out

    # 1. Date Added Sift
    sheet_added = parse_sheet_date(sheet_row.get("Date Added Sift", ""))
    sift_added = sift.get("date_added_sift")
    if sheet_added != sift_added and sift_added:
        out["discrepancies"].append(
            f"Date Added Sift: sheet={sheet_added or '(blank)'} sift={sift_added}"
        )

    # 2. Date New Lead
    sheet_nl = parse_sheet_date(sheet_row.get("Date New Lead", ""))
    sift_nl = sift.get("date_new_lead")
    if sift_nl and sheet_nl != sift_nl:
        out["discrepancies"].append(
            f"Date New Lead: sheet={sheet_nl or '(blank)'} sift={sift_nl}"
        )

    # 3. Date Qualified + first temp
    sheet_q = parse_sheet_date(sheet_row.get("Date Qualified", ""))
    sift_q = sift.get("date_qualified")
    if sift_q and sheet_q != sift_q:
        out["discrepancies"].append(
            f"Date Qualified: sheet={sheet_q or '(blank)'} sift={sift_q}"
        )
    # If qualified, the temp at qualification:
    sheet_temp = (sheet_row.get("Lead Tempature", "") or "").upper().strip()
    sift_first_temp = sift.get("first_qualified_temp")
    # Tyler's rule: Lead Temperature column = first qualified temp
    if sift_first_temp and sheet_temp != sift_first_temp:
        out["discrepancies"].append(
            f"Lead Temperature (first qualified): sheet={sheet_temp or '(blank)'} sift={sift_first_temp}"
        )

    # 4. Terminal dates
    for sheet_col, sift_key in [
        ("Date Not Interested", "date_not_interested"),
        ("Date Dead Lead",      "date_dead_lead"),
        ("Date Ghosting Lead",  "date_ghosting_lead"),
        ("Date Lost Deal",      "date_lost_deal"),
    ]:
        sheet_val = parse_sheet_date(sheet_row.get(sheet_col, ""))
        sift_val = sift.get(sift_key)
        if sift_val and sheet_val != sift_val:
            out["discrepancies"].append(
                f"{sheet_col}: sheet={sheet_val or '(blank)'} sift={sift_val}"
            )

    return out


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("Reading sheet…")
    rows = read_sheet()
    print(f"Got {len(rows)} data rows")

    cache = load_cache()
    todo = [r for r in rows if r["__row"] not in {int(k) for k in cache}]
    print(f"Already cached: {len(cache)}.  TODO: {len(todo)}")

    def process(row):
        rec = lookup_record(row.get("Address", ""))
        if rec is None:
            return row["__row"], None, None
        uuid = rec.get("uuid")
        sift = extract_canonical(uuid) if uuid else None
        if sift:
            sift["uuid"] = uuid
        return row["__row"], sift, None

    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(process, r): r for r in todo}
        for fut in as_completed(futures):
            try:
                row_num, sift, err = fut.result()
                cache[str(row_num)] = sift if sift else {"_not_found": True}
            except Exception as e:
                row_num = futures[fut]["__row"]
                cache[str(row_num)] = {"_error": str(e)[:120]}
            done += 1
            if done % 25 == 0:
                save_cache(cache)
                print(f"  …{done}/{len(todo)}", flush=True)
    save_cache(cache)
    print(f"\nEnriched {len(todo)} rows this run.")

    # Build discrepancy CSV
    print("\nBuilding discrepancy CSV…")
    discrepancies = []
    not_found = 0
    clean = 0
    for row in rows:
        sift = cache.get(str(row["__row"]))
        if not sift or sift.get("_not_found"):
            discrepancies.append({
                "row": row["__row"],
                "address": row.get("Address",""),
                "zip": row.get("Zip Code",""),
                "sift_uuid": "",
                "current_sift_status": "",
                "discrepancies": ["NOT FOUND IN DATASIFT"],
            })
            not_found += 1
            continue
        if sift.get("_error"):
            discrepancies.append({
                "row": row["__row"],
                "address": row.get("Address",""),
                "zip": row.get("Zip Code",""),
                "sift_uuid": "",
                "current_sift_status": "",
                "discrepancies": [f"ERROR: {sift['_error']}"],
            })
            continue
        result = compare(row, sift)
        if result["discrepancies"]:
            discrepancies.append(result)
        else:
            clean += 1

    # Save CSV
    CSV_OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(CSV_OUT, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["row","address","zip","sift_uuid","current_sift_status","discrepancies"])
        w.writeheader()
        for d in discrepancies:
            d["discrepancies"] = " | ".join(d["discrepancies"])
            w.writerow(d)

    print(f"\nSummary:")
    print(f"  Total rows scanned:    {len(rows)}")
    print(f"  Clean (no diffs):      {clean}")
    print(f"  Rows with discrepancies: {len(discrepancies)}")
    print(f"  Not found in DataSift: {not_found}")
    print(f"\nCSV: {CSV_OUT}")


if __name__ == "__main__":
    main()
