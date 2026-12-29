"""
kpi_qa.py — Lead Management KPI + QA (STAB'M) for Roma. Read-only.

Pulls the Lead Management board from DataSift, buckets every lead, STAB'Ms each one,
scores the previous day's follow-up, and renders the Discord dashboard. All of it is
data and math: Roma writes her summary on top of what run_report() returns.

Names → ids are looked up live on every run (boards, phases, statuses, task presets),
so renaming or rebuilding a board in DataSift needs no config change. config.json only
holds the timezone, thresholds and optional name overrides.

Usage:
  python kpi_qa.py                    # print the dashboard
  python kpi_qa.py --json             # full result as JSON

Exit codes: 0 ran, 1 API error, 2 auth problem.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

SKILL_DIR = Path(__file__).resolve().parents[1]
CONFIG_PATH = SKILL_DIR / "config.json"


def _find_repo_root() -> Path:
    for parent in Path(__file__).resolve().parents:
        if (parent / "clients" / "datasift_account.py").is_file():
            return parent
    raise SystemExit("Could not find the repo's clients/ folder (datasift_account.py).")


def _load_env(repo_root: Path) -> None:
    """Pick up DATASIFT_API_KEY from the repo .env for local runs. Real env vars win."""
    env_file = repo_root / ".env"
    if not env_file.is_file():
        return
    try:
        from dotenv import load_dotenv
    except ImportError:
        return
    load_dotenv(env_file, override=False)


_REPO_ROOT = _find_repo_root()
_load_env(_REPO_ROOT)
if str(_REPO_ROOT / "clients") not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT / "clients"))

from datasift_account import Account, CRMError  # noqa: E402
from datasift_auth import DataSiftAuthError  # noqa: E402
from throttle import Throttle  # noqa: E402

LOOKBACK_DAYS = 30
WORKERS = 3
MAX_RETRIES = 6


# ── names → roles (no ids stored anywhere) ───────────────────────────────────

def norm(text: Any) -> str:
    """'WARM Follow-Up  (15 Day)' → 'warm follow up'; 'New Lead (Unqualified)' → 'new lead'."""
    s = str(text or "").lower().replace("_", " ").replace("-", " ")
    s = re.sub(r"\([^)]*\)", " ", s)
    return re.sub(r"\s+", " ", s).strip()


_STATUS_ROLES = {
    "new lead": "new_lead",
    "no contact new lead": "unqualified", "no contact": "unqualified",
    "nurture new lead": "unqualified", "nurture": "unqualified", "unqualified": "unqualified",
    "cold": "cold", "cold lead": "cold",
    "warm": "warm", "warm lead": "warm",
    "hot": "hot", "hot lead": "hot",
    "ghosting": "terminal", "ghosting lead": "terminal", "not interested": "terminal",
    "not interested anymore": "terminal", "lost deal": "terminal", "dead lead": "terminal", "dead": "terminal",
}
LEAD_STATUS_ROLES = ("new_lead", "unqualified", "cold", "warm", "hot")


def phase_role(title: str) -> str:
    t = norm(title)
    if "no contact" in t:
        return "no_contact"
    if "nurture" in t:
        return "nurture"
    if "review" in t:
        return "needs_review"
    if any(k in t for k in ("acquisition", "aqs", "make offer", "send to")):
        return "handoff"
    if any(k in t for k in ("not interested", "lost", "dead", "ghost")):
        return "terminal"
    if "new lead" in t:
        return "new_lead"
    for temp in ("cold", "warm", "hot"):
        if re.search(rf"\b{temp}\b", t):
            return temp
    return "other"


# phase role → (status roles that belong there, task role the phase expects)
PHASE_RULES = {
    "new_lead": ({"new_lead"}, "call new lead"),
    "no_contact": ({"unqualified"}, "no contact new lead"),
    "nurture": ({"unqualified"}, "nurture new lead"),
    "cold": ({"cold"}, "cold follow up"),
    "warm": ({"warm"}, "warm follow up"),
    "hot": ({"hot"}, "hot follow up"),
    "needs_review": ({"unqualified", "cold", "warm", "hot"}, "send back to lm"),
    "handoff": ({"cold", "warm", "hot"}, None),
}
LM_TASKS = {rule[1] for rule in PHASE_RULES.values() if rule[1]}
TEMP_ORDER = {"hot": 0, "warm": 1, "cold": 2}


class Resolver:
    """Every mapping comes from the live account, plus optional overrides in config.json."""

    def __init__(self, statuses: list[dict], presets: list[dict], cfg: dict):
        overrides = {norm(k): v for k, v in (cfg.get("status_roles") or {}).items()}
        self.status_role_by_norm: dict[str, str] = {}
        for s in statuses:
            n = norm(s.get("title"))
            role = overrides.get(n) or _STATUS_ROLES.get(n)
            if role:
                self.status_role_by_norm[n] = role
        for n, role in overrides.items():
            self.status_role_by_norm.setdefault(n, role)
        self.lead_status_titles = [
            s["title"] for s in statuses
            if self.status_role_by_norm.get(norm(s.get("title"))) in LEAD_STATUS_ROLES
        ]
        self.phase_overrides = {norm(k): v for k, v in (cfg.get("phase_roles") or {}).items()}
        task_overrides = {norm(k): v for k, v in (cfg.get("task_roles") or {}).items()}
        self.preset_titles = {norm(p.get("title")) for p in presets}
        # task role (canonical name) → the account's normalized preset title
        self.task_title_for_role = {role: role for role in LM_TASKS}
        for title, role in task_overrides.items():
            expected = PHASE_RULES.get(role, (None, None))[1]
            if expected:
                self.task_title_for_role[expected] = title

    def status_role(self, title: Any) -> str | None:
        n = norm(title)
        return self.status_role_by_norm.get(n) or _STATUS_ROLES.get(n)

    def phase_role(self, title: str) -> str:
        return self.phase_overrides.get(norm(title)) or phase_role(title)

    def expected_task(self, prole: str) -> str | None:
        task = PHASE_RULES.get(prole, (None, None))[1]
        return self.task_title_for_role.get(task, task) if task else None

    def is_lm_task(self, title: Any) -> bool:
        n = norm(title)
        return n in set(self.task_title_for_role.values())

    def is_custom_task(self, title: Any) -> bool:
        return norm(title) not in self.preset_titles


# ── DataSift pulls ────────────────────────────────────────────────────────────

class Puller:
    def __init__(self) -> None:
        self.account = Account(throttle=Throttle(min_ms=300, max_ms=380))
        self.calls = Counter()
        self.errors: list[str] = []

    def get(self, path: str, *, params: dict | None = None, body: dict | None = None) -> dict:
        for attempt in range(MAX_RETRIES):
            try:
                if body is not None:
                    return self.account.request(
                        "/api/internal/" + path, method="POST", body=body, method_override="GET"
                    )
                return self.account.request("/api/internal/" + path, params=params)
            except CRMError as e:
                if "HTTP 429" in str(e) and attempt < MAX_RETRIES - 1:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                raise
            finally:
                self.calls[path.split("/")[0]] += 1
        raise CRMError(f"gave up on {path}")

    def pages(self, path: str, params: dict | None = None, *, limit: int = 100, max_pages: int = 50) -> list[dict]:
        out: list[dict] = []
        for page in range(max_pages):
            resp = self.get(path, params={**(params or {}), "limit": limit, "offset": page * limit})
            rows = resp.get("results") or resp.get("data") or []
            out.extend(rows)
            if not rows or not resp.get("next") and len(out) >= int(resp.get("count") or len(out)):
                break
        return out

    def search_status(self, status_title: str) -> list[dict]:
        out: list[dict] = []
        for page in range(50):
            body = {
                "limit": 100,
                "offset": page * 100,
                "query": {"must": {"property_type": "clean", "property_status": status_title.lower()}},
            }
            resp = self.get("property/", body=body)
            rows = resp.get("results") or resp.get("data") or []
            out.extend(rows)
            if not rows or len(out) >= int(resp.get("count") or 0):
                break
        return out

    def safe(self, label: str, fn, default):
        try:
            return fn()
        except CRMError as e:
            self.errors.append(f"{label}: {str(e)[:160]}")
            return default


# ── time helpers ──────────────────────────────────────────────────────────────

def parse_ts(value: Any) -> datetime | None:
    """Log timestamps are 'YYYY-MM-DD HH:MM:SS' UTC; task dates are ISO UTC."""
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    if re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", s):
        s = s.replace(" ", "T") + "+00:00"
    s = re.sub(r"([+-]\d{2})(\d{2})$", r"\1:\2", s)
    try:
        dt = datetime.fromisoformat(s)
    except ValueError:
        return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def day_window(day: datetime, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime(day.year, day.month, day.day, tzinfo=tz)
    return start.astimezone(timezone.utc), (start + timedelta(days=1)).astimezone(timezone.utc)


def _person(user: Any) -> str:
    if isinstance(user, dict):
        name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
        return name or user.get("email") or "unknown"
    return str(user or "unknown")


def _address(prop: dict) -> str:
    a = prop.get("address") or {}
    street = a.get("street") or a.get("full_address") or "(no address)"
    city = a.get("city")
    return f"{street}, {city}" if city else street


# ── per-record facts from the activity log ───────────────────────────────────

def is_call_attempt(event: dict) -> bool:
    et = event.get("event_type")
    payload = event.get("payload") or {}
    if et == "owner.call.made":
        return ((payload.get("call") or {}).get("direction") or "outbound") == "outbound"
    if et == "property.predictivecall.attempts.increased":
        return True
    if et == "property.updated":
        change = (payload.get("property") or {}).get("predictivecall_attempts")
        if isinstance(change, list) and len(change) == 2:
            try:
                return int(change[1] or 0) > int(change[0] or 0)
            except (TypeError, ValueError):
                return False
    return False


def status_change(event: dict) -> tuple[str, str] | None:
    if event.get("event_type") != "property.status.updated":
        return None
    change = ((event.get("payload") or {}).get("property") or {}).get("status")
    if isinstance(change, list) and len(change) == 2:
        return str(change[0] or ""), str(change[1] or "")
    return None


def phase_entered(events: list[dict], column_uuid: str, fallback: datetime | None) -> datetime | None:
    for e in events:  # newest first
        payload = (e.get("payload") or {}).get("card") or {}
        col = payload.get("column")
        if e.get("event_type") == "card.moved" and isinstance(col, list) and len(col) == 2 and col[1] == column_uuid:
            return parse_ts(e.get("timestamp"))
        if e.get("event_type") == "card.created" and col == column_uuid:
            return parse_ts(e.get("timestamp"))
    return fallback


# ── diagnosis (SKILL.md section 4.4) ─────────────────────────────────────────

def diagnose(rec: dict, res: Resolver) -> tuple[str, str]:
    flags = set(rec["flags"])
    events = rec["events"]
    expected_label = rec["expected_task_label"] or "the phase's preset"
    last_status = next((e for e in events if e.get("event_type") == "property.status.updated"), None)
    last_move = next((e for e in events if e.get("event_type") == "card.moved"), None)
    called_ever = any(is_call_attempt(e) for e in events)

    if "TERMINAL_STATUS_ON_BOARD" in flags or rec["phase_role"] == "terminal":
        return "Terminal status or phase but the card is still on the board; the CLEAR sequence didn't finish", "Remove the card"
    if "ORPHAN_LEAD" in flags:
        return "Lead status but not on any board, so no sequence is working it", "Set status to New Lead so the sequence adds the card and task"
    if "STATUS_PHASE_MISMATCH" in flags:
        status_ts = parse_ts(last_status.get("timestamp")) if last_status else None
        move_ts = parse_ts(last_move.get("timestamp")) if last_move else None
        if status_ts and (not move_ts or status_ts > move_ts):
            return (
                f"Status was changed to {rec['status']} without moving the card",
                "Move the card to the phase that matches the status",
            )
        if move_ts and rec["phase_role"] == "new_lead" and (last_move.get("source") or "") != "sequence":
            return "Card was dragged back to New Lead; the old status and task stayed", "Set status to New Lead, then move to the right phase"
        return "Status and phase disagree", "Set status to New Lead, then move to the right phase"
    if "MISSING_TASK" in flags:
        last_done = next((e for e in events if e.get("event_type") == "task.completed"), None)
        last_created = next((e for e in events if e.get("event_type") == "task.created"), None)
        if last_done and (not last_created or parse_ts(last_done.get("timestamp")) >= parse_ts(last_created.get("timestamp"))):
            return "Task was completed and no new task was created; the [LOOP] sequence didn't fire", f"Add the {expected_label} task; check the [LOOP] sequence"
        card_created = next((e for e in events if e.get("event_type") == "card.created"), None)
        if card_created and (card_created.get("source") or "") != "sequence":
            return "Added to the board directly, so no sequence fired", f"Add the {expected_label} task and set the status"
        return "No open task", f"Add the {expected_label} task"
    if "WRONG_TASK" in flags:
        open_titles = ", ".join(t["title"] for t in rec["open_tasks"])
        matches_status = rec.get("task_matches_status")
        where = " (it matches the status, so the card is in the wrong phase)" if matches_status else ""
        return f"Open task is {open_titles}, the phase expects {expected_label}{where}", (
            "Move the card to the phase that matches the status" if matches_status else f"Replace it with {expected_label}"
        )
    if "DUPLICATE_TASKS" in flags:
        return f"{len(rec['open_tasks'])} open tasks", f"Keep {expected_label}, delete the rest"
    if "NEW_LEAD_NOT_CALLED" in flags:
        return ("Never called" if not called_ever else "Not called since it entered New Lead"), "Call it today"
    if "NEW_LEAD_CALLED_NOT_MOVED" in flags:
        return "Dialed but the card never left New Lead", "Move it to No Contact or the qualified phase"
    if "STALE_NO_CONTACT" in flags:
        return f"In No Contact {rec['days_in_phase']} days", "Move it to Nurture"
    if "STALE_HOT" in flags:
        return f"Hot for {rec['days_in_phase']} days with no handoff", "Demote it or send it to Acquisitions"
    if "NEEDS_REVIEW_WAITING" in flags:
        return "Send Back to LM task is overdue", "Re-qualify it today"
    if "ON_BOTH_BOARDS" in flags:
        return "On Lead Management and Acquisitions at once", "Remove the Lead Management card"
    if "NO_ASSIGNEE" in flags:
        return "No assignee on the property", "Assign it to the lead manager"
    if "TASK_ASSIGNEE_MISMATCH" in flags:
        return "Task is assigned to someone other than the property owner", "Reassign the task to the property assignee"
    if "NO_PRIMARY_NUMBER" in flags:
        return "No phone marked correct and primary", "Mark the right number correct and primary"
    if "CUSTOM_TASK" in flags:
        return "Open task isn't a preset", f"Replace it with {expected_label}"
    if "OVERDUE_TASK" in flags:
        return "Open task is overdue", "Work it or reschedule it"
    if "QUALIFIED_NO_NOTES" in flags:
        return "Qualified lead with no message-board notes", "Add the intake notes"
    return "", ""


# ── the run ───────────────────────────────────────────────────────────────────

FLAG_TEXT = {
    "STATUS_PHASE_MISMATCH": "status doesn't match phase",
    "UNMAPPED_STATUS": "status isn't mapped to a bucket",
    "TERMINAL_STATUS_ON_BOARD": "terminal status still on the board",
    "MISSING_TASK": "missing a task",
    "DUPLICATE_TASKS": "2+ open tasks",
    "WRONG_TASK": "wrong task for the phase",
    "CUSTOM_TASK": "custom (non-preset) task",
    "OVERDUE_TASK": "task overdue",
    "NEW_LEAD_NOT_CALLED": "new lead not called",
    "NEW_LEAD_CALLED_NOT_MOVED": "new lead called but not moved",
    "NO_ASSIGNEE": "no assignee",
    "TASK_ASSIGNEE_MISMATCH": "task assignee isn't the property assignee",
    "ASSIGNEE_NOT_LEAD_MANAGER": "assignee isn't a lead manager",
    "ORPHAN_LEAD": "lead status, on no board",
    "ON_BOTH_BOARDS": "on Lead Management and Acquisitions",
    "STALE_NO_CONTACT": "stale in No Contact",
    "STALE_HOT": "stale in Hot",
    "NEEDS_REVIEW_WAITING": "Needs Review task overdue",
    "NO_PRIMARY_NUMBER": "no primary number",
    "QUALIFIED_NO_NOTES": "qualified with no notes",
    "TASK_COMPLETED_NO_CALL": "task completed with no call",
}
FIX_FIRST_ORDER = [
    "NEW_LEAD_NOT_CALLED", "MISSING_TASK", "ORPHAN_LEAD", "STATUS_PHASE_MISMATCH",
    "WRONG_TASK", "TASK_COMPLETED_NO_CALL",
]


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _find_board(boards: list[dict], wanted: str, keyword: str) -> dict | None:
    wanted_n = norm(wanted)
    return next((b for b in boards if norm(b.get("title")) == wanted_n), None) or next(
        (b for b in boards if keyword in norm(b.get("title"))), None
    )


def run_report(*, now: datetime | None = None, previous: dict | None = None, config: dict | None = None) -> dict:
    """Pull, analyze and render. `previous` is the `state` dict from the last run (day-over-day)."""
    cfg = config if config is not None else load_config()
    tz = ZoneInfo(cfg.get("timezone") or "America/New_York")
    th = {"no_contact_max_days": 5, "hot_max_days": 30, "no_contact_queue_warning": 30, **(cfg.get("thresholds") or {})}
    names = cfg.get("boards") or {}
    started = time.monotonic()
    now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    local_now = now.astimezone(tz)
    p = Puller()

    # windows: previous full day ET; on Monday also Saturday
    yesterday = local_now - timedelta(days=1)
    win_start, win_end = day_window(yesterday, tz)
    saturday = (local_now - timedelta(days=2)) if local_now.weekday() == 0 else None

    # reference data
    boards = p.pages("siftline/board/")
    lm = _find_board(boards, names.get("lead_management", "Lead Management"), "lead management")
    acq = _find_board(boards, names.get("acquisitions", "Acquisitions"), "acquisition")
    if not lm:
        raise CRMError("No Lead Management board found in this DataSift account")
    statuses = p.pages("status/")
    presets = p.pages("task-preset/")
    res = Resolver(statuses, presets, cfg)
    lm_cols = p.pages(f"siftline/board/{lm['uuid']}/column/")

    # every card on every board: who is where
    on_board: dict[str, set[str]] = defaultdict(set)
    lm_cards: list[tuple[dict, dict]] = []
    for board in boards:
        cols = lm_cols if board["uuid"] == lm["uuid"] else p.pages(f"siftline/board/{board['uuid']}/column/")
        for col in cols:
            for card in p.pages(f"siftline/board/column/{col['uuid']}/card/"):
                prop = card.get("prop") or {}
                if not prop.get("uuid"):
                    continue
                on_board[prop["uuid"]].add(board["uuid"])
                if board["uuid"] == lm["uuid"]:
                    lm_cards.append((card, col))

    # lead-status records not on Lead Management
    orphans: list[dict] = []
    acq_with_lead_status = 0
    seen: set[str] = set()
    for title in res.lead_status_titles:
        for prop in p.safe(f"status search {title}", lambda t=title: p.search_status(t), []):
            uid = prop.get("uuid")
            if not uid or uid in seen:
                continue
            seen.add(uid)
            boards_on = on_board.get(uid, set())
            if lm["uuid"] in boards_on:
                continue
            if acq and acq["uuid"] in boards_on:
                acq_with_lead_status += 1
            elif not boards_on:
                orphans.append(prop)

    # per-record detail
    cutoff = now - timedelta(days=LOOKBACK_DAYS)

    def detail(uid: str, qualified: bool) -> dict:
        rec = p.safe(f"record {uid}", lambda: p.get(f"property/{uid}/"), {})
        tasks = p.safe(f"tasks {uid}", lambda: p.pages("task/", {"property": uid, "ordering": "-created"}, max_pages=3), [])
        events: list[dict] = []
        for page in range(5):
            resp = p.safe(f"logs {uid}", lambda pg=page: p.get(f"property/{uid}/logs/", params={"limit": 100, "offset": pg * 100}), {})
            rows = resp.get("results") or resp.get("data") or []
            events.extend(rows)
            oldest = parse_ts(rows[-1].get("timestamp")) if rows else None
            if not rows or (oldest and oldest < cutoff) or len(events) >= int(resp.get("count") or 0):
                break
        notes = None
        if qualified:
            msg = p.safe(f"messages {uid}", lambda: p.get(f"property/{uid}/message/", params={"limit": 1, "offset": 0}), {})
            notes = int(msg.get("count") or len(msg.get("results") or []))
        return {"record": rec, "tasks": tasks, "events": events, "notes": notes}

    scope: list[dict] = []
    for card, col in lm_cards:
        prop = card["prop"]
        scope.append({
            "uuid": prop["uuid"], "address": _address(prop), "status": prop.get("status") or "",
            "phase": col.get("title") or "", "phase_uuid": col["uuid"], "phase_role": res.phase_role(col.get("title")),
            "assignee": prop.get("assigned_to"), "card_created": parse_ts(card.get("created")), "orphan": False,
        })
    for prop in orphans:
        scope.append({
            "uuid": prop["uuid"], "address": _address(prop), "status": prop.get("status") or "",
            "phase": "(no board)", "phase_uuid": None, "phase_role": "none",
            "assignee": prop.get("assigned_to"), "card_created": None, "orphan": True,
        })
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        details = list(pool.map(
            lambda r: detail(r["uuid"], res.status_role(r["status"]) in ("cold", "warm", "hot")), scope
        ))

    # ── analyze ──
    lead_managers = set(cfg.get("lead_manager_user_ids") or [])
    records: list[dict] = []
    for base, d in zip(scope, details, strict=True):
        rec = {**base, "events": d["events"], "notes": d["notes"]}
        srole = res.status_role(base["status"])
        prole = base["phase_role"]
        rec["status_role"] = srole
        if prole == "needs_review":
            rec["bucket"] = "Needs Review"
        elif srole == "new_lead":
            rec["bucket"] = "New Lead"
        elif srole == "unqualified":
            rec["bucket"] = "Unqualified"
        elif srole in ("cold", "warm", "hot"):
            rec["bucket"] = "Qualified"
        elif srole == "terminal":
            rec["bucket"] = "Terminal"
        else:
            rec["bucket"] = "Unmapped"
        expected = res.expected_task(prole)
        rec["expected_task"] = expected
        rec["expected_task_label"] = next(
            (p_["title"] for p_ in presets if norm(p_.get("title")) == expected), expected.title() if expected else None
        )
        all_tasks = [t for t in d["tasks"] if (t.get("event_type") or "task") == "task"]
        rec["open_tasks"] = [t for t in all_tasks if not t.get("completed")]
        rec["all_tasks"] = all_tasks
        owner = (d["record"].get("owner") or {}) if d["record"] else {}
        primary = owner.get("primary_phone")
        rec["primary_ok"] = bool(primary) and any(
            ph.get("number") == primary and str(ph.get("status") or "").upper() == "CORRECT" for ph in owner.get("phones") or []
        )
        assignee = base["assignee"] or (d["record"] or {}).get("assigned_to")
        assignee_uuid = assignee.get("uuid") if isinstance(assignee, dict) else assignee
        rec["assignee_uuid"] = assignee_uuid
        rec["assignee_name"] = _person(assignee) if isinstance(assignee, dict) else ("" if not assignee else str(assignee))
        entered = phase_entered(d["events"], base["phase_uuid"], base["card_created"]) if base["phase_uuid"] else None
        rec["days_in_phase"] = (now - entered).days if entered else None
        rec["entered_phase"] = entered

        flags: list[str] = []
        boards_on = on_board.get(base["uuid"], set())
        if base["orphan"]:
            flags.append("ORPHAN_LEAD")
        if not base["orphan"]:
            # S
            if srole is None:
                flags.append("UNMAPPED_STATUS")
            if srole == "terminal" or prole == "terminal":
                flags.append("TERMINAL_STATUS_ON_BOARD")
            elif prole in PHASE_RULES and srole not in PHASE_RULES[prole][0]:
                flags.append("STATUS_PHASE_MISMATCH")
            # T
            open_tasks = rec["open_tasks"]
            if prole not in ("terminal", "handoff"):
                if not open_tasks:
                    flags.append("MISSING_TASK")
                elif len(open_tasks) > 1:
                    flags.append("DUPLICATE_TASKS")
                elif expected and norm(open_tasks[0].get("title")) != expected:
                    flags.append("WRONG_TASK")
                    status_phase = next((pr for pr, rule in PHASE_RULES.items() if srole in rule[0] and pr not in ("needs_review", "handoff")), None)
                    rec["task_matches_status"] = norm(open_tasks[0].get("title")) == res.expected_task(status_phase) if status_phase else False
            if any(res.is_custom_task(t.get("title")) for t in open_tasks):
                flags.append("CUSTOM_TASK")
            overdue = [t for t in open_tasks if (parse_ts(t.get("due_date")) or now) < now]
            if overdue:
                flags.append("OVERDUE_TASK")
            if rec["bucket"] == "New Lead":
                call_task_overdue = any(norm(t.get("title")) == res.expected_task("new_lead") for t in overdue)
                if call_task_overdue:
                    called = any(
                        is_call_attempt(e) and (not entered or (parse_ts(e.get("timestamp")) or now) >= entered)
                        for e in d["events"]
                    )
                    flags.append("NEW_LEAD_CALLED_NOT_MOVED" if called else "NEW_LEAD_NOT_CALLED")
            # B
            if acq and acq["uuid"] in boards_on and lm["uuid"] in boards_on:
                flags.append("ON_BOTH_BOARDS")
            if prole == "no_contact" and (rec["days_in_phase"] or 0) > th["no_contact_max_days"]:
                flags.append("STALE_NO_CONTACT")
            if prole == "hot" and (rec["days_in_phase"] or 0) > th["hot_max_days"]:
                flags.append("STALE_HOT")
            if prole == "needs_review" and overdue:
                flags.append("NEEDS_REVIEW_WAITING")
        # A
        if not assignee_uuid:
            flags.append("NO_ASSIGNEE")
        else:
            if any(
                (t.get("assigned_to_user") or {}).get("uuid") not in (None, assignee_uuid)
                for t in rec["open_tasks"]
            ):
                flags.append("TASK_ASSIGNEE_MISMATCH")
            if lead_managers and assignee_uuid not in lead_managers:
                flags.append("ASSIGNEE_NOT_LEAD_MANAGER")
        # M
        if not rec["primary_ok"]:
            flags.append("NO_PRIMARY_NUMBER")
        if srole in ("cold", "warm", "hot") and d["notes"] == 0:
            flags.append("QUALIFIED_NO_NOTES")
        rec["flags"] = flags
        records.append(rec)

    board_recs = [r for r in records if not r["orphan"]]
    lead_recs = [r for r in board_recs if r["phase_role"] != "terminal" and r["bucket"] != "Terminal"]
    lead_ids = {r["uuid"] for r in lead_recs}

    # ── Part B: the window ──
    def window_stats(start: datetime, end: datetime) -> dict:
        new_in, sources, reentries, called_same_day = 0, Counter(), 0, 0
        by_bucket = {b: {"tasks": 0, "called": 0, "followed": 0, "dials": 0} for b in ("New Lead", "Unqualified", "Qualified")}
        followed_total: set[str] = set()
        no_call: list[dict] = []
        closed_no_call: list[dict] = []
        any_call_data = False
        tasks_done = 0
        due_by_bucket, done_by_bucket = Counter(), Counter()
        for r in records:
            in_win = [e for e in r["events"] if (ts := parse_ts(e.get("timestamp"))) and start <= ts < end]
            calls = [e for e in in_win if is_call_attempt(e)]
            any_call_data = any_call_data or bool(calls)
            call_days = {parse_ts(e["timestamp"]).astimezone(tz).date() for e in calls}
            # status at the start of the window
            status_at_start = r["status"]
            after = [e for e in r["events"] if (ts := parse_ts(e.get("timestamp"))) and ts >= start and status_change(e)]
            if after:
                status_at_start = status_change(after[-1])[0]
            srole = res.status_role(status_at_start)
            bucket = {"new_lead": "New Lead", "unqualified": "Unqualified", "cold": "Qualified", "warm": "Qualified", "hot": "Qualified"}.get(srole)
            for e in in_win:
                change = status_change(e)
                if change and res.status_role(change[1]) == "new_lead":
                    new_in += 1
                    sources[e.get("source") or "unknown"] += 1
                    if res.status_role(change[0]) == "terminal":
                        reentries += 1
                    if parse_ts(e["timestamp"]).astimezone(tz).date() in call_days:
                        called_same_day += 1
            completed = [e for e in in_win if e.get("event_type") == "task.completed"
                         and ((e.get("payload") or {}).get("task") or {}).get("event_type", "task") == "task"]
            tasks_done += len(completed)
            if bucket:
                if completed:
                    by_bucket[bucket]["tasks"] += len(completed)
                if calls:
                    by_bucket[bucket]["called"] += 1
                    by_bucket[bucket]["dials"] += len(calls)
                if completed or calls:
                    by_bucket[bucket]["followed"] += 1
                    followed_total.add(r["uuid"])
            closed = any(
                e.get("event_type") == "card.moved"
                and res.phase_role(((e.get("payload") or {}).get("extra_info") or {}).get("card", {}).get("column", ["", ""])[-1]) in ("terminal", "handoff")
                for e in in_win
            ) and any(e.get("event_type") == "property.message.added" for e in in_win)
            for e in completed:
                title = ((e.get("payload") or {}).get("task") or {}).get("title")
                if not res.is_lm_task(title):
                    continue
                day = parse_ts(e["timestamp"]).astimezone(tz).date()
                if day in call_days:
                    continue
                item = {
                    "uuid": r["uuid"], "address": r["address"], "task": title,
                    "by": _person(e.get("author_extra_info")) if e.get("author_extra_info") else (e.get("author") or "unknown"),
                    "at": parse_ts(e["timestamp"]).astimezone(tz).strftime("%I:%M %p").lstrip("0"),
                }
                (closed_no_call if closed else no_call).append(item)
            for t in r["all_tasks"]:
                due = parse_ts(t.get("due_date"))
                if bucket and due and start <= due < end:
                    due_by_bucket[bucket] += 1
                    if t.get("completed"):
                        done_by_bucket[bucket] += 1
        return {
            "new_in": new_in, "sources": dict(sources), "reentries": reentries, "called_same_day": called_same_day,
            "by_bucket": by_bucket, "followed_total": len(followed_total), "tasks_done": tasks_done,
            "no_call": no_call if any_call_data else [], "closed_no_call": closed_no_call,
            "no_call_data": not any_call_data and tasks_done > 0,
            "due": sum(due_by_bucket.values()), "due_done": sum(done_by_bucket.values()),
        }

    win = window_stats(win_start, win_end)
    sat = window_stats(*day_window(saturday, tz)) if saturday else None

    # mark TASK_COMPLETED_NO_CALL on the records
    no_call_ids = {x["uuid"] for x in win["no_call"]}
    for r in records:
        if r["uuid"] in no_call_ids and "TASK_COMPLETED_NO_CALL" not in r["flags"]:
            r["flags"].append("TASK_COMPLETED_NO_CALL")

    # diagnosis for every record with an S, T or B flag (and the rest that get listed)
    for r in records:
        r["diagnosis"], r["fix"] = diagnose(r, res) if r["flags"] else ("", "")

    # ── counts ──
    buckets = Counter(r["bucket"] for r in lead_recs)
    by_phase = Counter(r["phase_role"] for r in lead_recs)
    qualified = Counter(r["status_role"] for r in lead_recs if r["bucket"] == "Qualified")
    flag_count = lambda f: sum(1 for r in records if f in r["flags"])  # noqa: E731
    qa = {f: flag_count(f) for f in FLAG_TEXT}
    unq_total = by_phase["no_contact"] + by_phase["nurture"]
    mix_base = buckets["New Lead"] + unq_total
    no_contact_share = by_phase["no_contact"] / mix_base if mix_base else 0.0

    metrics = {
        "total_leads": len(lead_recs),
        "buckets": dict(buckets),
        "unqualified": {"no_contact": by_phase["no_contact"], "nurture": by_phase["nurture"]},
        "qualified": {k: qualified[k] for k in ("cold", "warm", "hot")},
        "acquisitions_with_lead_status": acq_with_lead_status,
        "terminal_on_board": sum(1 for r in board_recs if r["uuid"] not in lead_ids),
        "orphans": len(orphans),
        "no_contact_share": round(no_contact_share, 3),
        "qa": qa,
        "window": win,
        "saturday": sat,
    }
    state = {"total": len(lead_recs), "missing_task": qa["MISSING_TASK"], "no_contact": by_phase["no_contact"], "date": local_now.date().isoformat()}

    # ── fix first ──
    def fix_rank(r: dict) -> tuple:
        group = next((i for i, f in enumerate(FIX_FIRST_ORDER) if f in r["flags"]), len(FIX_FIRST_ORDER))
        return group, TEMP_ORDER.get(r["status_role"] or "", 3), r["address"]

    serious = [r for r in records if any(f in r["flags"] for f in FIX_FIRST_ORDER)]
    serious_ids = {r["uuid"] for r in serious}
    minor = {"OVERDUE_TASK", "QUALIFIED_NO_NOTES", "NO_PRIMARY_NUMBER", "NO_ASSIGNEE"}
    others = [r for r in records if r["flags"] and r["uuid"] not in serious_ids and set(r["flags"]) - minor]
    fix_first = sorted(serious, key=fix_rank)[:5] or sorted(others, key=fix_rank)[:5]

    # ── callouts ──
    callouts = []
    if qa["NEW_LEAD_NOT_CALLED"]:
        callouts.append(f"{qa['NEW_LEAD_NOT_CALLED']} new lead(s) not called")
    if qa["MISSING_TASK"]:
        callouts.append(f"{qa['MISSING_TASK']} lead(s) missing a task")
    if by_phase["no_contact"] >= th["no_contact_queue_warning"] or no_contact_share > 0.30:
        callouts.append(f"No Contact queue at {by_phase['no_contact']} ({no_contact_share:.0%} of New + Unqualified)")
    if win["no_call"]:
        callouts.append(f"{len(win['no_call'])} task(s) completed with no call")

    flagged = [r for r in records if r["flags"]]
    dashboard = render(cfg, local_now, yesterday, metrics, previous, fix_first, callouts, th, sat, res, flagged)
    duration = round(time.monotonic() - started, 1)
    return {
        "ok": True,
        "account": cfg.get("account_name") or "",
        "run_at": local_now.strftime("%Y-%m-%d %H:%M %Z"),
        "window": yesterday.strftime("%Y-%m-%d"),
        "dashboard": dashboard,
        "flagged_records": len(flagged),
        "callouts": callouts,
        "mention": bool(callouts),
        "metrics": metrics,
        "fix_first": [
            {"address": r["address"], "flags": r["flags"], "diagnosis": r["diagnosis"], "fix": r["fix"],
             "status": r["status"], "phase": r["phase"]} for r in fix_first
        ],
        "flag_patterns": _patterns(records),
        "state": state,
        "api_calls": sum(p.calls.values()),
        "api_errors": p.errors[:20],
        "seconds": duration,
    }


def _patterns(records: list[dict]) -> dict:
    """Which diagnoses repeat, and who the open tasks sit with: the raw material for Roma's summary."""
    diag = Counter(r["diagnosis"] for r in records if r["diagnosis"])
    assignees = Counter(r["assignee_name"] or "(unassigned)" for r in records if r["flags"])
    return {"top_diagnoses": diag.most_common(6), "flagged_by_assignee": assignees.most_common(6)}


def _n(v: Any) -> str:
    return "n/a" if v is None else str(v)


def render(cfg, local_now, yesterday, m, previous, fix_first, callouts, th, sat, res, flagged=None) -> str:
    q, w = m["qa"], m["window"]
    delta = ""
    if previous and previous.get("total") is not None:
        diff = m["total_leads"] - int(previous["total"])
        delta = f"  ({'+' if diff >= 0 else ''}{diff} vs yesterday)"
    account = cfg.get("account_name") or "DataSift"
    lines = []
    if callouts:
        mention = (cfg.get("discord") or {}).get("mention_user_id")
        lines.append((f"<@{mention}> " if mention else "") + "⚠️ " + "; ".join(callouts))
        lines.append("")
    lines += [
        f"**Lead Management | {account} | {local_now.strftime('%A, %b')} {local_now.day}**",
        "",
        f"**LEADS ON THE BOARD: {m['total_leads']}**{delta}",
        f"- New Lead: {m['buckets'].get('New Lead', 0)}",
        f"- Unqualified: {m['buckets'].get('Unqualified', 0)}  (No Contact {m['unqualified']['no_contact']} · Nurture {m['unqualified']['nurture']})",
        f"- Qualified: {m['buckets'].get('Qualified', 0)}  (Cold {m['qualified']['cold']} · Warm {m['qualified']['warm']} · Hot {m['qualified']['hot']})",
        f"- Needs Review: {m['buckets'].get('Needs Review', 0)}",
    ]
    if m["buckets"].get("Unmapped"):
        lines.append(f"- Unmapped status: {m['buckets']['Unmapped']}")
    lines.append(f"Also on Acquisitions with a lead status: {m['acquisitions_with_lead_status']}")
    src = " · ".join(f"{k} {v}" for k, v in sorted(w["sources"].items(), key=lambda kv: -kv[1])) or "none"
    bb = w["by_bucket"]
    lines += [
        "",
        f"**YESTERDAY ({yesterday.strftime('%a %b')} {yesterday.day})**",
        f"- New leads in: {w['new_in']}  ({src}) · called same day: {w['called_same_day']}/{w['new_in']}"
        + (f" · re-entries {w['reentries']}" if w["reentries"] else ""),
        f"- Leads followed up: {w['followed_total']}",
        f"  - New Lead: {bb['New Lead']['tasks']} tasks · {bb['New Lead']['called']} called",
        f"  - Unqualified: {bb['Unqualified']['tasks']} tasks · {bb['Unqualified']['called']} called",
        f"  - Qualified: {bb['Qualified']['tasks']} tasks · {bb['Qualified']['called']} called",
        f"- Tasks due {w['due']} · completed {w['due_done']}",
    ]
    if w["no_call_data"]:
        lines.append("- No call data in DataSift yesterday. Either the dialer isn't connected or calls aren't being logged. I can't verify follow-up.")
    else:
        by_user = Counter(x["by"] for x in w["no_call"])
        who = " · ".join(f"{k} {v}" for k, v in by_user.most_common())
        lines.append(f"- Tasks completed with NO call: {len(w['no_call'])}" + (f"  ({who})" if who else ""))
    if sat:
        lines.append(f"- Saturday: new leads {sat['new_in']} · followed up {sat['followed_total']} · tasks completed {sat['tasks_done']}")

    qa_lines = [
        ("Missing a task", q["MISSING_TASK"]),
        ("Wrong task for status/phase", q["WRONG_TASK"]),
        ("Status doesn't match phase", q["STATUS_PHASE_MISMATCH"]),
        ("Terminal status still on the board", q["TERMINAL_STATUS_ON_BOARD"]),
        ("2+ tasks", q["DUPLICATE_TASKS"]),
        ("Custom (non-preset) tasks", q["CUSTOM_TASK"]),
        ("Orphan leads (no board)", q["ORPHAN_LEAD"]),
        ("No assignee", q["NO_ASSIGNEE"]),
        ("Task assigned to someone else", q["TASK_ASSIGNEE_MISMATCH"]),
        ("No primary number", q["NO_PRIMARY_NUMBER"]),
        ("Qualified with no notes", q["QUALIFIED_NO_NOTES"]),
        ("Overdue tasks", q["OVERDUE_TASK"]),
        ("New leads not called", q["NEW_LEAD_NOT_CALLED"]),
        ("New leads called, not moved", q["NEW_LEAD_CALLED_NOT_MOVED"]),
        ("On both boards", q["ON_BOTH_BOARDS"]),
        ("Needs Review waiting", q["NEEDS_REVIEW_WAITING"]),
    ]
    shown = [f"- {label}: {n}" for label, n in qa_lines if n]
    stale = []
    if q["STALE_NO_CONTACT"]:
        stale.append(f"No Contact >{th['no_contact_max_days']}d {q['STALE_NO_CONTACT']}")
    if q["STALE_HOT"]:
        stale.append(f"Hot >{th['hot_max_days']}d {q['STALE_HOT']}")
    if stale:
        shown.append("- Stale: " + " · ".join(stale))
    lines.append("")
    if shown:
        lines += ["**QA (STAB'M)**", *shown]
    else:
        lines.append("QA: clean. Every lead has the right task.")
    if fix_first:
        lines += ["", "**FIX FIRST**"]
        for i, r in enumerate(fix_first, 1):
            flag = next((f for f in FIX_FIRST_ORDER if f in r["flags"]), r["flags"][0])
            diag = f" {r['diagnosis']}." if r["diagnosis"] else ""
            fix = f" Fix: {r['fix']}" if r["fix"] else ""
            lines.append(f"{i}. {r['address']}: {FLAG_TEXT[flag]}.{diag}{fix}")
    flagged = flagged or []
    if flagged:
        lines += ["", "**NEEDS ATTENTION**"]
        grouped: dict[str, list[dict]] = defaultdict(list)
        order = FIX_FIRST_ORDER + [
            "NEW_LEAD_CALLED_NOT_MOVED", "STALE_HOT", "STALE_NO_CONTACT", "NEEDS_REVIEW_WAITING",
            "NO_ASSIGNEE", "TASK_ASSIGNEE_MISMATCH", "NO_PRIMARY_NUMBER", "CUSTOM_TASK",
            "DUPLICATE_TASKS", "UNMAPPED_STATUS", "TERMINAL_STATUS_ON_BOARD", "ON_BOTH_BOARDS",
            "OVERDUE_TASK", "QUALIFIED_NO_NOTES", "ASSIGNEE_NOT_LEAD_MANAGER",
        ]
        order += [f for f in FLAG_TEXT if f not in order]
        for rec in sorted(flagged, key=lambda r: (next((i for i, f in enumerate(order) if f in r["flags"]), 99), r["address"])):
            primary = next((f for f in order if f in rec["flags"]), rec["flags"][0])
            grouped[primary].append(rec)
        for flag in order:
            rows = grouped.get(flag) or []
            if not rows:
                continue
            lines.append(f"{FLAG_TEXT[flag]} ({len(rows)})")
            for rec in rows:
                extra = [FLAG_TEXT[f] for f in rec["flags"] if f != flag and f in FLAG_TEXT]
                also = f" Also: {', '.join(extra)}." if extra else ""
                task = ", ".join(t.get("title") or "" for t in rec.get("open_tasks") or []) or "no open task"
                diag = f" {rec['diagnosis']}." if rec.get("diagnosis") else ""
                fix = f" Fix: {rec['fix']}." if rec.get("fix") else ""
                status = "New Lead" if str(rec.get("status") or "") == "new_lead" else rec["status"]
                lines.append(f"- {rec['address']}: {status} · {rec['phase']} · {task}.{diag}{fix}{also}")
            lines.append("")
        if lines[-1] == "":
            lines.pop()
    return "\n".join(lines)


def failure_message(reason: str, local_date: str) -> str:
    return (
        f"Lead Management KPI and QA didn't run today ({local_date}).\n"
        f"Reason: {reason}.\n"
        "No numbers reported, so nothing here is a guess. I'll try again at the next scheduled run."
    )


def run_safely(*, previous: dict | None = None, config: dict | None = None) -> dict:
    """run_report(), but auth/API failures become the SKILL.md section 8.4 failure message."""
    cfg = config if config is not None else load_config()
    today = datetime.now(ZoneInfo(cfg.get("timezone") or "America/New_York")).strftime("%Y-%m-%d")
    try:
        return run_report(previous=previous, config=cfg)
    except DataSiftAuthError as e:
        return {"ok": False, "exit_code": 2, "dashboard": failure_message(f"DataSift auth: {e}", today), "error": str(e)}
    except CRMError as e:
        return {"ok": False, "exit_code": 1, "dashboard": failure_message(f"API error: {str(e)[:200]}", today), "error": str(e)}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Read-only Lead Management KPI + QA report.")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()
    result = run_safely()
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(result["dashboard"])
        if result.get("ok"):
            print(f"\n[{result['api_calls']} API calls, {result['seconds']}s, {result['flagged_records']} flagged]", file=sys.stderr)
    return 0 if result.get("ok") else int(result.get("exit_code") or 1)


if __name__ == "__main__":
    raise SystemExit(main())
