#!/usr/bin/env python3
"""
weekly_qc_summary.py — read-only QC scan for the weekly Monday Slack post.

Counts records and classifies defects on the Lead Management and Acquisitions
boards, then prints a Slack-ready markdown summary to stdout. Designed to be
called from a scheduled task; the scheduled Claude session pipes the output
into slack_send_message.

NO WRITES. This is a pure read-only scan.
"""
from __future__ import annotations
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path

HERE = Path(__file__).resolve()
CLIENTS = HERE.parents[4] / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                # noqa: E402
from crm_filters import CRMFilters           # noqa: E402
from throttle import Throttle                # noqa: E402

LM = "70d71cb7-b2c0-412b-887c-9d172f32c35d"
ACQ = "673ad17b-5e83-437a-98b5-60f06b0acaac"

# LM column → expected status family + expected task keyword
LM_COLS = {
    "3e25a2cd-b5e9-49c6-b242-640ad29630b4": ("New Lead",          ["new_lead"],              "call new lead"),
    "5e74b242-43b9-4d85-a7bf-bf37f7fea36d": ("No Contact",        ["no contact new lead"],   "no contact new lead"),
    "1f7a9f1e-d8bf-4863-badb-e8faf26f2457": ("Nurture",           ["no contact new lead"],   "nurture"),
    "00e807ec-348b-410c-923d-d1244a5c9cc2": ("Cold Leads",        ["cold lead"],             "cold"),
    "8f3374d8-93c5-487d-8dfa-8acea7fb43c7": ("Warm Leads",        ["warm lead"],             "warm"),
    "1a7d1fda-0fda-4fa0-aa4e-ecb17d1ba915": ("Hot Leads",         ["hot lead"],              "hot"),
}

# Acq column → expected statuses + expected task keyword + expected assignee name
TIM_UUID = "2c080eaa-e6d0-47f9-bef7-68c6d9fb4c33"
QUENTIN_UUID = "497236e0-d324-4138-972c-05c791f737e5"

ACQ_COLS = {
    "81ce81b7-5c3b-4d86-9325-9b34f0fdba8e": ("Underwrite",                ["cold lead","warm lead","hot lead"], "underwrite deal", QUENTIN_UUID),
    "23bac5cf-aa96-4c86-bf1e-8907c5cc4ec0": ("Appointment / Make Offer",  ["cold lead","warm lead","hot lead"], "make offer",      TIM_UUID),
    "a8ba31c1-6578-4c85-8970-6b8a05499be2": ("Offer Follow-Up",           ["cold lead","warm lead","hot lead"], "offer follow-up", TIM_UUID),
}

OFF_BOARD_STATUSES = {
    "listed","sold","lost_deal","closed","Dead Lead","Ghosting Lead",
    "not_interested","close_out","follow_up","MAKE OFFER","underwrite",
}

crm = CRMClient(throttle=Throttle(min_ms=0, max_ms=0))
cf  = CRMFilters()


def pull_column(board: str, col: str) -> list[dict]:
    out = []
    offset = 0
    while True:
        r = cf.apply_filter({"any_boards":[board], "any_columns":[col]}, limit=200, offset=offset)
        rows = r.get("results") or []
        out.extend(rows)
        total = r.get("count") or len(rows)
        if len(out) >= total or not rows: break
        offset += 200
    return out


def classify_lm(rec: dict, col_info: tuple, tasks: list[dict]) -> str | None:
    """Return defect category or None if clean."""
    name, expected_statuses, expected_task_kw = col_info
    status = (rec.get("status") or "").lower()
    n = len(tasks)
    if not status:
        return "no-status"
    if status in OFF_BOARD_STATUSES or status.title() in OFF_BOARD_STATUSES:
        return "off-board-status"
    if status not in [s.lower() for s in expected_statuses]:
        return "status-mismatch"
    if n == 0:
        return "no-task"
    if n >= 2:
        return "duplicate-tasks"
    if expected_task_kw not in (tasks[0].get("title") or "").lower():
        return "wrong-task"
    return None


def classify_acq(rec: dict, col_info: tuple, tasks: list[dict]) -> str | None:
    name, expected_statuses, expected_task_kw, expected_assignee = col_info
    status = (rec.get("status") or "").lower()
    n = len(tasks)
    if status in {s.lower() for s in OFF_BOARD_STATUSES}:
        return "off-board-status"
    if status not in [s.lower() for s in expected_statuses]:
        return "legacy-or-mismatch-status"
    if n == 0:
        return "no-task"
    if n >= 2:
        return "duplicate-tasks"
    t = tasks[0]
    if expected_task_kw not in (t.get("title") or "").lower():
        return "wrong-task"
    if expected_assignee and (t.get("assigned_to_user") or {}).get("uuid") != expected_assignee:
        return "wrong-assignee"
    return None


def scan_board(board_uuid: str, cols_map: dict, classifier) -> dict:
    """Returns dict per phase with count + defect breakdown."""
    out = {}
    for col_uuid, col_info in cols_map.items():
        recs = pull_column(board_uuid, col_uuid)
        defect_counts = Counter()
        def fetch_tasks(rec):
            return rec, crm.get_tasks(rec["uuid"], completed=False)
        with ThreadPoolExecutor(max_workers=24) as pool:
            for fut in as_completed([pool.submit(fetch_tasks, r) for r in recs]):
                rec, tasks = fut.result()
                cat = classifier(rec, col_info, tasks)
                if cat: defect_counts[cat] += 1
        out[col_info[0]] = {"total": len(recs), "defects": dict(defect_counts)}
    return out


def fmt_slack(today_iso: str, lm_data: dict, acq_data: dict) -> str:
    lines = [
        f"*FCRE Weekly QC Report — {today_iso}*",
        "",
    ]
    # Lead Management
    lm_total = sum(p["total"] for p in lm_data.values())
    lm_defects = sum(sum(p["defects"].values()) for p in lm_data.values())
    lm_emoji = "✅" if lm_defects == 0 else "⚠️"
    lines.append(f"{lm_emoji} *Lead Management Board* — {lm_total} active records")
    if lm_defects == 0:
        lines.append("    All phases clean.")
    else:
        for phase, d in lm_data.items():
            if d["defects"]:
                breakdown = ", ".join(f"{k}: {v}" for k, v in d["defects"].items())
                lines.append(f"    • {phase}: {sum(d['defects'].values())} defect(s) — {breakdown}")
    lines.append("")
    # Acquisitions
    acq_total = sum(p["total"] for p in acq_data.values())
    acq_defects = sum(sum(p["defects"].values()) for p in acq_data.values())
    acq_emoji = "✅" if acq_defects == 0 else "⚠️"
    lines.append(f"{acq_emoji} *Acquisitions Board* — {acq_total} records on active phases (Underwrite / Make Offer / Offer Follow-Up)")
    if acq_defects == 0:
        lines.append("    All phases clean.")
    else:
        for phase, d in acq_data.items():
            if d["defects"]:
                breakdown = ", ".join(f"{k}: {v}" for k, v in d["defects"].items())
                lines.append(f"    • {phase}: {sum(d['defects'].values())} defect(s) — {breakdown}")
    lines.append("")
    total_defects = lm_defects + acq_defects
    if total_defects == 0:
        lines.append(f"🎯 *Total defects: 0 / {lm_total + acq_total} records.* Pipeline is hygienic.")
    else:
        lines.append(f"📋 *Total defects: {total_defects} / {lm_total + acq_total} records.* Run the appropriate QA skill to fix.")
    return "\n".join(lines)


def main() -> int:
    today_iso = date.today().isoformat()
    print(f"[weekly_qc_summary] Scanning LM board…", file=sys.stderr)
    lm_data = scan_board(LM, LM_COLS, classify_lm)
    print(f"[weekly_qc_summary] Scanning Acq board…", file=sys.stderr)
    acq_data = scan_board(ACQ, ACQ_COLS, classify_acq)
    print(fmt_slack(today_iso, lm_data, acq_data))
    return 0


if __name__ == "__main__":
    sys.exit(main())
