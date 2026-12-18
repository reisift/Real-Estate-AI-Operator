#!/usr/bin/env python3
"""
audit.py — LM Hygiene Audit (Layer 1)

Scans every record on the Lead Management SiftLine board, checks status vs.
phase vs. task, classifies each into auto-fix / review-needed / no-action,
and outputs a CSV + summary.

Does NOT write to DataSift. Approval gate is handled by the operator reviewing
the summary before the (separate) execute step runs.

Usage:
    python3 audit.py
    python3 audit.py --account fcre-prod
    python3 audit.py --limit 50         # cap per column for smoke testing

Output:
    Administrative/QA/Resources/audits/lm-hygiene-YYYY-MM-DD.csv
    Stdout summary
"""

from __future__ import annotations
import argparse
import csv
import json
import sys
import urllib.parse
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date
from pathlib import Path
from typing import Any, Optional

# ── Bootstrap: put Shared/clients on the path so we can import the CRM client ──
HERE = Path(__file__).resolve()
FCRE_ROOT = HERE.parents[4]    # .../FCRE/
CLIENTS = FCRE_ROOT / "Shared" / "clients"
if str(CLIENTS) not in sys.path:
    sys.path.insert(0, str(CLIENTS))

from crm_api import CRMClient                      # noqa: E402
from crm_filters import CRMFilters                 # noqa: E402
from reisift_auth import get_headers, get_base_urls  # noqa: E402
from throttle import Throttle                       # noqa: E402

# ── Constants ─────────────────────────────────────────────────────────────────

LM_BOARD_ID = "70d71cb7-b2c0-412b-887c-9d172f32c35d"

# Phase taxonomy on the Lead Management board.
# Columns are categorized so the classifier knows what rules to apply.
ACTIVE_PHASE_KEYWORDS  = ["new lead", "no contact", "nurture", "cold", "warm", "hot"]
TERMINAL_PHASE_KEYWORDS = ["ghosting", "dead lead", "not interested", "lost deal", "became buyer"]
HOLDING_PEN_KEYWORDS    = ["needs review"]
HANDOFF_PHASE_KEYWORDS  = ["send to acquisitions", "make offer"]

# Statuses considered active on the Lead Management board.
ACTIVE_LM_STATUSES = {
    "new_lead",
    "No Contact New Lead",
    "Cold Lead",
    "Warm Lead",
    "Hot Lead",
}

# Status → expected ACTIVE phase keyword(s).
# Substring + case-insensitive match against column titles.
STATUS_TO_PHASE_KEYWORDS: dict[str, list[str]] = {
    "new_lead":              ["new lead"],          # New Lead column only
    "No Contact New Lead":   ["no contact", "nurture"],  # either valid
    "Cold Lead":             ["cold"],
    "Warm Lead":             ["warm"],
    "Hot Lead":              ["hot"],
}

# Terminal status → matching terminal column keyword.
TERMINAL_STATUS_TO_PHASE: dict[str, str] = {
    "Ghosting Lead":   "ghosting",
    "Dead Lead":       "dead lead",
    "not_interested":  "not interested",
    "lost_deal":       "lost deal",
}

# Statuses that mean the property is OFF the lead pipeline entirely
# (deal in progress or already exited) — should not sit on LM board at all.
OFF_BOARD_STATUSES = {
    "under_contract", "closed", "sold", "listed", "MAKE OFFER",
    "Long Term Follow up", "Exhausted",
}

# Task titles that match a phase. Same case-insensitive substring rule.
# ORDER MATTERS: longer/more-specific keywords first so they match before
# the broader "new lead" catches "no contact new lead" and "nurture new lead".
PHASE_KEYWORD_TO_EXPECTED_TASK: list[tuple[str, str]] = [
    ("no contact",     "No Contact New Lead"),
    ("nurture",        "Nurture New Lead"),
    ("new lead",       "Call New Lead"),
    ("cold",           "Cold Follow-Up"),
    ("warm",           "Warm Follow-Up"),
    ("hot",            "Hot Follow-Up"),
]


# ── Column resolution ─────────────────────────────────────────────────────────

def list_lm_columns(account: Optional[str] = None) -> list[dict]:
    """Hit /siftline/board/{LM_BOARD_ID}/column/ and return all columns."""
    base = get_base_urls()["api"].rstrip("/")
    url = f"{base}/api/internal/siftline/board/{LM_BOARD_ID}/column/?offset=0&limit=999"
    headers = get_headers(account=account) if account else get_headers()
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=20.0) as resp:
        payload = json.loads(resp.read())
    return payload.get("results") or payload.get("data") or []


# ── Classification helpers ────────────────────────────────────────────────────

def phase_matches_status(status: str, phase_title: str) -> bool:
    """Does this phase title fall in the family expected for this status?"""
    keywords = STATUS_TO_PHASE_KEYWORDS.get(status, [])
    phase_lc = phase_title.lower()
    return any(k in phase_lc for k in keywords)


def expected_task_for_phase(phase_title: str) -> Optional[str]:
    phase_lc = phase_title.lower()
    for kw, task in PHASE_KEYWORD_TO_EXPECTED_TASK:
        if kw in phase_lc:
            return task
    return None


def task_matches_phase(task_title: str, phase_title: str) -> bool:
    expected = expected_task_for_phase(phase_title)
    if not expected:
        return True   # phase we don't know about — don't flag the task
    return expected.lower() in task_title.lower()


def phase_category(phase_title: str) -> str:
    """Return one of: active, terminal, holding-pen, handoff, unknown."""
    phase_lc = phase_title.lower()
    if any(k in phase_lc for k in HANDOFF_PHASE_KEYWORDS):
        return "handoff"
    if any(k in phase_lc for k in HOLDING_PEN_KEYWORDS):
        return "holding-pen"
    if any(k in phase_lc for k in TERMINAL_PHASE_KEYWORDS):
        return "terminal"
    if any(k in phase_lc for k in ACTIVE_PHASE_KEYWORDS):
        return "active"
    return "unknown"


def terminal_phase_matches_status(status: str, phase_title: str) -> bool:
    """Does this terminal status belong in this terminal phase?"""
    expected_kw = TERMINAL_STATUS_TO_PHASE.get(status)
    if not expected_kw:
        return False
    return expected_kw in phase_title.lower()


def classify_record(
    *,
    status: Optional[str],
    phase_title: str,
    open_tasks: list[dict],
) -> tuple[str, str, str]:
    """Return (issue_type, proposed_action, bucket)."""
    cat = phase_category(phase_title)

    # ---- Handoff phase: leave alone ----
    if cat == "handoff":
        return ("no-action", "Send-to-Acquisitions handoff in flight — leave alone.", "no-action")

    # ---- Holding pen (Needs Review): inspect status for auto-moves ----
    if cat == "holding-pen":
        # True terminal statuses → auto-move to matching terminal column.
        # Destination is unambiguous, no LM judgment needed.
        if status in TERMINAL_STATUS_TO_PHASE:
            target = TERMINAL_STATUS_TO_PHASE[status]
            return (
                "terminal-in-needs-review",
                f"Terminal status '{status}' in Needs Review. Auto-move to '{target}' column.",
                "auto-fix",
            )
        # Off-board / deal-in-flight statuses (MAKE OFFER, under_contract, sold,
        # closed, listed, etc.) need LM eyes — these may have come back from
        # Acquisitions via "Send Back to LM" with valid context (rejected offer,
        # collapsed deal). LM decides whether to revive to Cold/Warm/Hot or
        # route to a terminal.
        if status in OFF_BOARD_STATUSES:
            return (
                "off-board-in-needs-review",
                (
                    f"Status '{status}' in Needs Review. Likely returned from Acquisitions. "
                    "LM must re-qualify: revive to Cold/Warm/Hot, or move to a terminal."
                ),
                "review-needed",
            )
        # Active or unknown status → lead manager triages
        return (
            "needs-triage",
            "Record sits in 'Needs Review' and needs manual qualification by the lead manager.",
            "review-needed",
        )

    # ---- Unknown phase: surface for review ----
    if cat == "unknown":
        return (
            "unknown-phase",
            f"Phase '{phase_title}' is not in the known taxonomy. Manual review.",
            "review-needed",
        )

    # ---- No status at all ----
    if not status:
        return (
            "inactive-status",
            "Record has no status. Set a status before further routing.",
            "review-needed",
        )

    # ---- Terminal phase: status must match the terminal ----
    if cat == "terminal":
        if terminal_phase_matches_status(status, phase_title):
            # Terminals shouldn't have active tasks per LEAD_FLOW.md
            if open_tasks:
                return (
                    "terminal-with-task",
                    f"Terminal phase '{phase_title}' has an open task. Remove it (terminals have no tasks).",
                    "auto-fix",
                )
            return ("no-action", "Terminal status correctly placed.", "no-action")
        # Status doesn't match terminal phase
        if status in ACTIVE_LM_STATUSES:
            return (
                "active-on-terminal",
                (
                    f"Active status '{status}' is sitting in terminal phase '{phase_title}'. "
                    "Either revive it to its active phase OR confirm the terminal status."
                ),
                "review-needed",
            )
        return (
            "wrong-terminal",
            f"Status '{status}' does not match terminal phase '{phase_title}'. Move to correct terminal.",
            "review-needed",
        )

    # ---- Active phase from here on ----
    # Off-board statuses (sold, closed, listed, etc.)
    if status in OFF_BOARD_STATUSES:
        return (
            "off-board-status",
            f"Status '{status}' means this is no longer a lead. Move off LM (Lost Deal column or another board).",
            "review-needed",
        )

    # Terminal status sitting in active phase (Ghosting in Cold, Dead in Warm, etc.)
    if status in TERMINAL_STATUS_TO_PHASE:
        target = TERMINAL_STATUS_TO_PHASE[status]
        return (
            "terminal-on-active",
            f"Status '{status}' is terminal but card sits in active phase '{phase_title}'. Move card to '{target}' column.",
            "auto-fix",
        )

    # Active status, but not in our known active set
    if status not in ACTIVE_LM_STATUSES:
        return (
            "unknown-status",
            f"Status '{status}' is not in the known active set. Manual review.",
            "review-needed",
        )

    # Active status, but doesn't match phase family
    if not phase_matches_status(status, phase_title):
        return (
            "mismatch",
            (
                f"Status '{status}' does not match active phase '{phase_title}'. "
                "Either update status or move card — needs call-note review."
            ),
            "review-needed",
        )

    # ---- Status and phase aligned, check tasks ----
    n = len(open_tasks)
    expected_task = expected_task_for_phase(phase_title)

    if n == 0:
        action = (
            f"Phase is '{phase_title}' but record has no open task. Add task '{expected_task}'."
            if expected_task else
            f"Phase is '{phase_title}' but record has no open task."
        )
        return ("missing-task", action, "auto-fix")

    if n >= 2:
        return (
            "duplicate-tasks",
            f"Record has {n} open tasks. Keep most recent matching task, delete others.",
            "auto-fix",
        )

    task_title = open_tasks[0].get("title") or ""
    if not task_matches_phase(task_title, phase_title):
        return (
            "wrong-task",
            (
                f"Task '{task_title}' does not match phase '{phase_title}'. "
                "Could be wrong task OR wrong phase — needs review."
            ),
            "review-needed",
        )

    return ("no-action", "Status, phase, and task all aligned.", "no-action")


def is_skip_phase(phase_title: str) -> bool:
    """True for phases the audit should not enumerate (handoff)."""
    return phase_category(phase_title) == "handoff"


# ── Main scan ─────────────────────────────────────────────────────────────────

def fetch_records_in_column(
    cf: CRMFilters, column_uuid: str, *, page_size: int = 100, hard_limit: Optional[int] = None,
) -> list[dict]:
    """Paginate through every record in a single column on the LM board."""
    out: list[dict] = []
    offset = 0
    while True:
        must = {
            "any_boards":  [LM_BOARD_ID],
            "any_columns": [column_uuid],
        }
        resp = cf.apply_filter(must, limit=page_size, offset=offset, ordering="-list_count")
        results = resp.get("results") or resp.get("data") or []
        out.extend(results)
        total = resp.get("total") or resp.get("count") or len(out)
        if hard_limit and len(out) >= hard_limit:
            return out[:hard_limit]
        if len(out) >= total or not results:
            break
        offset += page_size
    return out


def enrich_record(crm: CRMClient, record: dict) -> dict:
    """Pull tasks + cards for one record. Returns a flattened dict for classification."""
    uuid = record["uuid"]
    tasks = crm.get_tasks(uuid)
    cards = crm.get_cards(uuid)

    open_tasks = [t for t in tasks if not t.get("is_completed", t.get("completed", False))]

    # Pick the LM card (the one whose board.uuid matches LM_BOARD_ID)
    lm_card = next(
        (c for c in cards if (c.get("board") or {}).get("uuid") == LM_BOARD_ID),
        None,
    )

    return {
        "record":     record,
        "open_tasks": open_tasks,
        "lm_card":    lm_card,
    }


def run_audit(
    *,
    account: Optional[str],
    hard_limit: Optional[int],
    phase_filters: Optional[list[str]] = None,
    no_throttle: bool = False,
) -> dict[str, Any]:
    # Read-only audits don't need human-pacing. Disable throttle for speed.
    throttle = Throttle(min_ms=0, max_ms=0) if no_throttle else None
    crm = CRMClient(throttle=throttle)
    cf  = CRMFilters(account=account)

    print("Resolving LM board columns…")
    all_columns = list_lm_columns(account=account)
    all_columns = [c for c in all_columns if c.get("title")]
    all_columns.sort(key=lambda c: c.get("order", 0))

    # Optional phase filter: keep only columns whose title contains any keyword
    if phase_filters:
        keywords_lc = [k.lower() for k in phase_filters]
        columns = [
            c for c in all_columns
            if any(k in c["title"].lower() for k in keywords_lc)
        ]
        print(f"  Filtered to {len(columns)} of {len(all_columns)} column(s) "
              f"matching: {', '.join(phase_filters)}")
    else:
        columns = all_columns
        print(f"  {len(columns)} column(s):")

    for c in columns:
        print(f"    - {c['title']}  ({c['uuid']})")

    # ---- enumerate records per column ----
    records_by_column: dict[str, list[dict]] = {}
    for col in columns:
        if is_skip_phase(col["title"]):
            print(f"\n[SKIP] {col['title']} — handoff phase, not audited.")
            continue
        print(f"\nFetching records in '{col['title']}'…")
        recs = fetch_records_in_column(cf, col["uuid"], hard_limit=hard_limit)
        print(f"  → {len(recs)} record(s).")
        records_by_column[col["uuid"]] = recs

    # ---- enrich (tasks + cards) in parallel ----
    findings: list[dict] = []
    for col in columns:
        recs = records_by_column.get(col["uuid"], [])
        if not recs:
            continue
        print(f"\nEnriching {len(recs)} record(s) on '{col['title']}'…")
        with ThreadPoolExecutor(max_workers=24) as pool:
            futures = {pool.submit(enrich_record, crm, r): r for r in recs}
            for fut in as_completed(futures):
                e = fut.result()
                rec = e["record"]
                lm_card = e["lm_card"] or {}
                phase_title = (lm_card.get("column") or {}).get("title") or col["title"]
                card_uuid = lm_card.get("uuid", "")

                issue, action, bucket = classify_record(
                    status=rec.get("status"),
                    phase_title=phase_title,
                    open_tasks=e["open_tasks"],
                )

                addr = rec.get("address") or {}
                first_task = (e["open_tasks"][0].get("title") if e["open_tasks"] else "")

                findings.append({
                    "record_uuid":      rec["uuid"],
                    "address":          addr.get("street", ""),
                    "city":             addr.get("city", ""),
                    "current_phase":    phase_title,
                    "current_status":   rec.get("status") or "",
                    "current_task":     first_task,
                    "task_count":       len(e["open_tasks"]),
                    "issue_type":       issue,
                    "proposed_action":  action,
                    "bucket":           bucket,
                    "card_uuid":        card_uuid,
                })

    return {"columns": columns, "findings": findings}


# ── Output ────────────────────────────────────────────────────────────────────

def write_csv(findings: list[dict], out_path: Path) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "record_uuid", "address", "city",
        "current_phase", "current_status", "current_task", "task_count",
        "issue_type", "proposed_action", "bucket", "card_uuid",
    ]
    with open(out_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for row in findings:
            w.writerow(row)


def print_summary(findings: list[dict], csv_path: Path) -> None:
    total = len(findings)
    by_bucket: dict[str, int] = {}
    by_issue: dict[str, int] = {}
    for f in findings:
        by_bucket[f["bucket"]]    = by_bucket.get(f["bucket"], 0) + 1
        by_issue[f["issue_type"]] = by_issue.get(f["issue_type"], 0) + 1

    pct = lambda n: f"{(n/total*100):.1f}%" if total else "0.0%"

    print("\n" + "=" * 60)
    print(f"LM Hygiene Audit — {date.today().isoformat()}")
    print("=" * 60)
    print(f"Total records scanned: {total}")
    print(f"  No action needed:    {by_bucket.get('no-action', 0)}    ({pct(by_bucket.get('no-action', 0))})")
    print(f"  Auto-fix queue:      {by_bucket.get('auto-fix', 0)}    ({pct(by_bucket.get('auto-fix', 0))})")
    print(f"  Review-needed queue: {by_bucket.get('review-needed', 0)}    ({pct(by_bucket.get('review-needed', 0))})")

    print("\nBreakdown by issue type:")
    for issue in sorted(by_issue, key=by_issue.get, reverse=True):
        if issue == "no-action":
            continue
        print(f"  {issue:20s} {by_issue[issue]}")

    print(f"\nCSV saved to: {csv_path}")
    print("\nNext step: review the CSV, then run the executor with the operator's approval.")


# ── CLI ───────────────────────────────────────────────────────────────────────

def main() -> int:
    p = argparse.ArgumentParser(description="LM Hygiene Audit (Layer 1)")
    p.add_argument("--account", help="DataSift account name (default: env)")
    p.add_argument("--limit", type=int, help="Cap records per column (smoke testing)")
    p.add_argument(
        "--phase",
        nargs="+",
        help="Only scan columns whose title matches one of these keywords. "
             "Example: --phase cold (just Cold) or --phase ghosting dead "
             "'not interested' 'lost deal' 'became buyer' (all terminals).",
    )
    p.add_argument(
        "--tag",
        help="Append this tag to the CSV filename (e.g., 'terminals', 'cold').",
    )
    p.add_argument(
        "--no-throttle",
        action="store_true",
        help="Disable the human-pacing throttle (faster for read-only batch audits).",
    )
    args = p.parse_args()

    result = run_audit(
        account=args.account,
        hard_limit=args.limit,
        phase_filters=args.phase,
        no_throttle=args.no_throttle,
    )
    findings = result["findings"]

    out_dir = FCRE_ROOT / "Administrative" / "QA" / "Resources" / "audits"
    suffix = f"-{args.tag}" if args.tag else ""
    csv_path = out_dir / f"lm-hygiene-{date.today().isoformat()}{suffix}.csv"
    write_csv(findings, csv_path)
    print_summary(findings, csv_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
