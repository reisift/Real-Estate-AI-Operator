#!/usr/bin/env python3
"""
execute_leads_summary_update.py — apply the three-step update to the FCRE
KPIs Leads Summary tab:

  Step 1: 424 cell updates to existing 293 rows
  Step 2: Append 850 new rows (sorted by Date New Lead desc within the batch)
  Step 3: Sort the entire sheet by Date New Lead desc
"""
from __future__ import annotations
import json
import sys
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]
SA = FCRE_ROOT / "Administrative" / "KPIs" / "fcre-kpi-bot" / "service_account.json"

import gspread
from google.oauth2.service_account import Credentials

SHEET_ID = "16NtvfYw_90MkarBcd2nnCHdVUxW72y1mRCq8S16tg2s"
SHEET_TAB = "Leads Summary"

UPDATES_JSON = Path("/tmp/leads_summary_updates.json")
NEW_ROWS_JSON = Path("/tmp/missing_leads_to_insert_enriched.json")

# Column layout
COL_DATE_NEW_LEAD = 0
COL_SOURCE = 1
COL_ADDRESS = 2
COL_ZIP = 3
COL_LIST_PROBLEM = 4
COL_CAMPAIGN = 5
COL_CURRENTLY_LISTED = 6
COL_LEAD_TEMP = 7
COL_DATE_ADDED_SIFT = 8
COL_DATE_QUALIFIED = 9
COL_DATE_NOT_INTERESTED = 10
COL_DATE_DEAD_LEAD = 11
COL_DEAD_REASONING = 12
COL_DATE_GHOSTING = 13
COL_DATE_LOST_DEAL = 14
TOTAL_COLS = 23


def iso_to_sheet(iso: str | None) -> str:
    if not iso: return ""
    try:
        d = datetime.strptime(iso, "%Y-%m-%d")
        return f"{d.month}/{d.day}/{d.year}"
    except Exception:
        return ""


def col_letter(idx0: int) -> str:
    """0-indexed column → A1 letter."""
    letters = ""
    n = idx0
    while True:
        letters = chr(ord("A") + (n % 26)) + letters
        n = n // 26 - 1
        if n < 0: break
    return letters


def main():
    creds = Credentials.from_service_account_file(
        str(SA),
        scopes=["https://www.googleapis.com/auth/spreadsheets",
                "https://www.googleapis.com/auth/drive"],
    )
    gc = gspread.authorize(creds)
    sh = gc.open_by_key(SHEET_ID)
    ws = sh.worksheet(SHEET_TAB)
    print(f"Connected to sheet: {ws.title}  rows={ws.row_count}")

    # ─── Special case: R248 address typo fix (11464 Jasmine St → 1464 Jasmine St) ───
    # Tyler confirmed earlier. We'll write this as part of the cell-update batch.

    # ─── STEP 1: 424 cell updates ───
    updates = json.loads(UPDATES_JSON.read_text())
    print(f"\n[STEP 1] Cell updates planned: {len(updates)}")
    # Add R248 address correction
    updates.append({"row": 248, "col_idx": COL_ADDRESS, "current": "11464 Jasmine St",
                    "new": "1464 Jasmine St", "label": "Address"})
    print(f"  +1 for R248 address typo fix → {len(updates)} total")

    batch_data = []
    for u in updates:
        cell = f"{col_letter(u['col_idx'])}{u['row']}"
        batch_data.append({"range": cell, "values": [[u["new"]]]})

    # batch_update accepts up to ~10,000 ranges per call
    print(f"  Issuing batch_update with {len(batch_data)} ranges…")
    ws.batch_update(batch_data, value_input_option="USER_ENTERED")
    print(f"  ✓ Step 1 complete.")

    # ─── STEP 2: Append 850 new rows ───
    new_records = json.loads(NEW_ROWS_JSON.read_text())
    print(f"\n[STEP 2] New rows to append: {len(new_records)}")

    new_rows = []
    for r in new_records:
        row = [""] * TOTAL_COLS
        row[COL_DATE_NEW_LEAD]      = iso_to_sheet(r.get("date_new_lead"))
        row[COL_SOURCE]             = r.get("source", "smrtPhone")
        row[COL_ADDRESS]            = r.get("address", "") or ""
        row[COL_ZIP]                = r.get("zip", "") or ""
        row[COL_LIST_PROBLEM]       = r.get("list_problem", "") or ""
        row[COL_CAMPAIGN]           = r.get("campaign", "FTM")
        row[COL_CURRENTLY_LISTED]   = r.get("currently_listed", "") or ""
        row[COL_LEAD_TEMP]          = (r.get("first_qualified_temp") or "")
        row[COL_DATE_ADDED_SIFT]    = iso_to_sheet(r.get("date_added_sift"))
        row[COL_DATE_QUALIFIED]     = iso_to_sheet(r.get("date_qualified"))
        row[COL_DATE_NOT_INTERESTED]= iso_to_sheet(r.get("date_not_interested"))
        row[COL_DATE_DEAD_LEAD]     = iso_to_sheet(r.get("date_dead_lead"))
        row[COL_DATE_GHOSTING]      = iso_to_sheet(r.get("date_ghosting_lead"))
        row[COL_DATE_LOST_DEAL]     = iso_to_sheet(r.get("date_lost_deal"))
        new_rows.append(row)

    print(f"  Appending {len(new_rows)} rows in chunks of 250…")
    CHUNK = 250
    appended = 0
    for i in range(0, len(new_rows), CHUNK):
        batch = new_rows[i:i+CHUNK]
        ws.append_rows(batch, value_input_option="USER_ENTERED")
        appended += len(batch)
        print(f"    …{appended}/{len(new_rows)} appended", flush=True)
    print(f"  ✓ Step 2 complete.")

    # ─── STEP 3: Sort sheet by Date New Lead desc ───
    print(f"\n[STEP 3] Sorting sheet by Date New Lead descending…")
    # gspread's sort: ws.sort((column_index_1based, 'asc'|'des'), range='A2:W')
    # The Sheets API treats dates as serial numbers when value_input_option=USER_ENTERED
    # so date sort works if the cells parsed as dates.
    # Get final row count after appends
    final_rows = ws.row_count
    # Use the data rows only (skip header)
    range_str = f"A2:{col_letter(TOTAL_COLS-1)}{final_rows}"
    print(f"  Sort range: {range_str}")
    ws.sort((1, "des"), range=range_str)  # column 1 = Date New Lead
    print(f"  ✓ Step 3 complete.")

    print(f"\n=== ALL THREE STEPS COMPLETE ===")
    print(f"Sheet now has {ws.row_count} rows.")


if __name__ == "__main__":
    main()
