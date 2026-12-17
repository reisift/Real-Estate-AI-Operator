#!/usr/bin/env python3
"""
add_acq_missing.py — find Acq-board records that are NOT in:
  (a) the Leads Summary sheet, AND
  (b) the existing missing-leads-to-insert list (LM board scan)

Enrich those Acq-only records the same way and merge into the master
to-insert JSON.

Output: /tmp/missing_leads_to_insert_enriched.json (re-written, expanded)
"""
from __future__ import annotations
import json
import re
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

import gspread
from google.oauth2.service_account import Credentials

ACQ_BOARD = "673ad17b-5e83-437a-98b5-60f06b0acaac"
SHEET_ID = "16NtvfYw_90MkarBcd2nnCHdVUxW72y1mRCq8S16tg2s"
SHEET_TAB = "Leads Summary"
SA = HERE.parents[2].parents[1] / "Administrative" / "KPIs" / "fcre-kpi-bot" / "service_account.json"

TEMPERATURES = {"cold lead":"COLD","warm lead":"WARM","hot lead":"HOT"}
LIST_PRIORITY = [
    "Pre Probate","Probate",
    "Pre-Foreclosures - Lis Pendens","Pre-Foreclosures - Notice of Default","Pre-Foreclosures - Final Judgement",
    "Foreclosure","Lis Pendens","Tax Delinquent","Tax Liens","Code Violations","Vacant","Divorce",
    "Bankruptcy","Inheritance","High Equity","Absentee Owners","Senior","Low Credit Score","Bad Credit","Low Income",
    "Judgements","Judgement",
]

DIRECTIONALS = {"e","w","n","s","ne","nw","se","sw","east","west","north","south"}
STREET_SUFFIXES = {"st","street","rd","road","ave","avenue","blvd","boulevard","ln","lane","dr","drive","ct","court",
                   "cir","circle","pl","place","pkwy","parkway","way","ter","terrace","trl","trail","hwy","highway"}

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf = CRMFilters()


def normalize_address(addr: str) -> str:
    if not addr: return ""
    a = addr.lower()
    if "," in a: a = a.split(",")[0]
    a = re.sub(r"[^a-z0-9]+"," ",a).strip()
    return " ".join(p for p in a.split() if p not in DIRECTIONALS and p not in STREET_SUFFIXES)


def parse_ts(ts): return ts.split(" ")[0] if ts else None


def pick_priority_list(names):
    if not names: return ""
    for pn in LIST_PRIORITY:
        for n in names:
            if n.lower() == pn.lower(): return n
    for pn in LIST_PRIORITY:
        for n in names:
            if pn.lower() in n.lower(): return n
    return names[0]


def extract_canonical_and_list(uuid):
    out = {"uuid": uuid,"current_status":None,"date_added_sift":None,"date_new_lead":None,
           "date_qualified":None,"first_qualified_temp":None,"date_not_interested":None,
           "date_dead_lead":None,"date_ghosting_lead":None,"date_lost_deal":None,
           "source":"smrtPhone","campaign":"FTM","currently_listed":"","list_problem":""}
    full = crm.get_record(uuid)
    out["current_status"] = full.get("status")
    addr = full.get("address") or {}
    out["address"] = addr.get("street")
    out["city"] = addr.get("city")
    out["state"] = addr.get("state")
    out["zip"] = (addr.get("postal_code","") or "").split("-")[0]
    out["county"] = addr.get("county")
    out["dataflik_id"] = full.get("dataflik_id")

    events = crm.get_activity_log(uuid, limit=300, max_pages=4)
    if events:
        out["date_added_sift"] = parse_ts(sorted(events, key=lambda e: e.get("timestamp",""))[0].get("timestamp",""))
    se = sorted([e for e in events if e.get("event_type")=="property.status.updated"], key=lambda e: e.get("timestamp",""))
    new_lead_ts = None
    for e in se:
        s = e.get("payload",{}).get("property",{}).get("status",[])
        if len(s)!=2: continue
        to = (s[1] or "").lower().strip()
        ts = parse_ts(e.get("timestamp",""))
        if to == "new_lead":
            out["date_new_lead"] = ts
            new_lead_ts = e.get("timestamp","")
        if to in TEMPERATURES and out["date_qualified"] is None:
            out["date_qualified"] = ts; out["first_qualified_temp"] = TEMPERATURES[to]
        if to == "not_interested" and out["date_not_interested"] is None: out["date_not_interested"] = ts
        elif to == "dead lead" and out["date_dead_lead"] is None: out["date_dead_lead"] = ts
        elif to == "ghosting lead" and out["date_ghosting_lead"] is None: out["date_ghosting_lead"] = ts
        elif to == "lost_deal" and out["date_lost_deal"] is None: out["date_lost_deal"] = ts

    # Most recent list before new_lead
    list_events = [e for e in events if e.get("event_type")=="property.lists.added" and e.get("payload",{}).get("lists")]
    list_events.sort(key=lambda e: e.get("timestamp",""), reverse=True)
    if new_lead_ts:
        for e in list_events:
            if e.get("timestamp","") <= new_lead_ts:
                out["list_problem"] = pick_priority_list(e["payload"]["lists"]); break
        if not out["list_problem"] and list_events:
            out["list_problem"] = pick_priority_list(list_events[0]["payload"]["lists"])
    elif list_events:
        out["list_problem"] = pick_priority_list(list_events[0]["payload"]["lists"])
    return out


def main():
    # Read sheet addresses
    creds = Credentials.from_service_account_file(str(SA), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly","https://www.googleapis.com/auth/drive.readonly"])
    gc = gspread.authorize(creds)
    ws = gc.open_by_key(SHEET_ID).worksheet(SHEET_TAB)
    rows = ws.get_all_values()
    sheet_addrs = {normalize_address(r[2]) for r in rows[1:] if len(r)>2 and r[2].strip()}
    print(f"Sheet addresses: {len(sheet_addrs)}")

    # Read existing missing list to know what's already going to be added
    enriched_path = Path("/tmp/missing_leads_to_insert_enriched.json")
    existing_missing = json.loads(enriched_path.read_text()) if enriched_path.exists() else []
    existing_uuids = {r["uuid"] for r in existing_missing}
    existing_addrs = {normalize_address(r.get("address","")) for r in existing_missing}
    print(f"Existing missing list: {len(existing_missing)}  ({len(existing_uuids)} unique uuids)")

    # Pull Acq board
    print("Pulling Acq board records…")
    acq = []
    offset = 0
    while True:
        r = cf.apply_filter({"any_boards":[ACQ_BOARD]}, limit=200, offset=offset)
        page = r.get("results") or []
        acq.extend(page)
        total = r.get("count") or len(page)
        if len(acq) >= total or not page: break
        offset += 200
    print(f"  Acq board records: {len(acq)}")

    # Find Acq-only records not in sheet AND not in existing missing list
    acq_only = []
    for rec in acq:
        if rec["uuid"] in existing_uuids: continue
        addr = (rec.get("address") or {}).get("street") or ""
        norm = normalize_address(addr)
        if norm in sheet_addrs: continue
        if norm in existing_addrs: continue
        acq_only.append(rec)
    print(f"  → {len(acq_only)} Acq records not in sheet AND not in LM-missing list")

    if not acq_only:
        print("Nothing to add. Done.")
        return

    # Enrich each
    enriched = []
    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(extract_canonical_and_list, r["uuid"]): r for r in acq_only}
        for fut in as_completed(futures):
            try:
                enriched.append(fut.result())
            except Exception as e:
                print(f"  err: {e}")
            done += 1
            if done % 25 == 0:
                print(f"    …{done}/{len(acq_only)}", flush=True)

    print(f"Enriched {len(enriched)} Acq-only records")

    # Merge and re-sort
    combined = existing_missing + enriched
    combined.sort(key=lambda r: r.get("date_new_lead") or "0000-00-00", reverse=True)
    enriched_path.write_text(json.dumps(combined, indent=2))

    from collections import Counter
    statuses = Counter(r.get("current_status") for r in enriched)
    print(f"\nAcq-only status mix:")
    for s, n in statuses.most_common():
        print(f"  {n:4}  {s}")

    print(f"\nTotal to-insert now: {len(combined)} (existing {len(existing_missing)} + new {len(enriched)})")
    print(f"Output: {enriched_path}")


if __name__ == "__main__":
    main()
