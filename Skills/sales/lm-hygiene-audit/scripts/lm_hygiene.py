"""
Board hygiene audit. Read-only.

Checks every card on the Lead Management or Acquisitions board against the
DataSift default build: status, task, assignee, board, primary number.
Names resolve from the live account. config.json only holds the board, timezone,
and optional name overrides.

Usage:
  python lm_hygiene.py           # print the report
  python lm_hygiene.py --json    # full result as JSON

Exit codes: 0 ran, 1 API error, 2 auth problem.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone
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


def norm(text: Any) -> str:
    s = str(text or "").lower().replace("_", " ").replace("-", " ")
    s = re.sub(r"\([^)]*\)", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def load_config(path: Path = CONFIG_PATH) -> dict:
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def _address(prop: dict) -> str:
    a = prop.get("address") or {}
    if isinstance(a, str):
        return a or "(no address)"
    street = a.get("street") or a.get("full_address") or "(no address)"
    city = a.get("city")
    return f"{street}, {city}" if city else street


def _person(user: Any) -> str:
    if isinstance(user, dict):
        name = " ".join(p for p in (user.get("first_name"), user.get("last_name")) if p)
        return name or user.get("email") or ""
    return str(user or "")


# Default-build roles. Live titles are matched after norm().
_STATUS_ROLES = {
    "new lead": "new_lead",
    "no contact new lead": "unqualified",
    "no contact": "unqualified",
    "nurture new lead": "unqualified",
    "cold": "cold",
    "cold lead": "cold",
    "warm": "warm",
    "warm lead": "warm",
    "hot": "hot",
    "hot lead": "hot",
    "ghosting": "terminal",
    "ghosting lead": "terminal",
    "not interested": "terminal",
    "not interested anymore": "terminal",
    "lost deal": "terminal",
    "dead lead": "terminal",
    "dead": "terminal",
    "under contract": "under_contract",
    "closed": "closed",
    "fell through": "fell_through",
    "listed": "listed",
    "sold": "sold",
    "follow up": "legacy",
    "make offer": "legacy",
    "underwrite": "legacy",
}
LEAD_STATUS_ROLES = ("new_lead", "unqualified", "cold", "warm", "hot")
TEMP_ROLES = {"cold", "warm", "hot"}
OFF_PIPELINE = {"under_contract", "closed", "fell_through", "listed", "sold", "legacy"}

LM_PHASE_RULES = {
    "new_lead": ({"new_lead"}, "call new lead"),
    "no_contact": ({"unqualified"}, "no contact new lead"),
    "nurture": ({"unqualified"}, "nurture new lead"),
    "cold": ({"cold"}, "cold follow up"),
    "warm": ({"warm"}, "warm follow up"),
    "hot": ({"hot"}, "hot follow up"),
    "needs_review": ({"unqualified", "cold", "warm", "hot"}, "send back to lm"),
    "handoff": ({"cold", "warm", "hot"}, None),
    "terminal": (set(), None),
}
ACQ_PHASE_RULES = {
    "make_offer": (TEMP_ROLES, "make offer"),
    "no_contact_offer": (TEMP_ROLES, "no contact make offer"),
    "offer_follow_up": (TEMP_ROLES, "offer follow up"),
    "offer_rejected": (TEMP_ROLES, "rejected offer follow up"),
    "offer_accepted": (TEMP_ROLES, "send contract"),
    "under_contract": ({"under_contract"}, "process contract"),
    "send_back": (TEMP_ROLES | {"unqualified"}, "send back to lm"),
    "terminal": (set(), None),
}

FLAG_TEXT = {
    "STATUS_PHASE_MISMATCH": "status doesn't match phase",
    "UNMAPPED_STATUS": "status isn't a default-build status",
    "UNMAPPED_PHASE": "phase isn't a default-build phase",
    "TERMINAL_STATUS_ON_BOARD": "closed-out status still on the board",
    "OFF_PIPELINE_ON_BOARD": "deal status that should not sit on this board",
    "MISSING_TASK": "missing a task",
    "DUPLICATE_TASKS": "2+ open tasks",
    "WRONG_TASK": "wrong task for the phase",
    "CUSTOM_TASK": "custom (non-preset) task",
    "OVERDUE_TASK": "task overdue",
    "NO_ASSIGNEE": "no assignee",
    "TASK_ASSIGNEE_MISMATCH": "task assignee isn't the property assignee",
    "ORPHAN_LEAD": "lead status, on no board",
    "ON_BOTH_BOARDS": "on Lead Management and Acquisitions",
    "NO_PRIMARY_NUMBER": "no primary correct number",
    "QUALIFIED_NO_NOTES": "qualified with no notes",
}
FIX_FIRST = [
    "MISSING_TASK",
    "ORPHAN_LEAD",
    "STATUS_PHASE_MISMATCH",
    "WRONG_TASK",
    "TERMINAL_STATUS_ON_BOARD",
    "OFF_PIPELINE_ON_BOARD",
    "DUPLICATE_TASKS",
    "ON_BOTH_BOARDS",
    "NO_ASSIGNEE",
    "TASK_ASSIGNEE_MISMATCH",
    "NO_PRIMARY_NUMBER",
    "CUSTOM_TASK",
    "UNMAPPED_STATUS",
    "UNMAPPED_PHASE",
    "OVERDUE_TASK",
    "QUALIFIED_NO_NOTES",
]
STATUS_LABEL = {
    "new_lead": "New Lead",
    "not_interested": "Not Interested",
    "lost_deal": "Lost Deal",
    "under_contract": "Under Contract",
    "closed": "Closed",
    "follow_up": "Follow Up",
    "listed": "Listed",
    "sold": "Sold",
}


def lm_phase_role(title: str) -> str:
    t = norm(title)
    if "no contact" in t:
        return "no_contact"
    if "nurture" in t:
        return "nurture"
    if "review" in t:
        return "needs_review"
    if any(k in t for k in ("acquisition", "send to", "make offer")):
        return "handoff"
    if any(k in t for k in ("not interested", "lost", "dead", "ghost")):
        return "terminal"
    if "new lead" in t:
        return "new_lead"
    for temp in ("cold", "warm", "hot"):
        if re.search(rf"\b{temp}\b", t):
            return temp
    return "other"


def acq_phase_role(title: str) -> str:
    t = norm(title)
    if "no contact" in t:
        return "no_contact_offer"
    if "pending" in t or "in person" in t:
        return "make_offer"
    if "follow" in t:
        return "offer_follow_up"
    if "reject" in t:
        return "offer_rejected"
    if "accept" in t:
        return "offer_accepted"
    if "under contract" in t:
        return "under_contract"
    if "send back" in t or "lead management" in t:
        return "send_back"
    if any(k in t for k in ("referred", "lost", "dead")):
        return "terminal"
    if "make offer" in t or "appointment" in t:
        return "make_offer"
    return "other"


class Resolver:
    def __init__(self, global_statuses: list[dict], presets: list[dict], cfg: dict, board_kind: str):
        overrides = {norm(k): v for k, v in (cfg.get("status_roles") or {}).items()}
        self.status_role_by_norm: dict[str, str] = dict(_STATUS_ROLES)
        for row in global_statuses:
            for title in row.get("statuses") or []:
                n = norm(title)
                if n in _STATUS_ROLES:
                    self.status_role_by_norm[n] = _STATUS_ROLES[n]
            n = norm(row.get("title"))
            if n in _STATUS_ROLES:
                self.status_role_by_norm.setdefault(n, _STATUS_ROLES[n])
        self.status_role_by_norm.update(overrides)
        self.phase_overrides = {norm(k): v for k, v in (cfg.get("phase_roles") or {}).items()}
        self.task_overrides = {norm(k): v for k, v in (cfg.get("task_roles") or {}).items()}
        self.preset_titles = {norm(p.get("title")): p.get("title") for p in presets}
        self.board_kind = board_kind
        self.rules = LM_PHASE_RULES if board_kind == "lead_management" else ACQ_PHASE_RULES

    def status_role(self, title: Any) -> str | None:
        return self.status_role_by_norm.get(norm(title))

    def phase_role(self, title: str) -> str:
        override = self.phase_overrides.get(norm(title))
        if override:
            return override
        return lm_phase_role(title) if self.board_kind == "lead_management" else acq_phase_role(title)

    def expected_task(self, prole: str) -> str | None:
        task = self.rules.get(prole, (None, None))[1]
        if not task:
            return None
        for title, role in self.task_overrides.items():
            if role == prole:
                return title
        return task

    def expected_task_label(self, prole: str) -> str | None:
        expected = self.expected_task(prole)
        if not expected:
            return None
        return self.preset_titles.get(expected) or expected.title()

    def expected_statuses(self, prole: str) -> set[str]:
        return set(self.rules.get(prole, (set(), None))[0])

    def is_custom_task(self, title: Any) -> bool:
        return norm(title) not in self.preset_titles

    def task_matches(self, title: Any, prole: str) -> bool:
        expected = self.expected_task(prole)
        return bool(expected) and norm(title) == expected


def _find_board(boards: list[dict], wanted: str, keyword: str) -> dict | None:
    wanted_n = norm(wanted)
    return next((b for b in boards if norm(b.get("title")) == wanted_n), None) or next(
        (b for b in boards if keyword in norm(b.get("title"))), None
    )


def _open_tasks(tasks: list[dict]) -> list[dict]:
    return [t for t in tasks if (t.get("event_type") or "task") == "task" and not t.get("completed")]


def _primary_ok(record: dict) -> bool:
    owner = record.get("owner") or {}
    primary = owner.get("primary_phone")
    if not primary:
        return False
    return any(
        ph.get("number") == primary and str(ph.get("status") or "").upper() == "CORRECT"
        for ph in owner.get("phones") or []
    )


def _assignee_id(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("uuid") or "")
    return str(value or "")


def status_label(title: Any) -> str:
    raw = str(title or "")
    return STATUS_LABEL.get(raw, raw.replace("_", " ").title() if raw.islower() or "_" in raw else raw)


def diagnose(rec: dict) -> tuple[str, str]:
    flags = set(rec["flags"])
    expected = rec.get("expected_task_label") or "the phase preset"
    status = status_label(rec["status"])
    if "MISSING_TASK" in flags:
        return "No open task", f"Add the {expected} task"
    if "ORPHAN_LEAD" in flags:
        return "Lead status, not on any board, so no sequence is working it", "Set status to New Lead so the sequence adds the card"
    if "STATUS_PHASE_MISMATCH" in flags:
        return f"Status is {status} but the card sits in {rec['phase']}", "Move the card to the phase that matches the status"
    if "WRONG_TASK" in flags:
        open_titles = ", ".join(t.get("title") or "" for t in rec["open_tasks"])
        return f"Open task is {open_titles}; the phase expects {expected}", f"Replace it with {expected}"
    if "TERMINAL_STATUS_ON_BOARD" in flags or rec["phase_role"] == "terminal":
        return "Closed-out status or phase, but the card is still on the board", "Remove the card"
    if "OFF_PIPELINE_ON_BOARD" in flags:
        return f"Status is {status}, which is past this board", "Move it to the board that matches the status"
    if "DUPLICATE_TASKS" in flags:
        return f"{len(rec['open_tasks'])} open tasks", f"Keep {expected}, complete or delete the rest"
    if "ON_BOTH_BOARDS" in flags:
        return "On Lead Management and Acquisitions at once", "Keep the Acquisitions card, remove the Lead Management card"
    if "NO_ASSIGNEE" in flags:
        return "No assignee on the property", "Assign it"
    if "TASK_ASSIGNEE_MISMATCH" in flags:
        return "Task is assigned to someone other than the property owner", "Reassign the task to the property assignee"
    if "NO_PRIMARY_NUMBER" in flags:
        return "No phone marked correct and primary", "Mark the right number correct and primary"
    if "CUSTOM_TASK" in flags:
        return "Open task isn't a preset", f"Replace it with {expected}"
    if "UNMAPPED_STATUS" in flags:
        return f"Status {status} isn't in the default build", "Set a default-build status, then move the card"
    if "UNMAPPED_PHASE" in flags:
        return f"Phase {rec['phase']} isn't in the default build", "Map it in config.json or move the card to a default phase"
    if "OVERDUE_TASK" in flags:
        return "Open task is overdue", "Work it or reschedule it"
    if "QUALIFIED_NO_NOTES" in flags:
        return "Qualified lead with no message-board notes", "Add the intake notes"
    return "", ""


def run_audit(*, config: dict | None = None) -> dict:
    cfg = config if config is not None else load_config()
    board_kind = cfg.get("board") or "lead_management"
    tz = ZoneInfo(cfg.get("timezone") or "America/New_York")
    now = datetime.now(timezone.utc)
    local_now = now.astimezone(tz)
    names = cfg.get("boards") or {}
    account = Account()

    boards = account._all("/api/internal/siftline/board/")
    lm = _find_board(boards, names.get("lead_management", "Lead Management"), "lead management")
    acq = _find_board(boards, names.get("acquisitions", "Acquisitions"), "acquisition")
    target = lm if board_kind == "lead_management" else acq
    if not target:
        label = "Lead Management" if board_kind == "lead_management" else "Acquisitions"
        raise CRMError(f"No {label} board found in this DataSift account")

    presets = account._all("/api/internal/task-preset/")
    res = Resolver(account.statuses(), presets, cfg, board_kind)

    cards_by_prop: dict[str, set[str]] = defaultdict(set)
    target_cards: list[tuple[dict, dict]] = []
    phase_counts: dict[str, int] = {}
    for board in boards:
        for col in account._board_columns(board):
            title = col.get("title") or ""
            if board.get("uuid") == target.get("uuid"):
                phase_counts.setdefault(title, 0)
            rows = account._all(f"/api/internal/siftline/board/column/{col['uuid']}/card/")
            for card in rows:
                prop = card.get("prop") if isinstance(card.get("prop"), dict) else {}
                uid = prop.get("uuid")
                if not uid:
                    continue
                cards_by_prop[uid].add(board.get("title") or "")
                if board.get("uuid") == target.get("uuid"):
                    target_cards.append((card, col))
                    phase_counts[title] = phase_counts.get(title, 0) + 1

    scope: list[dict] = []
    seen: set[str] = set()
    for card, col in target_cards:
        prop = card["prop"]
        uid = prop["uuid"]
        seen.add(uid)
        scope.append({
            "uuid": uid,
            "address": _address(prop),
            "status": prop.get("status") or "",
            "phase": col.get("title") or "",
            "phase_role": res.phase_role(col.get("title") or ""),
            "assignee": prop.get("assigned_to"),
            "orphan": False,
            "boards": sorted(cards_by_prop[uid]),
        })

    if board_kind == "lead_management":
        for prop in account._all("/api/internal/property/"):
            uid = prop.get("uuid")
            if not uid or uid in seen:
                continue
            if res.status_role(prop.get("status")) not in LEAD_STATUS_ROLES:
                continue
            on = cards_by_prop.get(uid) or set()
            if on:
                continue
            scope.append({
                "uuid": uid,
                "address": _address(prop),
                "status": prop.get("status") or "",
                "phase": "(no board)",
                "phase_role": "none",
                "assignee": prop.get("assigned_to"),
                "orphan": True,
                "boards": [],
            })

    records: list[dict] = []
    api_errors: list[str] = []
    for base in scope:
        rec = dict(base)
        try:
            detail = account.record(base["uuid"])
        except CRMError as e:
            api_errors.append(f"record {base['address']}: {str(e)[:120]}")
            detail = {}
        try:
            tasks = account.record_tasks(base["uuid"])
        except CRMError as e:
            api_errors.append(f"tasks {base['address']}: {str(e)[:120]}")
            tasks = []
        notes = None
        srole = res.status_role(base["status"])
        if srole in TEMP_ROLES:
            try:
                notes = len(account.record_notes(base["uuid"], limit=1))
            except CRMError as e:
                api_errors.append(f"notes {base['address']}: {str(e)[:120]}")
        rec["status_role"] = srole
        rec["open_tasks"] = _open_tasks(tasks)
        rec["expected_task"] = None if base["orphan"] else res.expected_task(base["phase_role"])
        rec["expected_task_label"] = None if base["orphan"] else res.expected_task_label(base["phase_role"])
        rec["assignee_name"] = _person(base["assignee"] or detail.get("assigned_to"))
        rec["primary_ok"] = _primary_ok(detail) if detail else False
        rec["notes"] = notes
        rec["flags"] = _flags(rec, res, lm, acq, now)
        rec["diagnosis"], rec["fix"] = diagnose(rec) if rec["flags"] else ("", "")
        records.append(rec)

    flagged = [r for r in records if r["flags"]]
    dashboard = render(cfg, local_now, board_kind, target.get("title") or "", phase_counts, records, flagged)
    return {
        "ok": True,
        "board": target.get("title") or "",
        "board_kind": board_kind,
        "run_at": local_now.strftime("%Y-%m-%d %H:%M %Z"),
        "dashboard": dashboard,
        "cards": len(target_cards),
        "flagged": len(flagged),
        "phase_counts": dict(phase_counts),
        "flag_counts": dict(Counter(f for r in flagged for f in r["flags"])),
        "fix_first": [
            {"address": r["address"], "flags": r["flags"], "diagnosis": r["diagnosis"], "fix": r["fix"],
             "status": r["status"], "phase": r["phase"]}
            for r in _ranked(flagged)[:5]
        ],
        "api_errors": api_errors[:20],
    }


def _flags(rec: dict, res: Resolver, lm: dict | None, acq: dict | None, now: datetime) -> list[str]:
    flags: list[str] = []
    srole = rec["status_role"]
    prole = rec["phase_role"]
    if rec["orphan"]:
        flags.append("ORPHAN_LEAD")
    elif prole == "other":
        flags.append("UNMAPPED_PHASE")
    elif prole == "terminal":
        flags.append("TERMINAL_STATUS_ON_BOARD")
    else:
        expected = res.expected_statuses(prole)
        if srole is None:
            flags.append("UNMAPPED_STATUS")
        elif srole == "terminal":
            flags.append("TERMINAL_STATUS_ON_BOARD")
        elif srole in OFF_PIPELINE and srole not in expected:
            flags.append("OFF_PIPELINE_ON_BOARD")
        elif expected and srole not in expected:
            flags.append("STATUS_PHASE_MISMATCH")

    if not rec["orphan"] and prole not in {"terminal", "handoff", "none"}:
        open_tasks = rec["open_tasks"]
        if not open_tasks:
            flags.append("MISSING_TASK")
        elif len(open_tasks) > 1:
            flags.append("DUPLICATE_TASKS")
        if open_tasks:
            if rec["expected_task"] and not any(res.task_matches(t.get("title"), prole) for t in open_tasks):
                flags.append("WRONG_TASK")
            if any(res.is_custom_task(t.get("title")) for t in open_tasks):
                flags.append("CUSTOM_TASK")
            due = open_tasks[0].get("due_date")
            if due:
                try:
                    due_dt = datetime.fromisoformat(str(due).replace("Z", "+00:00"))
                    if due_dt.tzinfo is None:
                        due_dt = due_dt.replace(tzinfo=timezone.utc)
                    if due_dt < now:
                        flags.append("OVERDUE_TASK")
                except ValueError:
                    pass
            prop_id = _assignee_id(rec["assignee"])
            task_id = _assignee_id(open_tasks[0].get("assigned_to_user"))
            if prop_id and task_id and prop_id != task_id:
                flags.append("TASK_ASSIGNEE_MISMATCH")

    if not rec["orphan"] and not rec["assignee_name"]:
        flags.append("NO_ASSIGNEE")
    if not rec["orphan"] and not rec["primary_ok"]:
        flags.append("NO_PRIMARY_NUMBER")
    if rec["status_role"] in TEMP_ROLES and rec["notes"] == 0:
        flags.append("QUALIFIED_NO_NOTES")

    boards = set(rec.get("boards") or [])
    lm_name = (lm or {}).get("title")
    acq_name = (acq or {}).get("title")
    if lm_name and acq_name and lm_name in boards and acq_name in boards:
        if rec["phase_role"] != "handoff":
            flags.append("ON_BOTH_BOARDS")
    return flags


def _ranked(records: list[dict]) -> list[dict]:
    def key(r: dict) -> tuple:
        group = next((i for i, f in enumerate(FIX_FIRST) if f in r["flags"]), len(FIX_FIRST))
        return group, r["address"]
    return sorted(records, key=key)


def render(cfg, local_now, board_kind, board_title, phase_counts, records, flagged) -> str:
    account = cfg.get("account_name") or "DataSift"
    kind_label = "Lead Management" if board_kind == "lead_management" else "Acquisitions"
    lines = [
        f"**{kind_label} hygiene | {account} | {local_now.strftime('%A, %b')} {local_now.day}**",
        "",
        f"**CARDS ON {board_title.upper()}: {sum(phase_counts.values())}**",
    ]
    for phase, n in phase_counts.items():
        lines.append(f"- {phase}: {n}")
    orphans = sum(1 for r in records if r.get("orphan"))
    if board_kind == "lead_management":
        lines.append(f"Lead status, on no board: {orphans}")

    counts = Counter(f for r in flagged for f in r["flags"])
    lines.append("")
    shown = [f"- {FLAG_TEXT[f]}: {counts[f]}" for f in FLAG_TEXT if counts[f]]
    if shown:
        lines += ["**QA**", *shown]
    else:
        lines.append("QA: clean. Every card matches status, task, and phase.")

    if flagged:
        lines += ["", "**NEEDS ATTENTION**"]
        grouped: dict[str, list[dict]] = defaultdict(list)
        for rec in _ranked(flagged):
            primary = next((f for f in FIX_FIRST if f in rec["flags"]), rec["flags"][0])
            grouped[primary].append(rec)
        for flag in list(FIX_FIRST) + [f for f in FLAG_TEXT if f not in FIX_FIRST]:
            rows = grouped.get(flag) or []
            if not rows:
                continue
            lines.append(f"{FLAG_TEXT[flag]} ({len(rows)})")
            for rec in rows:
                extra = [FLAG_TEXT[f] for f in rec["flags"] if f != flag]
                also = f" Also: {', '.join(extra)}." if extra else ""
                task = ", ".join(t.get("title") or "" for t in rec["open_tasks"]) or "no open task"
                lines.append(
                    f"- {rec['address']}: {status_label(rec['status'])} · {rec['phase']} · {task}. "
                    f"{rec['diagnosis']}. Fix: {rec['fix']}.{also}"
                )
            lines.append("")
        if lines[-1] == "":
            lines.pop()
    return "\n".join(lines)


def failure_message(reason: str, local_date: str, board_kind: str) -> str:
    label = "Lead Management" if board_kind == "lead_management" else "Acquisitions"
    return (
        f"{label} hygiene didn't run ({local_date}).\n"
        f"Reason: {reason}.\n"
        "No findings reported, so nothing here is a guess."
    )


def run_safely(*, config: dict | None = None) -> dict:
    cfg = config if config is not None else load_config()
    today = datetime.now(ZoneInfo(cfg.get("timezone") or "America/New_York")).strftime("%Y-%m-%d")
    kind = cfg.get("board") or "lead_management"
    try:
        return run_audit(config=cfg)
    except DataSiftAuthError as e:
        return {"ok": False, "exit_code": 2, "dashboard": failure_message(f"DataSift auth: {e}", today, kind), "error": str(e)}
    except CRMError as e:
        return {"ok": False, "exit_code": 1, "dashboard": failure_message(f"API error: {str(e)[:200]}", today, kind), "error": str(e)}


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="Read-only board hygiene audit.")
    parser.add_argument("--json", action="store_true", help="print the full result as JSON")
    args = parser.parse_args()
    result = run_safely()
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(result["dashboard"])
    return 0 if result.get("ok") else int(result.get("exit_code") or 1)


if __name__ == "__main__":
    raise SystemExit(main())
