"""Org-wide business KPI brief from DataSift, for Quinn. Read-only.

Reads the account activity log for the period and for the same days a week earlier (calls, texts,
phone and record statuses, completed and overdue tasks, board moves), plus uploads, deals, the
team roster, a live board snapshot and the property usage balance. Counts everything in code,
then renders the brief that posts under Quinn's summary. Nothing in the account changes.

  python kpi_engine.py                      # the scheduled brief: yesterday, or all of last week on the weekly day
  python kpi_engine.py --period last_7_days
  python kpi_engine.py --from 2026-12-01 --to 2026-12-15 --json
  python kpi_engine.py --selftest           # the counting rules on invented events, no network
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import date, datetime, time as clock, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

CONFIG_PATH = Path(__file__).resolve().parents[1] / "config.json"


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

UTC = timezone.utc
MADE, ANSWERED, NOANSWER = "owner.call.made", "owner.call.answered", "owner.call.noanswer"
RECEIVED, MISSED = "owner.call.received", "owner.call.missed"
CALL_EVENTS = {MADE, ANSWERED, NOANSWER, RECEIVED, MISSED}
SMS_SENT, SMS_RECEIVED = "owner.sms.sent", "owner.sms.received"
PHONE_STATUS, PROPERTY_STATUS = "owner.phone.status.updated", "property.status.updated"
TASK_DONE, TASK_OVERDUE = "task.completed", "task.overdue"
CARD_MOVED, CARD_CREATED = "card.moved", "card.created"
LOG_TYPES = sorted(CALL_EVENTS | {SMS_SENT, SMS_RECEIVED, PHONE_STATUS, TASK_DONE, TASK_OVERDUE, CARD_MOVED, CARD_CREATED})
STATUS_TYPES = [PROPERTY_STATUS]  # read on their own with include_property, for the owner behind each record
CORRECT_STATES = {"CORRECT", "CORRECT_DNC"}
WRONG_STATES = {"WRONG", "WRONG_DNC"}
BLANK_PHONE = {"", "NONE", "UNKNOWN"}  # never dispositioned: a dial to it is a first-time dial
NOT_READ = "not read"
NO_CHANGE = "no change"
PHONE_LABELS = {"CORRECT": "correct", "CORRECT_DNC": "correct (DNC)", "NO_ANSWER": "no answer", "WRONG": "wrong",
                "WRONG_DNC": "wrong (DNC)", "DEAD": "dead", "DNC": "DNC", "UNKNOWN": "back to unknown",
                NO_CHANGE: NO_CHANGE}
ANSWER_JOIN = timedelta(hours=2)
TAP_GAP = timedelta(minutes=5)  # consecutive dials to the same number within this gap = double / triple tap
AUTOMATION = "automation"
BULK_SOURCES = {"bulk", "upload", "import"}  # mass edits: not leads, offers or records worked
UNATTRIBUTED = "unattributed"
_DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
MAX_WINDOW_DAYS = 31
PERIODS = ("yesterday", "today", "last_7_days", "last_week", "month_to_date")

DEFAULT_CONFIG: dict[str, Any] = {
    "account_name": "",
    "timezone": "America/New_York",
    "weekly_day": "mon",
    "excluded_users": [],
    "lead_statuses": [],
    "phase_roles": {},
    "funnel_statuses": {},
    "max_log_pages": 600,
    "max_phone_lookups": 400,
    "benchmarks": {
        "dials_floor_per_caller": 150,
        "conversation_min_seconds": 60,
        "meaningful_conversation_min_seconds": 120,
        "voicemail_max_seconds": 30,
        "dials_per_correct_scored": 9,
        "dials_per_correct_blind": 32,
        "correct_numbers_per_deal": 100,
    },
}

# Phase roles the brief counts. Decided by the phase title, so a renamed phase still lands;
# config.json phase_roles overrides any title ("Offer Sent": "offer_made").
OFFER_ROLES = {"offer_made", "offer_accepted", "offer_rejected", "contract"}
OPEN_ROLES_EXCLUDED = {"terminal", "closed", "fell_through", "offer_rejected"}
_TERMINAL_WORDS = ("lost", "dead", "ghost", "not interested", "referred", "sold", "rented")
_DEFAULT_LEAD_TITLES = ("new lead", "no contact new lead", "nurture new lead", "cold lead", "warm lead",
                        "hot lead", "qualified lead", "unqualified lead")


def norm(text: Any) -> str:
    """'HOT Leads (Qualified)' → 'hot leads'; 'new_lead' → 'new lead'; 'Pending In-Person' → 'pending in person'."""
    s = str(text or "").lower().replace("_", " ").replace("-", " ")
    s = re.sub(r"\([^)]*\)", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def phase_role(column: Any, overrides: dict[str, str] | None = None) -> str:
    t = norm(column)
    if overrides and t in overrides:
        return overrides[t]
    if "offer accepted" in t:
        return "offer_accepted"
    if "offer rejected" in t or "offer declined" in t:
        return "offer_rejected"
    if "offer follow" in t or "offer sent" in t or "offer made" in t:
        return "offer_made"
    if "under contract" in t or "new contract" in t:
        return "contract"
    if "fell through" in t:
        return "fell_through"
    if t == "closed" or t.startswith("closed "):
        return "closed"
    if "send back to lead management" in t or "send back to lm" in t:
        return "send_back_lm"
    if "make offer" in t or "send to acquisitions" in t:
        return "to_acquisitions"
    if "pending in person" in t or "appointment" in t:
        return "appointment"
    if any(w in t for w in _TERMINAL_WORDS):
        return "terminal"
    return "other"


# Funnel stage of a property status, after norm(). Same groups as the DataSift global statuses:
# unqualified = no contact / nurture, qualified = cold, warm, hot. config.json funnel_statuses overrides a title.
_FUNNEL_STAGES = {
    "new lead": "new_lead",
    "no contact new lead": "unqualified", "no contact": "unqualified", "nurture new lead": "unqualified",
    "unqualified lead": "unqualified",
    "cold": "cold", "cold lead": "cold", "warm": "warm", "warm lead": "warm", "hot": "hot", "hot lead": "hot",
    "ghosting": "ghosting", "ghosting lead": "ghosting",
    "dead": "dead", "dead lead": "dead",
    "not interested": "not_interested", "not interested anymore": "not_interested",
    "lost deal": "lost_deal",
}
QUALIFIED = ("cold", "warm", "hot")
LEAD_STAGES = {"new_lead", "unqualified", *QUALIFIED}


def funnel_stage(title: Any, overrides: dict[str, str] | None = None) -> str:
    t = norm(title)
    if overrides and t in overrides:
        return overrides[t]
    if t in _FUNNEL_STAGES:
        return _FUNNEL_STAGES[t]
    for temp in QUALIFIED:  # 'HOT Leads', 'Warm Leads (Qualified)'
        if t.startswith(temp + " lead"):
            return temp
    return "other"


def lead_status_set(status_titles: list[str], extra: list[str]) -> set[str]:
    """Every live status that is a lead, by name, plus config extras. Dead, lost, ghosting are not."""
    out = {norm(t) for t in _DEFAULT_LEAD_TITLES} | {norm(t) for t in extra}
    for title in status_titles:
        n = norm(title)
        if "lead" in n and not any(w in n for w in ("dead", "ghost", "lost", "not interested")):
            out.add(n)
    return out


# ── time ──────────────────────────────────────────────────────────────────────

def parse_ts(value: Any) -> datetime | None:
    """Log timestamps are 'YYYY-MM-DD HH:MM:SS' UTC; other routes send ISO with a Z."""
    if not value:
        return None
    s = str(value).strip().replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d %H:%M:%S"):
        try:
            dt = datetime.fromisoformat(s) if fmt is None else datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
        return dt if dt.tzinfo else dt.replace(tzinfo=UTC)
    return None


def resolve_windows(cfg: dict, *, period: str = "", day_from: str = "", day_to: str = "",
                    weekly: bool | None = None, now: datetime | None = None) -> tuple[dict, dict | None]:
    """(main window, comparison window or None). Windows are inclusive local dates.

    No arguments (the schedule): yesterday, or on weekly_day all of last week, Monday to Sunday.
    Seven days or fewer compare with the same days one week earlier; longer periods with the same
    number of days just before them. Today so far has no comparison.
    """
    if day_to and not day_from:
        raise ValueError("An end date needs a start date. Pass both from and to, or name a period.")
    tz = ZoneInfo(cfg["timezone"])
    today = (now or datetime.now(UTC)).astimezone(tz).date()
    yesterday = today - timedelta(days=1)
    if weekly is None:
        weekly = not (period or day_from) and _DAYS[today.weekday()] == str(cfg.get("weekly_day") or "mon")[:3].lower()
    if weekly and not day_from:
        period = "last_week"
    if day_from:
        start = date.fromisoformat(day_from)
        end = date.fromisoformat(day_to) if day_to else min(today, start)
        label = "custom"
    elif period == "today":
        start = end = today
        label = "today"
    elif period == "last_7_days":
        start, end, label = yesterday - timedelta(days=6), yesterday, "last_7_days"
    elif period == "last_week":
        monday = today - timedelta(days=today.weekday())
        start, end, label = monday - timedelta(days=7), monday - timedelta(days=1), "last_week"
    elif period == "month_to_date":
        start, end, label = today.replace(day=1), today, "month_to_date"
    else:
        start = end = yesterday
        label = "yesterday"
    if end < start:
        raise ValueError("The end date is before the start date.")
    if (end - start).days + 1 > MAX_WINDOW_DAYS:
        raise ValueError(f"Pick {MAX_WINDOW_DAYS} days or fewer.")
    main = {"from": start.isoformat(), "to": end.isoformat(), "label": label}
    if label == "today":
        return main, None
    days = (end - start).days + 1
    shift = timedelta(days=7 if days <= 7 else days)
    return main, {"from": (start - shift).isoformat(), "to": (end - shift).isoformat(), "label": "compare"}


def workdays(window: dict) -> int:
    """Monday to Friday dates in the window: the dial floor is per workday, so a Saturday has none."""
    d, end, n = date.fromisoformat(window["from"]), date.fromisoformat(window["to"]), 0
    while d <= end:
        n += d.weekday() < 5
        d += timedelta(days=1)
    return n


def utc_bounds(window: dict, tz: ZoneInfo) -> tuple[datetime, datetime]:
    start = datetime.combine(date.fromisoformat(window["from"]), clock(0), tz)
    end = datetime.combine(date.fromisoformat(window["to"]) + timedelta(days=1), clock(0), tz)
    return start.astimezone(UTC), end.astimezone(UTC)


def zulu(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ── people ────────────────────────────────────────────────────────────────────

def digits(n: Any) -> str:
    d = re.sub(r"\D", "", str(n or ""))
    return d[-10:] if len(d) >= 10 else d


def person_of(obj: Any) -> tuple[str, str]:
    """(email, display name) of the person on a call, text or log row; ("", "") when it names nobody."""
    if not isinstance(obj, dict):
        return "", ""
    email = str(obj.get("email") or "").strip().lower()
    name = str(obj.get("name") or "").strip() or f"{obj.get('first_name') or ''} {obj.get('last_name') or ''}".strip()
    return (email, name or email) if "@" in email else ("", "")


def roster_of(users: list[dict]) -> dict[str, dict]:
    """email → {name: 'Amy R.', role: 'Acquisitions', active}. Roles are whatever the account assigns."""
    out = {}
    for u in users:
        email = str(u.get("email") or "").strip().lower()
        if "@" not in email:
            continue
        first, last = str(u.get("first_name") or "").strip(), str(u.get("last_name") or "").strip()
        name = f"{first} {last[:1]}.".strip() if first and last else (first or last or email)
        role = str(u.get("role") or "").replace("_", " ").strip().title()
        out[email] = {"name": name, "role": role, "active": u.get("is_active") is not False}
    return out


def caller_on(call: dict) -> tuple[str, str]:
    """A dial event often names nobody (some dialers log the caller only on the answer)."""
    for obj in (call.get("external_user"), call.get("user")):
        who = person_of(obj)
        if who[0]:
            return who
    return "", ""


def author_of(ev: dict) -> tuple[str, str]:
    """The person who wrote a row, or ("", "") when a dialer, a sequence or the system wrote it."""
    who = person_of(ev.get("author_extra_info"))
    if who[0]:
        return who
    a = str(ev.get("author") or "").strip().lower()
    return (a, a) if "@" in a else ("", "")


def detect_new_index(events: list[dict], key: str) -> int:
    """Status payloads carry [a, b] with no guaranteed order; vote by chaining."""
    by_tgt: dict[str, list] = defaultdict(list)
    for ev in events:
        obj = (ev.get("payload") or {}).get("owner" if key == "phone" else "property")
        if not isinstance(obj, dict):
            continue
        pair = obj.get("status")
        tgt = obj.get("phone") if key == "phone" else ev.get("resource")
        if isinstance(pair, list) and len(pair) == 2 and tgt:
            by_tgt[tgt].append((ev.get("timestamp", ""), pair))
    old_new = new_old = 0
    for seq in by_tgt.values():
        seq.sort(key=lambda x: str(x[0]))
        for (_, e1), (_, e2) in zip(seq, seq[1:], strict=False):
            if e1[1] == e2[0] and e1[1] != e2[1]:
                old_new += 1
            elif e1[0] == e2[1] and e1[0] != e2[0]:
                new_old += 1
    return 0 if new_old > old_new else 1


def status_pair(ev: dict, key: str, idx: int) -> tuple[Any, Any]:
    pair = ((ev.get("payload") or {}).get("owner" if key == "phone" else "property") or {}).get("status")
    if isinstance(pair, list) and len(pair) == 2:
        return pair[1 - idx], pair[idx]
    if isinstance(pair, list) and pair:
        return None, pair[-1]
    return None, pair


def card_move(ev: dict, columns: dict[str, tuple[str, str]]) -> tuple[str, str, str] | None:
    """(board, old column title, new column title) of a card.moved / card.created row."""
    payload = ev.get("payload") or {}
    extra = (payload.get("extra_info") or {}).get("card") or {}
    raw = (payload.get("card") or {}).get("column")
    named = extra.get("column")
    board = str(extra.get("board") or "")

    def title(uuid: Any) -> str:
        return columns.get(str(uuid or ""), ("", ""))[1]

    if ev.get("event_type") == CARD_MOVED:
        if isinstance(named, list) and len(named) == 2:
            return board, str(named[0] or ""), str(named[1] or "")
        if isinstance(raw, list) and len(raw) == 2:
            return board or columns.get(str(raw[1]), ("", ""))[0], title(raw[0]), title(raw[1])
        return None
    if isinstance(named, str) and named:
        return board, "", named
    if raw:
        return board or columns.get(str(raw), ("", ""))[0], "", title(raw)
    return None


# ── counting (pure: no network, so --selftest can drive it) ──────────────────

FIELDS = ("dials", "answered", "noanswer", "talk_seconds", "conversations", "meaningful_conversations",
          "voicemail_band", "correct_numbers", "wrong_numbers", "dead_numbers", "dnc_numbers",
          "sms_sent", "sms_received", "inbound_answered", "inbound_missed", "leads", "not_interested",
          "to_acquisitions", "appointments", "offers", "offers_accepted", "offers_rejected",
          "contracts", "closed", "fell_through", "tasks_done", "tasks_overdue", "records_moved",
          "unqualified", "qualified", "qualified_cold", "qualified_warm", "qualified_hot", "warmed", "cooled",
          "to_ghosting", "to_dead", "lost_deals", "send_back_lm")


SETS = ("records", "days", "reached", "worked")
_NO_CONTACT_WORDS = ("ghost", "no contact", "unreachable")


def blank() -> dict:
    """Counts, plus sets: owners dialed, days dialed, owners contacted (a correct number, or a person
    moved one of their records to a sales status) and records a person moved to a sales status."""
    return {**{f: 0 for f in FIELDS}, **{s: set() for s in SETS}}


def phone_breakdown(dials: list[tuple[datetime, str, str]], moves: dict[str, list],
                    phone_now: dict[str, str] | None) -> dict:
    """Dials split by the number's status when it was dialed: blank or UNKNOWN = first-time, anything else
    = follow-up. Each dial's outcome is where the number's status ended before its next dial (or the period's
    end). A number with no status change in the period takes its status from phone_now (read off the owner);
    when that's missing too, the dial is 'unread'."""
    out = {k: {"dials": 0, "numbers": set(), "outcomes": Counter()} for k in ("first", "followup", "unread")}
    unread_owners: set[str] = set()
    double_taps = triple_taps = 0
    by_number: dict[str, list] = defaultdict(list)
    for dt, number, owner in dials:
        if number:
            by_number[number].append((dt, owner))
    for number, rows in by_number.items():
        rows.sort(key=lambda r: r[0])
        # Consecutive dials to the same number within TAP_GAP: 2 = double tap, 3+ = triple tap.
        streak = 1
        for prev, curr in zip(rows, rows[1:], strict=False):
            if curr[0] - prev[0] <= TAP_GAP:
                streak += 1
            else:
                double_taps += streak == 2
                triple_taps += streak >= 3
                streak = 1
        double_taps += streak == 2
        triple_taps += streak >= 3

        evs = moves.get(number) or []
        for i, (dt, owner) in enumerate(rows):
            nxt = rows[i + 1][0] if i + 1 < len(rows) else None
            before = [m for m in evs if m[0] < dt]
            after = [m for m in evs if m[0] >= dt]
            if before:
                status = before[-1][2]
            elif after:
                status = after[0][1]
            else:
                status = (phone_now or {}).get(number, NOT_READ)
            # Any repeat dial to the same number in the window is a follow-up, never a second first-time dial.
            if i > 0:
                kind = "followup"
            elif status == NOT_READ:
                kind = "unread"
            else:
                kind = "first" if status in BLANK_PHONE else "followup"
            if kind == "unread" and owner:
                unread_owners.add(owner)
            between = [m for m in after if nxt is None or m[0] < nxt]
            end = between[-1][2] if between else status
            out[kind]["dials"] += 1
            out[kind]["numbers"].add(number)
            out[kind]["outcomes"][end if between and end != status else NO_CHANGE] += 1
    marked = Counter()
    for number, evs in moves.items():
        if number not in by_number and evs[0][1] != evs[-1][2]:
            marked[evs[-1][2]] += 1
    result = {k: {"dials": v["dials"], "numbers": len(v["numbers"]), "outcomes": dict(v["outcomes"])}
              for k, v in out.items()}
    from_dials = sum(v["outcomes"][s] for v in out.values() for s in CORRECT_STATES)
    return {**result, "correct_from_dials": from_dials, "double_taps": double_taps, "triple_taps": triple_taps,
            "marked_without_dial": dict(marked), "unread_owners": sorted(unread_owners)}


def board_department(title: Any) -> str:
    """Map a Siftline board title to one of the sales/deal departments, or '' for anything else."""
    t = norm(title)
    if "lead management" in t:
        return "Lead Management"
    if "acquisition" in t:
        return "Acquisitions"
    if any(w in t for w in ("transaction", "wholesale", "dispo")):
        return "Transactions / Dispo"
    return ""


DEPT_PRIORITY = {"Prospecting": 0, "Lead Management": 1, "Acquisitions": 2, "Transactions / Dispo": 3}
DEPT_ORDER = ("Prospecting", "Lead Management", "Acquisitions", "Transactions / Dispo")


def correct_effort(dials: list[tuple[datetime, str, str]], moves: dict[str, list]) -> dict:
    """For prospects that got a correct number in the period: avg dials and avg distinct numbers dialed
    on that prospect up to the correct-number event."""
    first_correct: dict[str, datetime] = {}
    for evs in moves.values():
        for dt, _, ns, _, owner in evs:
            if owner and ns in CORRECT_STATES and (owner not in first_correct or dt < first_correct[owner]):
                first_correct[owner] = dt
    by_owner: dict[str, list[tuple[datetime, str]]] = defaultdict(list)
    for dt, number, owner in dials:
        if owner in first_correct:
            by_owner[owner].append((dt, number))
    dial_counts, num_counts = [], []
    for owner, t_ok in first_correct.items():
        prior = [(dt, num) for dt, num in by_owner.get(owner, ()) if dt <= t_ok]
        if prior:
            dial_counts.append(len(prior))
            num_counts.append(len({num for _, num in prior if num}))
    if not dial_counts:
        return {}
    return {
        "prospects": len(dial_counts),
        "avg_dials": round(sum(dial_counts) / len(dial_counts), 1),
        "avg_numbers": round(sum(num_counts) / len(num_counts), 1),
    }


def attempt_breakdown(dials: list[tuple[datetime, str, str]], moves: dict[str, list],
                      owner_attempts: dict[str, int] | None) -> list[dict]:
    """Bucket dialed prospects by owner.predictivecall_attempts (0->1 = Attempt 1/Initial, 1->2 = FU1,
    2->3 = FU2, 3->4+ = FU3+). Returns [] when the account isn't incrementing call attempts."""
    if not owner_attempts or not any(v > 0 for v in owner_attempts.values()):
        return []
    correct_owners = {owner for evs in moves.values() for _, _, ns, _, owner in evs
                      if owner and ns in CORRECT_STATES}
    buckets: dict[str, dict] = {}
    order = ("Initial (1)", "FU1 (2)", "FU2 (3)", "FU3+ (4+)", "Unmarked (0)")
    for _, _, owner in dials:
        if not owner or owner not in owner_attempts:
            continue
        a = owner_attempts[owner]
        label = "Unmarked (0)" if a <= 0 else ("Initial (1)" if a == 1 else ("FU1 (2)" if a == 2 else (
            "FU2 (3)" if a == 3 else "FU3+ (4+)")))
        b = buckets.setdefault(label, {"label": label, "owners": set(), "dials": 0, "correct": set()})
        b["owners"].add(owner)
        b["dials"] += 1
        if owner in correct_owners:
            b["correct"].add(owner)
    return [{"label": k, "prospects": len(buckets[k]["owners"]), "dials": buckets[k]["dials"],
             "correct": len(buckets[k]["correct"])} for k in order if k in buckets]


def count(raw_events: list[dict], window: dict, tz: ZoneInfo, cfg: dict, *,
          lead_statuses: set[str], columns: dict[str, tuple[str, str]] | None = None,
          phone_now: dict[str, str] | None = None, owner_dept: dict[str, str] | None = None,
          owner_attempts: dict[str, int] | None = None, exhausted_owners: set[str] | None = None) -> dict:
    bench = cfg["benchmarks"]
    excluded = {str(e).lower() for e in cfg.get("excluded_users") or []}
    overrides = {norm(k): v for k, v in (cfg.get("phase_roles") or {}).items()}
    f_overrides = {norm(k): v for k, v in (cfg.get("funnel_statuses") or {}).items()}
    columns = columns or {}
    conv_s, mean_s, vm_s = (bench["conversation_min_seconds"], bench["meaningful_conversation_min_seconds"],
                            bench["voicemail_max_seconds"])

    w_start, w_end = (b.astimezone(tz) for b in utc_bounds(window, tz))
    seen, events, call_rows = set(), [], []
    for e in raw_events:
        eid = e.get("id")
        if eid is not None:
            if eid in seen:
                continue
            seen.add(eid)
        dt = parse_ts(e.get("timestamp"))
        if dt is None:
            continue
        local = dt.astimezone(tz)
        inside = w_start <= local < w_end
        if inside:
            events.append((local, e))
        # A call's rows can straddle the window edge (dial 23:59:58, answer 00:00:08): pair them
        # across the edge, then count the call once, on the day it started.
        if e.get("event_type") in CALL_EVENTS and (inside or w_start - ANSWER_JOIN <= local < w_end + ANSWER_JOIN):
            call_rows.append((local, e))
    events.sort(key=lambda x: (x[0], str(x[1].get("id") or "")))
    call_rows.sort(key=lambda x: (x[0], str(x[1].get("id") or "")))

    acct, per, daily = blank(), defaultdict(blank), defaultdict(blank)
    names = {UNATTRIBUTED: "Unattributed", AUTOMATION: "Automations"}

    def bump(who: str, day: str, field: str, amt: int = 1) -> None:
        if who.lower() in excluded:
            return
        acct[field] += amt
        per[who][field] += amt
        daily[day][field] += amt

    # 1. Calls: one call however many rows describe it (the dial, then its answer or no answer).
    calls, by_id = [], {}
    open_dials: dict[tuple, list] = defaultdict(list)
    for dt, ev in call_rows:
        et = ev.get("event_type")
        c = (ev.get("payload") or {}).get("call") or {}
        cid = c.get("uuid") or c.get("external_id")
        direction = str(c.get("direction") or "").lower()
        inbound = direction.startswith("in") if direction else et in (RECEIVED, MISSED)
        number = digits(c.get("origin_number") if inbound else c.get("destination_number"))
        line = digits(c.get("destination_number") if inbound else c.get("origin_number"))
        owner = ev.get("resource") or c.get("owner") or ""
        rec = by_id.get(cid) if cid else None
        if rec is None and et in (ANSWERED, NOANSWER, MISSED) and not inbound:
            cands = [x for x in open_dials[(owner, number)] if not x["closed"] and dt - ANSWER_JOIN <= x["at"] <= dt]
            rec = max(cands, key=lambda x: x["at"]) if cands else None
        if rec is None:
            rec = {"at": dt, "inbound": inbound, "answered": False, "noanswer": False, "duration": 0,
                   "caller": "", "owner": owner, "number": number, "line": line, "closed": False}
            calls.append(rec)
            if cid:
                by_id[cid] = rec
        who = caller_on(c)
        if who[0] and not rec["caller"]:
            rec["caller"] = who[0]
            names.setdefault(who[0], who[1])
        if et == MADE and not inbound:
            rec["at"] = dt
            open_dials[(owner, number)].append(rec)
        elif et in (ANSWERED, RECEIVED):
            dur = int(c.get("duration") or 0)
            if et == ANSWERED or dur > 0:
                rec["answered"], rec["closed"] = True, True
                rec["duration"] = max(rec["duration"], dur)
        elif et in (NOANSWER, MISSED):
            rec["noanswer"], rec["closed"] = True, True
    calls = [rec for rec in calls if w_start <= rec["at"] < w_end]

    # A dial that names no caller goes to the one caller on that line that day, else the one caller
    # who worked that day, else it stays unattributed (still in the account totals).
    on_line, on_day = defaultdict(set), defaultdict(set)
    for rec in calls:
        if not rec["inbound"] and rec["caller"]:
            day = rec["at"].date().isoformat()
            on_line[(day, rec["line"])].add(rec["caller"])
            on_day[day].add(rec["caller"])
    for rec in calls:
        if rec["inbound"] or rec["caller"]:
            continue
        day = rec["at"].date().isoformat()
        line_callers, day_callers = on_line.get((day, rec["line"])) or set(), on_day.get(day) or set()
        if rec["line"] and len(line_callers) == 1:
            rec["caller"] = next(iter(line_callers))
        elif len(day_callers) == 1:
            rec["caller"] = next(iter(day_callers))
        else:
            rec["caller"] = UNATTRIBUTED

    calls_to: dict[str, list] = defaultdict(list)
    dial_list: list[tuple[datetime, str, str]] = []
    for rec in calls:
        dt, day = rec["at"], rec["at"].date().isoformat()
        if rec["inbound"]:
            picked = rec["answered"] and not rec["noanswer"]
            bump(rec["caller"] or UNATTRIBUTED, day, "inbound_answered" if picked else "inbound_missed")
            continue
        who = rec["caller"]
        calls_to[rec["number"]].append((dt, who))
        bump(who, day, "dials")
        if who.lower() not in excluded:
            dial_list.append((dt, rec["number"], rec["owner"]))
            for scope in (acct, per[who]):
                scope["records"].add(rec["owner"])
                scope["days"].add(day)
        if rec["answered"]:
            bump(who, day, "answered")
            bump(who, day, "talk_seconds", rec["duration"])
            if rec["duration"] >= mean_s:
                bump(who, day, "meaningful_conversations")
                bump(who, day, "conversations")
            elif rec["duration"] >= conv_s:
                bump(who, day, "conversations")
            elif rec["duration"] < vm_s:
                bump(who, day, "voicemail_band")
        elif rec["noanswer"]:
            bump(who, day, "noanswer")

    def caller_before(number: str, dt: datetime) -> str:
        best = None
        for when, who in calls_to.get(number, ()):
            if when <= dt and when.date() == dt.date() and (best is None or when > best[0]):
                best = (when, who)
        return best[1] if best else UNATTRIBUTED

    # 2. Texts, statuses, tasks and board moves.
    phone_events = [e for _, e in events if e.get("event_type") == PHONE_STATUS]
    prop_events = [e for _, e in events if e.get("event_type") == PROPERTY_STATUS]
    p_idx, s_idx = detect_new_index(phone_events, "phone"), detect_new_index(prop_events, "property")
    phone_moves: dict[str, list] = defaultdict(list)
    prop_moves: dict[str, list] = defaultdict(list)
    prop_owner: dict[str, str] = {}
    card_moves: dict[str, list] = defaultdict(list)

    def actor(ev: dict) -> str:
        if str(ev.get("source") or "") == "sequence":
            return AUTOMATION
        who = author_of(ev)
        if who[0]:
            names.setdefault(who[0], who[1])
            return who[0]
        return UNATTRIBUTED

    for dt, ev in events:
        et, day = ev.get("event_type"), dt.date().isoformat()
        payload = ev.get("payload") or {}
        if et in (PROPERTY_STATUS, CARD_MOVED, CARD_CREATED) and str(ev.get("source") or "") in BULK_SOURCES:
            continue
        if et == SMS_SENT:
            # A sequence text names the person who built the sequence; the send is still the automation's.
            who = ("", "") if str(ev.get("source") or "") == "sequence" else person_of(
                (payload.get("sms") or {}).get("external_user"))
            if who[0]:
                names.setdefault(who[0], who[1])
            bump(who[0] or actor(ev), day, "sms_sent")
        elif et == SMS_RECEIVED:
            acct["sms_received"] += 1
            daily[day]["sms_received"] += 1
        elif et == PHONE_STATUS:
            if str(ev.get("source") or "") in BULK_SOURCES:
                continue
            number = digits((payload.get("owner") or {}).get("phone"))
            old, ns = status_pair(ev, "phone", p_idx)
            if number and ns:
                who = author_of(ev)
                if who[0]:
                    names.setdefault(who[0], who[1])
                phone_moves[number].append((dt, str(old or "").upper(), str(ns).upper(),
                                            who[0] or caller_before(number, dt), ev.get("resource") or ""))
        elif et == PROPERTY_STATUS:
            old, ns = status_pair(ev, "property", s_idx)
            if ns:
                record = ev.get("resource") or ""
                prop_moves[record].append((dt, old, ns, actor(ev)))
                owner = ((ev.get("property") or {}).get("owner") or {}).get("uuid")
                if owner:
                    prop_owner[record] = owner
        elif et == TASK_DONE:
            task = payload.get("task") or {}
            who = actor(ev)
            bump(who, day, "tasks_done")
            title = str(task.get("title") or "").lower()
            if str(task.get("event_type") or "") == "appointment" or any(
                    k in title for k in ("appoint", "appt", "meeting", "walkthrough", "in-person", "in person")):
                bump(who, day, "appointments")
        elif et == TASK_OVERDUE:
            acct["tasks_overdue"] += 1
            daily[day]["tasks_overdue"] += 1
        elif et in (CARD_MOVED, CARD_CREATED):
            move = card_move(ev, columns)
            if move:
                card_moves[ev.get("resource") or ""].append((dt, move, actor(ev)))

    for moves in phone_moves.values():
        moves.sort(key=lambda m: m[0])
        dt, _, ns, who, owner = moves[-1]
        day = dt.date().isoformat()
        if ns in CORRECT_STATES:
            bump(who, day, "correct_numbers")
            if owner and who.lower() not in excluded:
                acct["reached"].add(owner)
        elif ns in WRONG_STATES:
            bump(who, day, "wrong_numbers")
        elif ns == "DEAD":
            bump(who, day, "dead_numbers")
        elif ns == "DNC":
            bump(who, day, "dnc_numbers")

    # A lead is a record ENTERING a lead status from outside one, counted once a record.
    for record, moves in prop_moves.items():
        moves.sort(key=lambda m: m[0])
        movers = {m[3] for m in moves if m[3] not in (AUTOMATION, UNATTRIBUTED) and m[3].lower() not in excluded
                  and not any(w in norm(m[2]) for w in _NO_CONTACT_WORDS)}
        if record and movers:
            acct["worked"].add(record)
            acct["reached"].add(prop_owner.get(record) or f"property:{record}")
            for who in movers:
                per[who]["records_moved"] += 1
        entered = next((m for m in moves if norm(m[2]) in lead_statuses and norm(m[1] or "") not in lead_statuses), None)
        if entered:
            bump(entered[3], entered[0].date().isoformat(), "leads")
        # The funnel: each record counts once per step it took in the period.
        stepped: set[str] = set()
        for dt, old, ns, who in moves:
            a, b = funnel_stage(old or "", f_overrides), funnel_stage(ns, f_overrides)
            if a == b:
                continue
            steps = []
            if b == "unqualified":
                steps.append("unqualified")
            if b in QUALIFIED and a not in QUALIFIED and "qualified" not in stepped:
                # The temperature belongs to the first qualifying entry only, so cold + warm + hot = qualified.
                steps += ["qualified", f"qualified_{b}"]
            if a in QUALIFIED and b in QUALIFIED:
                steps.append("warmed" if QUALIFIED.index(b) > QUALIFIED.index(a) else "cooled")
            if b == "not_interested":
                steps.append("not_interested")
            if b == "ghosting" and a in LEAD_STAGES:
                steps.append("to_ghosting")
            if b == "dead" and a in LEAD_STAGES:
                steps.append("to_dead")
            if b == "lost_deal":
                steps.append("lost_deals")
            for step in steps:
                if step not in stepped:
                    stepped.add(step)
                    bump(who, dt.date().isoformat(), step)

    # Board milestones: each record counts once per milestone in the window, credited to whoever moved it.
    role_field = {"to_acquisitions": "to_acquisitions", "send_back_lm": "send_back_lm", "appointment": "appointments",
                  "offer_accepted": "offers_accepted", "offer_rejected": "offers_rejected", "contract": "contracts",
                  "closed": "closed", "fell_through": "fell_through"}
    for moves in card_moves.values():
        moves.sort(key=lambda m: m[0])
        counted: set[str] = set()
        for dt, (_board, old_col, new_col), who in moves:
            day = dt.date().isoformat()
            new_role, old_role = phase_role(new_col, overrides), phase_role(old_col, overrides) if old_col else ""
            if new_role in OFFER_ROLES and old_role not in OFFER_ROLES and "offers" not in counted:
                counted.add("offers")
                bump(who, day, "offers")
            field = role_field.get(new_role)
            if field and new_role != old_role and field not in counted:
                counted.add(field)
                bump(who, day, field)

    for who in list(per):
        if who.lower() in excluded:
            per.pop(who)
    ph = phone_breakdown(dial_list, phone_moves, phone_now)
    if owner_dept is not None:
        dept_counts = Counter(owner_dept.get(owner, "Prospecting") for _, _, owner in dial_list)
        ph["by_dept"] = {d: dept_counts[d] for d in DEPT_ORDER if dept_counts.get(d)}
    else:
        ph["by_dept"] = None  # board ownership not read: unknown, not "all Prospecting"
    ph["correct_effort"] = correct_effort(dial_list, phone_moves)
    ph["attempts"] = attempt_breakdown(dial_list, phone_moves, owner_attempts)
    dialed_owners = {owner for _, _, owner in dial_list if owner}
    ph["exhausted"] = len(dialed_owners & (exhausted_owners or set()))
    ph["dialed_owners"] = sorted(dialed_owners)
    return {"window": window, "totals": acct, "people": dict(per), "daily": dict(daily), "names": names, "phones": ph}


def summarize_uploads(rows: list[dict], start: datetime, end: datetime) -> dict:
    out = {"files": 0, "new": 0, "updated": 0, "duplicated": 0, "skipped": 0, "in_progress": 0,
           "by_source": Counter(), "lists": Counter()}
    for r in rows:
        created = parse_ts(r.get("created"))
        if created is None or not (start <= created < end):
            continue
        meta, attrs = r.get("meta") or {}, r.get("attrs") or {}
        out["files"] += 1
        if str(r.get("status") or "") != "complete":
            out["in_progress"] += 1
        for k in ("new", "updated", "duplicated", "skipped"):
            out[k] += int(meta.get(k) or 0)
        source = str(attrs.get("upload_type") or meta.get("type") or "file")
        out["by_source"]["SiftMap" if "sift" in source and "map" in source else "File upload"] += int(meta.get("new") or 0)
        for name in meta.get("lists") or attrs.get("lists") or []:
            out["lists"][str(name)] += int(meta.get("new") or 0) + int(meta.get("updated") or 0)
    out["by_source"] = dict(out["by_source"])
    out["lists"] = dict(out["lists"].most_common(3))
    return out


def summarize_deals(rows: list[dict], start: datetime, end: datetime) -> dict:
    made = [d for d in rows if (ts := parse_ts(d.get("created"))) and start <= ts < end]
    return {"logged": len(made), "by_type": dict(Counter(str(d.get("deal_type") or "other") for d in made))}


def snapshot(boards: list[dict], overrides: dict[str, str]) -> list[dict]:
    """Live counts on every board the account has, in its own board order; open cards only (lost,
    dead, closed and fell-through phases left out). Boards with no open cards are skipped."""
    out = []
    for b in sorted(boards, key=lambda b: b.get("order") or 0):
        phases = [{"title": p["title"], "count": int(p.get("count") or 0), "role": phase_role(p["title"], overrides)}
                  for p in b.get("columns") or []]
        open_phases = [p for p in phases if p["role"] not in OPEN_ROLES_EXCLUDED]
        total = sum(p["count"] for p in open_phases)
        if total:
            out.append({"board": b["title"], "open": total,
                        "phases": [{"title": p["title"], "count": p["count"]} for p in open_phases if p["count"]]})
    return out


# ── DataSift pulls ────────────────────────────────────────────────────────────

class Puller:
    def __init__(self, account: Account | None = None) -> None:
        self.account = account or Account()
        self.calls = 0
        self.errors: list[str] = []
        self.failed: set[str] = set()      # reads that errored: reported as unavailable, never as zero
        self.incomplete: set[str] = set()  # list reads that hit max_list_pages before the end
        self.max_list_pages = 100

    def get(self, path: str, params: dict | None = None) -> Any:
        self.calls += 1
        return self.account.request("/api/internal/" + path, params=params)

    @staticmethod
    def rows(got: Any) -> list[dict]:
        if isinstance(got, list):
            return got
        return (got or {}).get("results") or (got or {}).get("data") or []

    def log(self, start: datetime, end: datetime, max_pages: int, types: list[str] = LOG_TYPES,
            include_property: bool = False) -> tuple[list[dict], bool]:
        """Every event of these types in [start, end), newest first. Stops early if the route ignores the time filter."""
        must = {"timestamp": [zulu(start), zulu(end)], "any_event_type": types}
        out, cursor = [], ""
        for _ in range(max_pages):
            params = {"query": json.dumps({"must": must}), "limit": 100}
            if include_property:
                params["include_property"] = "true"
            if cursor:
                params["cursor"] = cursor
            got = self.get("property/logs/", params)
            rows = self.rows(got)
            out.extend(rows)
            cursor = (got or {}).get("next_cursor") or "" if isinstance(got, dict) else ""
            oldest = parse_ts(rows[-1].get("timestamp")) if rows else None
            if not cursor or not rows or (oldest and oldest < start):
                return out, False
        return out, True

    def uploads(self, start: datetime) -> list[dict]:
        out = []
        for page in range(self.max_list_pages):
            got = self.get("activity/", {"type": "upload", "limit": 100, "offset": page * 100, "ordering": "-created"})
            rows = self.rows(got)
            out.extend(rows)
            oldest = parse_ts(rows[-1].get("created")) if rows else None
            if not rows or (oldest and oldest < start) or len(out) >= int((got or {}).get("count") or 0):
                return out
        self._capped("uploads")
        return out

    def deals(self) -> list[dict]:
        out = []
        for page in range(self.max_list_pages):
            got = self.get("deal/", {"limit": 200, "offset": page * 200})
            rows = self.rows(got)
            out.extend(rows)
            if not rows or len(out) >= int((got or {}).get("count") or 0):
                return out
        self._capped("deals")
        return out

    def _capped(self, label: str) -> None:
        self.incomplete.add(label)
        self.errors.append(f"{label}: stopped after {self.max_list_pages} pages; the total shown is a minimum")

    def boards(self) -> list[dict]:
        out = []
        for b in self.rows(self.get("siftline/board/", {"limit": 50})):
            cols = self.rows(self.get(f"siftline/board/{b['uuid']}/column/", {"limit": 50}))
            for c in cols:
                got = self.get(f"siftline/board/column/{c['uuid']}/card/", {"limit": 1})
                c["count"] = (got or {}).get("count") if isinstance(got, dict) else 0
            out.append({"uuid": b["uuid"], "title": b.get("title") or "", "order": b.get("order") or 0, "columns": cols})
        return out

    def users(self) -> list[dict]:
        return self.rows(self.get("account/user/", {"offset": 0, "limit": 999}))

    def board_owners(self, boards: list[dict], overrides: dict[str, str]) -> dict[str, str]:
        """owner uuid → department ('Lead Management', 'Acquisitions', 'Transactions / Dispo') from open cards."""
        out: dict[str, str] = {}
        for b in boards:
            dept = board_department(b.get("title"))
            if not dept:
                continue
            for c in b.get("columns") or []:
                if not int(c.get("count") or 0) or phase_role(c.get("title"), overrides) in OPEN_ROLES_EXCLUDED:
                    continue
                for page in range(15):
                    got = self.get(f"siftline/board/column/{c['uuid']}/card/", {"limit": 100, "offset": page * 100})
                    rows = self.rows(got)
                    for card in rows:
                        prop = card.get("prop") if isinstance(card.get("prop"), dict) else {}
                        ow = prop.get("owner")
                        ouid = str(ow.get("uuid") if isinstance(ow, dict) else (ow or "")).strip()
                        if ouid and DEPT_PRIORITY.get(dept, 0) > DEPT_PRIORITY.get(out.get(ouid, ""), -1):
                            out[ouid] = dept
                    if len(rows) < 100:
                        break
        return out

    def owner_details(self, owners: list[str]) -> tuple[dict[str, str], dict[str, int], set[str]]:
        """Read owner/{uuid}/ once per owner: (phone_now, owner_attempts, exhausted_owners)."""
        phone_now: dict[str, str] = {}
        attempts: dict[str, int] = {}
        exhausted: set[str] = set()
        failed = 0
        for owner in owners:
            try:
                got = self.get(f"owner/{owner}/")
            except CRMError:
                failed += 1
                continue
            if not isinstance(got, dict):
                continue
            attempts[owner] = int(got.get("predictivecall_attempts") or 0)
            statuses = []
            for ph in got.get("phones") or []:
                if not isinstance(ph, dict):
                    continue
                number = digits(ph.get("number"))
                st = str(ph.get("status") or "").upper()
                if number:
                    phone_now[number] = st
                    statuses.append(st)
            if statuses and all(s in (WRONG_STATES | {"DEAD"}) for s in statuses):
                exhausted.add(owner)
        if failed:
            self.errors.append(f"owner details: {failed} owner record(s) couldn't be read")
        return phone_now, attempts, exhausted

    def safe(self, label: str, fn, default):
        try:
            return fn()
        except CRMError as e:
            self.failed.add(label)
            self.errors.append(f"{label}: {str(e)[:160]}")
            return default


# ── rendering ─────────────────────────────────────────────────────────────────

def fmt_hms(sec: int) -> str:
    h, r = divmod(int(sec), 3600)
    m, _ = divmod(r, 60)
    return f"{h}h{m:02d}m" if h else f"{m}m"


def num(n: int, word: str, plural: str = "") -> str:
    """1,250 records / 1 contract / 2 contracts."""
    return f"{n:,} {word if n == 1 else (plural or word + 's')}"


def pct(n: int, d: int) -> str:
    return f"{n / d * 100:.1f}%" if d else "n/a"


def fmt_day(iso: str) -> str:
    d = date.fromisoformat(iso)
    return f"{d.strftime('%a')}, {d.strftime('%b')} {d.day}"


def window_title(w: dict) -> str:
    if w["from"] == w["to"]:
        return fmt_day(w["from"])
    return f"{fmt_day(w['from'])} to {fmt_day(w['to'])}"


def delta(now: int, before: int | None) -> str:
    if before is None or now == before == 0:
        return ""
    diff = now - before
    return f" ({'+' if diff >= 0 else ''}{diff})"


def contact(t: dict) -> dict:
    """A contact = a correct number, or a person moved the record to a sales status; one per owner."""
    return {"records_dialed": len(t["records"]), "records_contacted": len(t["reached"]),
            "dialed_and_contacted": len(t["reached"] & t["records"]), "records_worked": len(t["worked"])}


def who_label(who: str, res: dict, roster: dict) -> str:
    r = roster.get(who) or {}
    name = r.get("name") or res["names"].get(who, who)
    return f"{name} ({r['role']})" if r.get("role") else name


# One list decides who did work, what their team line shows and what the model sees.
PERSON_FIELDS = (("conversations", "convo"), ("inbound_answered", "inbound call answered", "inbound calls answered"),
                 ("correct_numbers", "correct #", "correct #s"), ("leads", "lead"),
                 ("records_moved", "record moved", "records moved"), ("offers", "offer"), ("contracts", "contract"),
                 ("sms_sent", "text sent", "texts sent"), ("tasks_done", "task"))
ACTIVITY = ("dials", *(f for f, *_ in PERSON_FIELDS))


def person_line(name: str, c: dict, floor: int) -> str:
    """floor = the dial floor for the whole window (per workday x workdays); 0 means no flag."""
    bits = []
    if c["dials"]:
        below = f" (below {floor:,})" if floor and c["dials"] < floor else ""
        bits.append(num(c["dials"], "dial") + below)
    for field, *words in PERSON_FIELDS:
        if c[field]:
            bits.append(num(c[field], *words))
    return f"- {name}: " + " · ".join(bits)


GLANCE = (("dials", "dial", ""), ("conversations", "convo", ""), ("correct_numbers", "correct #", "correct #s"),
          ("leads", "new lead", ""), ("offers", "offer", ""), ("contracts", "contract", ""))


COMPARE_FUNNEL = {"unqualified", "qualified", "not_interested"}


def render_section(res: dict, uploads: dict | None, deals: dict | None, cfg: dict, *, title: str, roster: dict | None,
                   compare: dict | None = None, compare_uploads: dict | None = None,
                   complete: bool = True) -> list[str]:
    """uploads, deals or roster None = that read failed: say unavailable, never zero.
    complete False = the period's activity log was cut off: no deltas, idle lists or below-floor flags."""
    t, bench = res["totals"], cfg["benchmarks"]
    if not complete:
        compare = None
    ct = compare["totals"] if compare else {}
    lines = [title]
    glance = [num(t[k], *words) + delta(t[k], ct.get(k) if compare else None) for k, *words in GLANCE]
    if uploads is None:
        glance.append("uploads unavailable")
    else:
        glance.append(num(uploads["new"], "record") + " uploaded"
                      + delta(uploads["new"], compare_uploads["new"] if compare_uploads else None))
    lines.append(" · ".join(glance))
    lines.append("")

    lines.append("MARKETING IN")
    if uploads is None:
        lines.append("- Records uploaded: unavailable (the upload read failed)")
    elif uploads["files"]:
        src = " · ".join(f"{k} {v:,}" for k, v in uploads["by_source"].items())
        lines.append(f"- Records uploaded: {uploads['new']:,} new · {uploads['updated']:,} updated · "
                     f"{uploads['duplicated'] + uploads['skipped']:,} skipped ({num(uploads['files'], 'upload')}: {src})")
        if uploads["lists"]:
            lines.append("- Into: " + " · ".join(f"{k} ({v:,})" for k, v in uploads["lists"].items()))
        if uploads["in_progress"]:
            lines.append(f"- Still processing: {uploads['in_progress']} upload(s)")
    else:
        lines.append("- Records uploaded: 0")
    if uploads is not None and uploads.get("complete") is False:
        lines.append("- Uploads: not every page was read, so these are at least the totals shown")
    lines.append(f"- Texts: {t['sms_sent']:,} out · {t['sms_received']:,} in")
    lines.append("")

    lines.append("PHONES")
    if t["dials"] or t["inbound_answered"] or t["inbound_missed"]:
        lines.append(f"- Dials {t['dials']:,} · answered {t['answered']:,} ({pct(t['answered'], t['dials'])}) · "
                     f"convos 60s+ {t['conversations']:,} · 2 min+ {t['meaningful_conversations']:,}")
        from_dials = (res.get("phones") or {}).get("correct_from_dials", 0)
        lines.append(f"- Correct numbers {t['correct_numbers']:,} ({from_dials:,} from dials, "
                     f"{pct(from_dials, t['dials'])} of dials) · "
                     f"wrong {t['wrong_numbers']:,} · dead {t['dead_numbers']:,} · DNC {t['dnc_numbers']:,}")
        lines.append(f"- Talk time {fmt_hms(t['talk_seconds'])} · inbound {t['inbound_answered']} answered, "
                     f"{t['inbound_missed']} missed")
        lines += phone_lines(res.get("phones"))
    elif not complete:
        lines.append("- The activity log was cut off, so there are no call totals to report.")
    else:
        lines.append("- No calls logged in DataSift. Either nobody dialed or the dialer isn't logging to DataSift.")
    lines.append("")

    def d(field: str) -> str:
        return delta(t[field], ct.get(field) if compare else None)

    lines.append("SALES FUNNEL")
    lines.append(f"- New leads {t['leads']}{d('leads')} · unqualified {t['unqualified']}{d('unqualified')} · "
                 f"qualified {t['qualified']}{d('qualified')}: cold {t['qualified_cold']} · "
                 f"warm {t['qualified_warm']} · hot {t['qualified_hot']}")
    if t["warmed"] or t["cooled"]:
        lines.append(f"- Temperature: warmed up {t['warmed']} · cooled down {t['cooled']}")
    lines.append(f"- Not interested {t['not_interested']}{d('not_interested')} · lead to ghosting {t['to_ghosting']} · "
                 f"lead to dead {t['to_dead']} · lost deal {t['lost_deals']}")
    send_back = f" · send back to LM {t['send_back_lm']}" if t["send_back_lm"] else ""
    lines.append(f"- Sent to acquisitions {t['to_acquisitions']} · appointments {t['appointments']}{send_back}")
    lines.append(f"- Offers made {t['offers']} · accepted {t['offers_accepted']} · rejected {t['offers_rejected']}")
    lines.append(f"- Under contract {t['contracts']} · closed {t['closed']} · fell through {t['fell_through']}")
    if deals is None:
        lines.append("- Deals logged: unavailable (the deal read failed)")
    elif deals["logged"]:
        at_least = "at least " if deals.get("complete") is False else ""
        lines.append(f"- Deals logged {at_least}{deals['logged']} ("
                     + ", ".join(f"{k} {v}" for k, v in deals["by_type"].items()) + ")")
    elif deals.get("complete") is False:
        lines.append("- Deals logged: not every page was read")
    lines.append(f"- Tasks completed {t['tasks_done']} · went overdue {t['tasks_overdue']}")
    lines.append("")

    people = [(who, c) for who, c in res["people"].items() if who not in (UNATTRIBUTED, AUTOMATION)
              and any(c[f] for f in ACTIVITY)]
    floor = bench["dials_floor_per_caller"] * workdays(res["window"]) if complete else 0
    idle = idle_names(res, roster, cfg) if complete and roster is not None and workdays(res["window"]) else []
    roster = roster or {}
    auto = res["people"].get(AUTOMATION)
    auto_bits = [num(auto[f], *w) for f, *w in PERSON_FIELDS if auto[f]] if auto else []
    if people or idle or auto_bits:
        lines.append("TEAM" + (f" (dial floor {floor:,})" if floor and any(c["dials"] for _, c in people) else ""))
        people.sort(key=lambda kv: (-kv[1]["dials"], -kv[1]["tasks_done"]))
        for who, c in people[:8]:
            lines.append(person_line(who_label(who, res, roster), c, floor))
        if len(people) > 8:
            lines.append(f"- +{len(people) - 8} more")
        if auto_bits:
            lines.append("- Automations: " + " · ".join(auto_bits))
        if idle:
            lines.append("- Nothing logged: " + ", ".join(idle))
        lines.append("")

    reach = contact(t)
    if t["dials"] or reach["records_contacted"]:
        lines.append("PACE")
        if reach["records_dialed"]:
            lines.append(f"- Contact rate: {pct(reach['dialed_and_contacted'], reach['records_dialed'])} "
                         f"({reach['dialed_and_contacted']:,} of {num(reach['records_dialed'], 'record')} dialed "
                         f"got a correct number or a sales status)")
        if reach["records_contacted"]:
            lines.append(f"- Records contacted: {reach['records_contacted']:,} · "
                         f"moved to a sales status: {reach['records_worked']:,}")
        if t["dials"]:
            from_dials = (res.get("phones") or {}).get("correct_from_dials", 0)
            dpc = f"{t['dials'] / from_dials:.1f}" if from_dials else "n/a"
            dpl = f"{t['dials'] / t['leads']:.0f}" if t["leads"] else "n/a"
            lines.append(f"- Dials per correct number: {dpc} (phone-scored ~{bench['dials_per_correct_scored']}, "
                         f"blind ~{bench['dials_per_correct_blind']}) · dials per new lead: {dpl}")
        ce = (res.get("phones") or {}).get("correct_effort") or {}
        if ce.get("prospects"):
            lines.append(f"- To correct # (in this period): avg {ce['avg_dials']} dials · "
                         f"{ce['avg_numbers']} numbers per prospect ({ce['prospects']} prospects)")
        lines.append("")
    return lines


PHONE_ORDER = ("CORRECT", "CORRECT_DNC", "NO_ANSWER", "WRONG", "WRONG_DNC", "DEAD", "DNC", "UNKNOWN", NO_CHANGE)


def outcome_text(outcomes: dict[str, int]) -> str:
    keys = [k for k in PHONE_ORDER if outcomes.get(k)] + sorted(k for k in outcomes if k not in PHONE_ORDER)
    return " · ".join(f"{PHONE_LABELS.get(k, k.lower().replace('_', ' '))} {outcomes[k]:,}" for k in keys)


def phone_lines(ph: dict | None) -> list[str]:
    """First-time vs follow-up dials and where those numbers' statuses landed."""
    if not ph:
        return []
    lines = []
    for key, label in (("first", "First-time dials"), ("followup", "Follow-up dials")):
        b = ph[key]
        if b["dials"]:
            lines.append(f"- {label} {b['dials']:,} to {num(b['numbers'], 'number')}: {outcome_text(b['outcomes'])}")
    if ph["unread"]["dials"]:
        lines.append(f"- Not sorted: {num(ph['unread']['dials'], 'dial')} (the number's status couldn't be read)")
    if ph.get("by_dept"):
        lines.append("- By department: " + " · ".join(f"{k} {v:,}" for k, v in ph["by_dept"].items()))
    elif ph.get("by_dept") is None and (ph["first"]["dials"] or ph["followup"]["dials"] or ph["unread"]["dials"]):
        lines.append("- By department: unavailable (board ownership couldn't be read)")
    if ph.get("attempts"):
        bits = [f"{a['label']}: {a['prospects']} prospects, {a['dials']} dials, {a['correct']} correct"
                for a in ph["attempts"]]
        lines.append("- By call attempt: " + " · ".join(bits))
    if ph.get("double_taps") or ph.get("triple_taps"):
        lines.append(f"- Double taps {ph.get('double_taps', 0):,} · triple taps {ph.get('triple_taps', 0):,}")
    if ph.get("exhausted"):
        lines.append(f"- Fully exhausted prospects: {ph['exhausted']:,} (all phones dead or wrong)")
    if ph["marked_without_dial"]:
        lines.append(f"- Marked without a dial: {outcome_text(ph['marked_without_dial'])}")
    return lines


def idle_names(res: dict, roster: dict, cfg: dict) -> list[str]:
    """Active users on the account with nothing in the log for the window."""
    excluded = {str(e).lower() for e in cfg.get("excluded_users") or []}
    busy = {who for who, c in res["people"].items() if any(c[f] for f in ACTIVITY)}
    return sorted(r["name"] for email, r in roster.items() if r["active"] and email not in excluded and email not in busy)


TREND_FIELDS = ("dials", "conversations", "correct_numbers", "leads", "offers", "contracts")


def render_trend(res: dict) -> list[str]:
    """One row a day up to 10 days; longer periods roll up to one row a week (Mon to Sun)."""
    start, end = date.fromisoformat(res["window"]["from"]), date.fromisoformat(res["window"]["to"])
    weekly = (end - start).days + 1 > 10
    buckets: dict[date, dict] = {}
    d = start
    while d <= end:
        key = d - timedelta(days=d.weekday()) if weekly else d
        row = res["daily"].get(d.isoformat()) or blank()
        bucket = buckets.setdefault(key, {f: 0 for f in TREND_FIELDS})
        for f in TREND_FIELDS:
            bucket[f] += row[f]
        d += timedelta(days=1)
    lines = ["WEEK BY WEEK" if weekly else "DAY BY DAY",
             f"{'Week of' if weekly else 'Day'} · dials · convos · correct · leads · offers · contracts"]
    for key, b in buckets.items():
        label = f"{key.strftime('%b')} {key.day}" if weekly else f"{key.strftime('%a %b')} {key.day}"
        lines.append(f"- {label}: " + " · ".join(f"{b[f]:,}" for f in TREND_FIELDS))
    lines.append("")
    return lines


def render_pipeline(snap: list[dict] | None, usage: dict) -> list[str]:
    lines = ["PIPELINE RIGHT NOW"]
    if snap is None:
        lines.append("- Board snapshot unavailable (the board read failed)")
    for b in snap or []:
        detail = " · ".join(f"{p['title'].split(' (')[0]} {p['count']}" for p in b["phases"])
        lines.append(f"- {b['board']}: {b['open']}" + (f" ({detail})" if detail else ""))
    if usage.get("allowance_left") is not None:
        lines.append(f"- Property usage left this month: {usage['allowance_left']:,} of {int(usage.get('limit') or 0):,}")
    return lines


HEADINGS = {"yesterday": "YESTERDAY", "today": "TODAY SO FAR", "last_7_days": "LAST 7 DAYS",
            "last_week": "LAST WEEK", "month_to_date": "MONTH TO DATE", "custom": "PERIOD"}


def render(result: dict, cfg: dict) -> str:
    name = cfg.get("account_name") or ""
    window = result["main"]["window"]
    kind = "Weekly Brief" if window["label"] == "last_week" else "Business Brief"
    lines = [f"{kind}{f' | {name}' if name else ''} | {window_title(window)}"]
    if result["callouts"]:
        lines += [f"> {c}" for c in result["callouts"]]
    lines.append("")
    compare = result.get("compare")
    vs = ""
    if compare:
        vs = " · vs the week before" if window["label"] == "last_week" else f" · vs {window_title(compare['window'])}"
    lines += render_section(result["main"], result["uploads"], result["deals"], cfg, roster=result["roster"],
                            compare=compare, compare_uploads=result.get("compare_uploads"),
                            complete=result.get("complete", True),
                            title=f"{HEADINGS.get(window['label'], 'PERIOD')} ({window_title(window)}){vs}")
    if window["from"] != window["to"]:
        lines += render_trend(result["main"])
    lines += render_pipeline(result["snapshot"], result["usage"])
    if result["api_errors"]:
        lines += ["", "Missing from this brief: " + "; ".join(result["api_errors"][:3])]
    return "\n".join(lines).strip()


def callouts_for(res: dict, cfg: dict, truncated: bool, uploads: dict | None) -> list[str]:
    t, out = res["totals"], []
    if truncated:
        out.append("The activity log was too long to read in full. Totals below are low.")
    if not truncated and not t["dials"] and res["window"]["label"] in ("yesterday", "today"):
        any_calls = t["inbound_answered"] or t["inbound_missed"]
        out.append("No outbound dials logged in DataSift for this period." if any_calls
                   else "No calls logged in DataSift for this period.")
    if not truncated and t["dials"] >= cfg["benchmarks"]["dials_floor_per_caller"] and not t["leads"]:
        out.append(f"{t['dials']} dials and no new leads.")
    if t["tasks_overdue"]:
        out.append(f"{t['tasks_overdue']} tasks went overdue.")
    if uploads and uploads["in_progress"]:
        out.append(f"{uploads['in_progress']} upload(s) still processing.")
    return out


def team_payload(res: dict, roster: dict) -> list[dict]:
    rows = []
    for who, c in res["people"].items():
        if who in (UNATTRIBUTED, AUTOMATION) or not any(c[f] for f in ACTIVITY):
            continue
        rows.append({"name": who_label(who, res, roster), **{f: c[f] for f in ACTIVITY}})
    rows.sort(key=lambda r: (-r["dials"], -r["tasks_done"]))
    return rows[:10]


def public_totals(t: dict) -> dict:
    return ({k: v for k, v in t.items() if k not in SETS} | contact(t)
            | {"talk_time": fmt_hms(t["talk_seconds"])})


# ── run ───────────────────────────────────────────────────────────────────────

def load_config(path: Path = CONFIG_PATH) -> dict:
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    if path.is_file():
        user = json.loads(path.read_text(encoding="utf-8"))
        bench = {**cfg["benchmarks"], **(user.get("benchmarks") or {})}
        cfg.update(user)
        cfg["benchmarks"] = bench
    return cfg


def run_report(*, config: dict | None = None, period: str = "", day_from: str = "", day_to: str = "",
               weekly: bool | None = None, puller: Puller | None = None, now: datetime | None = None) -> dict:
    cfg = config or load_config()
    tz = ZoneInfo(cfg["timezone"])
    main_w, cmp_w = resolve_windows(cfg, period=period, day_from=day_from, day_to=day_to, weekly=weekly, now=now)
    p = puller or Puller()
    p.max_list_pages = int(cfg.get("max_list_pages") or 100)
    overrides = {norm(k): v for k, v in (cfg.get("phase_roles") or {}).items()}
    pages = int(cfg.get("max_log_pages") or 600)
    m_start, m_end = utc_bounds(main_w, tz)

    statuses = p.safe("statuses", lambda: [s.get("title") or "" for s in p.rows(p.get("status/", {"limit": 200}))], [])
    leads = lead_status_set(statuses, cfg.get("lead_statuses") or [])
    boards = p.safe("boards", p.boards, None)
    boards_ok = boards is not None
    boards = boards or []
    team_rows = p.safe("team", p.users, None)
    roster = roster_of(team_rows) if team_rows is not None else None
    columns = {str(c["uuid"]): (b["title"], c.get("title") or "") for b in boards for c in b["columns"]}

    def read_log(start: datetime, end: datetime) -> tuple[list[dict], bool]:
        # A call's answer can land up to ANSWER_JOIN after the dial, across the window edge.
        start, end = start - ANSWER_JOIN, end + ANSWER_JOIN
        rows, cut = p.log(start, end, pages)
        statuses_rows, status_cut = p.log(start, end, pages, types=STATUS_TYPES, include_property=True)
        return rows + statuses_rows, cut or status_cut

    events, truncated = read_log(m_start, m_end)
    deals_raw = p.safe("deals", p.deals, None)
    usage = p.safe("usage", lambda: p.account.usage_left(), {}) or {}

    main = count(events, main_w, tz, cfg, lead_statuses=leads, columns=columns)
    # Dialed owners: read owner/{uuid}/ for phone status (first-time vs follow-up), call attempts, and exhaustion.
    # Prioritize owners with unread phone statuses first, then remaining dialed owners up to max_phone_lookups.
    unread = main["phones"]["unread_owners"]
    dialed = main["phones"]["dialed_owners"]
    to_read = list(dict.fromkeys(unread + dialed))
    cap = int(cfg.get("max_phone_lookups") or 0)
    phone_now, owner_attempts, exhausted = p.owner_details(to_read[:cap]) if (to_read and cap) else ({}, {}, set())
    if not dialed:
        owner_dept = {}
    elif boards_ok:
        owner_dept = p.safe("board_owners", lambda: p.board_owners(boards, overrides), None)
    else:
        owner_dept = None
    if to_read:
        main = count(events, main_w, tz, cfg, lead_statuses=leads, columns=columns,
                     phone_now=phone_now, owner_dept=owner_dept, owner_attempts=owner_attempts,
                     exhausted_owners=exhausted)
    deals = None
    if deals_raw is not None:
        deals = {**summarize_deals(deals_raw, m_start, m_end), "complete": "deals" not in p.incomplete}
    result: dict[str, Any] = {
        "main": main,
        "deals": deals,
        "snapshot": snapshot(boards, overrides) if boards_ok else None,
        "usage": {k: usage.get(k) for k in ("usage", "limit", "allowance_left") if k in usage},
        "roster": roster,
        "complete": not truncated,
        "api_errors": p.errors,
    }
    upload_from = m_start
    cmp_ok = False
    if cmp_w:
        c_start, c_end = utc_bounds(cmp_w, tz)
        upload_from = c_start
        if truncated:
            p.errors.append("this period's log was cut off, so it isn't compared with the period before")
            cmp_ok = True  # upload deltas don't depend on the log
        else:
            cmp_events, cmp_truncated = read_log(c_start, c_end)
            if cmp_truncated:
                p.errors.append("the comparison period's log was too long to read in full; its +/- numbers are left out")
            else:
                result["compare"] = count(cmp_events, cmp_w, tz, cfg, lead_statuses=leads, columns=columns)
                cmp_ok = True
    uploads_raw = p.safe("uploads", lambda: p.uploads(upload_from), None)
    result["uploads"] = None
    if uploads_raw is not None:
        result["uploads"] = {**summarize_uploads(uploads_raw, m_start, m_end), "complete": "uploads" not in p.incomplete}
        if cmp_w and cmp_ok:
            result["compare_uploads"] = summarize_uploads(uploads_raw, c_start, c_end)
    result["callouts"] = callouts_for(main, cfg, truncated, result["uploads"])
    dashboard = render(result, cfg)
    known_roster = roster or {}
    nothing_logged = None
    if not truncated and roster is not None:
        nothing_logged = idle_names(main, roster, cfg) if workdays(main_w) else []

    out = {
        "ok": True,
        "exit_code": 0,
        "account": cfg.get("account_name") or "",
        "run_at": datetime.now(tz).strftime("%Y-%m-%d %H:%M %Z"),
        "period": main_w,
        "totals": public_totals(main["totals"]),
        "complete": not truncated,
        "unavailable": sorted(p.failed),
        "uploads": result["uploads"] if result["uploads"] is not None else {"available": False},
        "deals": result["deals"] if result["deals"] is not None else {"available": False},
        "team": team_payload(main, known_roster),
        "nothing_logged": nothing_logged,
        "dial_floor": None if truncated else cfg["benchmarks"]["dials_floor_per_caller"] * workdays(main_w),
        "phones": {k: v for k, v in main["phones"].items() if k not in ("unread_owners", "dialed_owners")},
        "pipeline": result["snapshot"] if result["snapshot"] is not None else {"available": False},
        "usage": result["usage"],
        "callouts": result["callouts"],
        "api_errors": p.errors,
        "api_calls": p.calls,
        "events_read": len(events),
        "dashboard": dashboard,
    }
    if result.get("compare"):
        out["compare"] = {"period": cmp_w, "totals": {k: v for k, v in public_totals(result["compare"]["totals"]).items()
                                                      if k in {g[0] for g in GLANCE} | COMPARE_FUNNEL
                                                      or k.startswith("records_")},
                          "records_uploaded": (result.get("compare_uploads") or {}).get("new")}
    return out


def failure_message(reason: str, local_date: str) -> str:
    return (f"Business Brief didn't run ({local_date}).\nReason: {reason}.\n"
            "No numbers reported, so nothing here is a guess.")


def run_safely(**kwargs) -> dict:
    cfg = kwargs.get("config") or load_config()
    kwargs["config"] = cfg
    today = datetime.now(ZoneInfo(cfg["timezone"])).strftime("%Y-%m-%d")
    try:
        return run_report(**kwargs)
    except ValueError as e:
        return {"ok": False, "exit_code": 1, "error": str(e), "dashboard": ""}
    except DataSiftAuthError as e:
        return {"ok": False, "exit_code": 2, "error": str(e), "dashboard": failure_message(f"DataSift auth: {e}", today)}
    except CRMError as e:
        return {"ok": False, "exit_code": 1, "error": str(e), "dashboard": failure_message(f"API error: {str(e)[:200]}", today)}


# ── selftest: invented events, no network ─────────────────────────────────────

def _fixture() -> tuple[list[dict], list[dict], list[dict]]:
    n = [0]

    def ev(et, ts, resource="", source="", author=None, owner_of_record="", **payload):
        n[0] += 1
        row = {"id": f"e{n[0]}", "event_type": et, "timestamp": ts, "resource": resource, "payload": payload,
               "source": source}
        if author:
            row["author_extra_info"] = author
        if owner_of_record:
            row["property"] = {"uuid": resource, "owner": {"uuid": owner_of_record}}
        return row

    def call(uuid, line, number, direction="outbound", duration=None, user=None):
        return {"uuid": uuid, "origin_number": line if direction == "outbound" else number,
                "destination_number": number if direction == "outbound" else line,
                "direction": direction, "duration": duration, "external_user": user or {}}

    def moved(board, old, new):
        return {"card": {"column": ["u-old", "u-new"]}, "extra_info": {"card": {"board": board, "column": [old, new]}}}

    amy = {"email": "amy@example.com", "first_name": "Amy", "last_name": "Caller"}
    bo = {"email": "bo@example.com", "first_name": "Bo", "last_name": "Closer"}
    adm = {"email": "admin@example.com", "name": "Admin"}
    L1, L2 = "8650000001", "8650000002"
    events = [
        ev(MADE, "2026-07-06 14:00:00", "o1", call=call("c1", L1, "5550000101")),
        ev(ANSWERED, "2026-07-06 14:00:40", "o1", call=call("c1", L1, "5550000101", duration=130, user=amy)),
        ev(MADE, "2026-07-06 14:05:00", "o2", call=call("c2", L1, "5550000102")),
        ev(NOANSWER, "2026-07-06 14:05:30", "o2", call=call("c2", L1, "5550000102")),
        ev(MADE, "2026-07-06 15:00:00", "o3", call=call("c3", L2, "5550000103", user=bo)),
        ev(ANSWERED, "2026-07-06 15:00:20", "o3", call=call("c3", L2, "5550000103", duration=70, user=bo)),
        ev(MADE, "2026-07-06 16:30:00", "o6", call=call("c6", L2, "5550000106", user=adm)),
        ev(RECEIVED, "2026-07-06 17:00:00", "o1", call=call("c7", L1, "5550000101", "inbound", 45)),
        ev(PHONE_STATUS, "2026-07-06 14:01:00", "o1", owner={"phone": "+1 (555) 000-0101", "status": ["UNKNOWN", "CORRECT"]}),
        # p1 belongs to owner o2 (dialed, no answer): the status change is the contact, not a long call.
        ev(PROPERTY_STATUS, "2026-07-06 14:02:00", "p1", author=amy, owner_of_record="o2",
           property={"status": ["prospecting", "new_lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 18:00:00", "p1", author=amy, owner_of_record="o2",
           property={"status": ["new_lead", "hot lead"]}),
        # Live sequence rows carry the author who built the sequence: still Automations.
        ev(PROPERTY_STATUS, "2026-07-06 15:01:00", "p3", source="sequence", author=amy,
           property={"status": ["prospecting", "not_interested"]}),
        # A bulk edit into a lead status is not a lead and not a record worked.
        ev(PROPERTY_STATUS, "2026-07-06 15:30:00", "p5", source="bulk", author=amy, property={"status": ["prospecting", "new_lead"]}),
        # Lead to acquisitions, then an offer, then accepted, then under contract: one offer, one contract.
        ev(CARD_MOVED, "2026-07-06 18:05:00", "p1", author=amy, **moved("Lead Management", "HOT Leads (Qualified)", "Send to Acquisitions")),
        ev(CARD_CREATED, "2026-07-06 18:06:00", "p1", source="sequence",
           card={"column": "u-mo"}, extra_info={"card": {"board": "Acquisitions", "column": "Appointment / Make Offer"}}),
        ev(CARD_MOVED, "2026-07-06 19:00:00", "p1", author=bo, **moved("Acquisitions", "Appointment / Make Offer", "Offer Follow-Up")),
        ev(CARD_MOVED, "2026-07-06 20:00:00", "p1", author=bo, **moved("Acquisitions", "Offer Follow-Up", "Offer Accepted")),
        ev(CARD_MOVED, "2026-07-06 20:30:00", "p1", author=bo, **moved("Acquisitions", "Offer Accepted", "Under Contract")),
        # A second record goes straight to rejected: still one offer.
        ev(CARD_MOVED, "2026-07-06 19:30:00", "p2", author=bo, **moved("Acquisitions", "Appointment / Make Offer", "Offer Rejected")),
        ev(TASK_DONE, "2026-07-06 16:00:00", "p1", author=amy, task={"title": "Call New Lead", "event_type": "task"}),
        ev(TASK_DONE, "2026-07-06 16:10:00", "p2", author=bo, task={"title": "Walkthrough", "event_type": "appointment"}),
        ev(TASK_OVERDUE, "2026-07-06 21:00:00", "p4", task={"title": "COLD Follow-Up"}),
        # o2's number: first-time dial lands on no answer, the follow-up dial lands on wrong.
        ev(PHONE_STATUS, "2026-07-06 14:05:40", "o2", source="smrtphone",
           owner={"phone": "5550000102", "status": ["UNKNOWN", "NO_ANSWER"]}),
        ev(MADE, "2026-07-06 16:00:00", "o2", call=call("c10", L1, "5550000102", user=amy)),
        ev(NOANSWER, "2026-07-06 16:00:30", "o2", call=call("c10", L1, "5550000102")),
        ev(PHONE_STATUS, "2026-07-06 16:01:00", "o2", owner={"phone": "5550000102", "status": ["NO_ANSWER", "WRONG"]}),
        # Marked wrong without a dial; an upload's blank status is not a status change.
        ev(PHONE_STATUS, "2026-07-06 17:30:00", "o9", owner={"phone": "5550000199", "status": ["UNKNOWN", "WRONG"]}),
        ev(PHONE_STATUS, "2026-07-06 17:40:00", "o8", source="upload", owner={"phone": "5550000198", "status": [None, "UNKNOWN"]}),
        # The funnel: unqualified, qualified cold, warmed up, then ghosting; dead, cooled and lost from a lead.
        ev(PROPERTY_STATUS, "2026-07-06 19:10:00", "p6", property={"status": ["new_lead", "No Contact New Lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 19:20:00", "p6", property={"status": ["No Contact New Lead", "Cold Lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 19:30:00", "p6", property={"status": ["Cold Lead", "Warm Lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 19:40:00", "p6", property={"status": ["Warm Lead", "Ghosting Lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 19:15:00", "p7", property={"status": ["Warm Lead", "Dead Lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 19:16:00", "p8", property={"status": ["Hot Lead", "Warm Lead"]}),
        ev(PROPERTY_STATUS, "2026-07-06 19:17:00", "p9", property={"status": ["Warm Lead", "lost_deal"]}),
        # Next day (Eastern): outside a one-day window.
        ev(MADE, "2026-07-07 14:00:00", "o1", call=call("c8", L1, "5550000101", user=amy)),
        # Same weekday a week earlier: the comparison day.
        ev(MADE, "2026-06-29 14:00:00", "o1", call=call("c9", L1, "5550000101", user=amy)),
    ]
    events.append(dict(events[0]))
    uploads = [
        {"created": "2026-07-06T15:00:00Z", "status": "complete", "attrs": {"upload_type": "sift_map", "lists": ["Probate"]},
         "meta": {"new": 150, "updated": 10, "duplicated": 2, "skipped": 1, "lists": ["Probate"]}},
        {"created": "2026-07-06T16:00:00Z", "status": "processing", "attrs": {"upload_type": "csv"},
         "meta": {"new": 40, "updated": 0, "duplicated": 0, "skipped": 0, "lists": []}},
        {"created": "2026-07-01T16:00:00Z", "status": "complete", "attrs": {}, "meta": {"new": 999}},
        {"created": "2026-06-29T16:00:00Z", "status": "complete", "attrs": {}, "meta": {"new": 100}},
    ]
    deals = [{"created": "2026-07-06T21:00:00Z", "deal_type": "wholesale"}, {"created": "2026-06-01T00:00:00Z", "deal_type": "flip"}]
    return events, uploads, deals


def selftest() -> int:
    tz = ZoneInfo("America/New_York")
    cfg = load_config(Path("__none__"))
    cfg["excluded_users"] = ["admin@example.com"]
    events, uploads, deals = _fixture()
    window = {"from": "2026-07-06", "to": "2026-07-06", "label": "yesterday"}
    leads = lead_status_set(["new_lead", "dead_lead", "qualified_lead"], [])
    res = count(events, window, tz, cfg, lead_statuses=leads)
    t, per, ph = res["totals"], res["people"], res["phones"]
    ph2 = count(events, window, tz, cfg, lead_statuses=leads, phone_now={"5550000103": "NO_ANSWER"})["phones"]
    start, end = utc_bounds(window, tz)
    up = summarize_uploads(uploads, start, end)
    dl = summarize_deals(deals, start, end)
    checks = [
        ("dials (admin out, duplicate once, next day out)", t["dials"], 4),
        ("answered", t["answered"], 2),
        ("conversations 60s+", t["conversations"], 2),
        ("Amy's dials (her line places the unnamed dial)", per["amy@example.com"]["dials"], 3),
        ("first-time dials: o1 and o2's first", (ph["first"]["dials"], ph["first"]["numbers"]), (2, 2)),
        ("first-time outcomes", ph["first"]["outcomes"], {"CORRECT": 1, "NO_ANSWER": 1}),
        ("follow-up dial after no answer lands on wrong", ph["followup"]["outcomes"], {"WRONG": 1}),
        ("a number with no status change is unread until the owner is read", ph["unread_owners"], ["o3"]),
        ("owner status sorts it as follow-up, no change", ph2["followup"]["outcomes"], {"WRONG": 1, NO_CHANGE: 1}),
        ("nothing left unread", ph2["unread"]["dials"], 0),
        ("marked without a dial (upload left out)", ph["marked_without_dial"], {"WRONG": 1}),
        ("wrong numbers", t["wrong_numbers"], 2),
        ("unqualified", t["unqualified"], 1),
        ("qualified: p1 hot, p6 cold", (t["qualified"], t["qualified_cold"], t["qualified_warm"], t["qualified_hot"]),
         (2, 1, 0, 1)),
        ("warmed up / cooled down", (t["warmed"], t["cooled"]), (1, 1)),
        ("lead to ghosting / dead, lost deal", (t["to_ghosting"], t["to_dead"], t["lost_deals"]), (1, 1, 1)),
        ("funnel stage: HOT Leads (Qualified)", funnel_stage("HOT Leads (Qualified)"), "hot"),
        ("funnel stage: Nurture New Lead", funnel_stage("Nurture New Lead"), "unqualified"),
        ("admin left out", "admin@example.com" in per, False),
        ("correct number credited to the caller", per["amy@example.com"]["correct_numbers"], 1),
        ("one lead for New Lead then Hot Lead (the bulk edit is not one)", t["leads"], 1),
        ("dead_lead is not a lead status", "dead lead" in leads, False),
        ("not interested by a sequence with an author", per[AUTOMATION]["not_interested"], 1),
        ("records dialed", contact(t)["records_dialed"], 3),
        ("dialed and contacted: o1 correct #, o2 via p1's status; o3's 70s call is not a contact",
         contact(t)["dialed_and_contacted"], 2),
        ("records contacted", contact(t)["records_contacted"], 2),
        ("records worked (person, not sequence or bulk)", contact(t)["records_worked"], 1),
        ("records moved credited to Amy", per["amy@example.com"]["records_moved"], 1),
        ("workdays in a weekend", workdays({"from": "2026-07-04", "to": "2026-07-05"}), 0),
        ("workdays in a week", workdays({"from": "2026-06-29", "to": "2026-07-05"}), 5),
        ("sent to acquisitions", t["to_acquisitions"], 1),
        ("offers: one per record", t["offers"], 2),
        ("offers credited to Bo", per["bo@example.com"]["offers"], 2),
        ("accepted", t["offers_accepted"], 1),
        ("rejected", t["offers_rejected"], 1),
        ("under contract", t["contracts"], 1),
        ("appointments from the appointment task", t["appointments"], 1),
        ("tasks completed", t["tasks_done"], 2),
        ("tasks overdue", t["tasks_overdue"], 1),
        ("inbound answered", t["inbound_answered"], 1),
        ("uploads in the window", up["files"], 2),
        ("records uploaded new", up["new"], 190),
        ("uploads still processing", up["in_progress"], 1),
        ("SiftMap share", up["by_source"].get("SiftMap"), 150),
        ("deals logged in the window", dl["logged"], 1),
        ("phase role: Appointment / Make Offer", phase_role("Appointment / Make Offer"), "to_acquisitions"),
        ("phase role: Pending In-Person", phase_role("Pending In-Person"), "appointment"),
        ("phase role: New Contract", phase_role("New Contract"), "contract"),
    ]
    bad = 0
    for label, got, want in checks:
        ok = got == want
        bad += 0 if ok else 1
        print(f"{'ok  ' if ok else 'FAIL'} {label}: {got!r}" + ("" if ok else f" (want {want!r})"))
    print(f"{len(checks) - bad} of {len(checks)} passed")
    return 1 if bad else 0


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Read-only business KPI brief from DataSift.")
    ap.add_argument("--period", choices=PERIODS, default="")
    ap.add_argument("--from", dest="day_from", default="")
    ap.add_argument("--to", dest="day_to", default="")
    ap.add_argument("--weekly", action="store_true", help="the Monday brief: all of last week, Monday to Sunday")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()
    if args.selftest:
        return selftest()
    result = run_safely(period=args.period, day_from=args.day_from, day_to=args.day_to,
                        weekly=True if args.weekly else None)
    if args.json:
        print(json.dumps({k: v for k, v in result.items() if k != "state"}, indent=2, default=str))
    else:
        print(result.get("dashboard") or result.get("error"))
        if result.get("ok"):
            print(f"\n[{result['api_calls']} API calls, {result['events_read']} events read]", file=sys.stderr)
    return 0 if result.get("ok") else int(result.get("exit_code") or 1)


if __name__ == "__main__":
    raise SystemExit(main())
