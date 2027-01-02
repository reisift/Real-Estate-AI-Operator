"""Installed skills → tools for Discord chat.

An agent gets a tool only when the skill folder is installed under
agents/<name>/.claude/skills/<skill>/ AND the skill has an adapter here.
Each skill picks its own model in SKILL.md frontmatter (`model.primary` / `model.fallback`),
written by `scripts/ab_test_skill.py --apply`. A skill without `model.primary` stays off.
"""
from __future__ import annotations

import dataclasses
import hashlib
import importlib.util
import json
import re
import sys
import threading
import time
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Callable

import yaml

from . import config, privacy, registry, state, timings, usage
from .registry import Agent, load_agents

_CLIENTS = Path(__file__).resolve().parents[1] / "clients"
if str(_CLIENTS) not in sys.path:
    sys.path.insert(0, str(_CLIENTS))

import skill_gate  # noqa: E402

MAX_RESULT_CHARS = 40_000


@dataclass
class Tool:
    name: str
    skill: str
    schema: dict
    run: Callable[[dict], dict]


def skill_frontmatter(agent: Agent, skill: str) -> dict:
    text = (agent.skills_dir / skill / "SKILL.md").read_text(encoding="utf-8")
    if not text.startswith("---"):
        return {}
    _, _, rest = text.partition("---")
    block, _, _ = rest.partition("\n---")
    return yaml.safe_load(block) or {}


def skill_models(agent: Agent, skill: str) -> list[str]:
    """The A/B winner, then only the current Sonnet. Never replay a retired fallback."""
    model = (skill_frontmatter(agent, skill).get("model") or {}) if skill else {}
    return list(dict.fromkeys((config.model_spec(model.get("primary")), config.model_spec())))


def is_routed(agent: Agent, skill: str) -> bool:
    """A skill is routed once scripts/ab_test_skill.py --apply has written `model.primary`."""
    try:
        return bool((skill_frontmatter(agent, skill).get("model") or {}).get("primary"))
    except (OSError, yaml.YAMLError):
        return False


def steps_allowed(agent: Agent) -> set[str]:
    """Skills a playbook skill may run as steps for this agent: installed, routed and adapted."""
    return {s for s in active_skills(agent) if s in _ADAPTERS}


_warned: set[tuple[str, str]] = set()


def active_skills(agent: Agent, *, require_routing: bool = True) -> list[str]:
    """Installed skills the agent may use. Unrouted skills stay off until they pass an A/B test."""
    skills = []
    for s in agent.installed_skills():
        if not agent.assigned(s):
            continue
        if require_routing and not is_routed(agent, s):
            if (agent.name, s) not in _warned:
                _warned.add((agent.name, s))
                print(
                    f"[skills] {agent.name}/{s} is OFF: no model.primary in SKILL.md. "
                    f"Run: python scripts/ab_test_skill.py {s} --apply (reference/models.md)",
                    file=sys.stderr,
                    flush=True,
                )
            continue
        skills.append(s)
    return skills


_modules: dict[Path, ModuleType] = {}
_imports = threading.RLock()


def _module_name(path: Path) -> str:
    """One name per file. Two skills can both have helper.py without sharing a module object."""
    skill = path.parent.parent.name.replace("-", "_")
    return f"skill_{skill}_{path.stem}"


def _park_script_dir(folder: str) -> None:
    """Keep the folder importable, behind the standard library.

    While a script loads, its folder is at the front of sys.path, same as
    `python script.py`. After that it sits at the end, so a file named json.py
    cannot replace the real json for the rest of the process.
    """
    while folder in sys.path:
        sys.path.remove(folder)
    sys.path.append(folder)


def _load_module(path: Path) -> ModuleType:
    # Multiple assignments can load adapters concurrently. sys.path is process-wide.
    with _imports:
        return _import_script(path)


def _import_script(path: Path) -> ModuleType:
    """Load a skill script the way `python script.py` would.

    importlib does not put the script's folder on sys.path, so `import helper`
    fails when helper.py sits next to the file. Every skill the gateway runs
    comes through here, including ones installed later.
    """
    path = path.resolve()
    cached = _modules.get(path)
    if cached is not None:
        return cached
    folder = str(path.parent)
    name = _module_name(path)
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    while folder in sys.path:
        sys.path.remove(folder)
    sys.path.insert(0, folder)
    try:
        spec.loader.exec_module(module)
    except Exception:
        sys.modules.pop(name, None)
        raise
    finally:
        _park_script_dir(folder)
    _modules[path] = module
    return module


def import_scripts(scripts_dir: Path) -> list[str]:
    """Import every script in a skill. Returns human-readable failures, does not raise."""
    if not scripts_dir.is_dir():
        return []
    failures = []
    for script in sorted(scripts_dir.rglob("*.py")):
        try:
            _load_module(script)
        except Exception as e:  # noqa: BLE001 — the caller prints this; a bad script must not abort the rest
            rel = script.relative_to(scripts_dir).as_posix()
            failures.append(f"{rel} does not import ({type(e).__name__}: {e})")
    return failures


def _record_lookup(agent: Agent) -> Tool:
    script = agent.skills_dir / "datasift-record-lookup" / "scripts" / "lookup.py"

    def run(args: dict) -> dict:
        address = (args.get("address") or "").strip() or None
        uuid = (args.get("uuid") or "").strip() or None
        if not address and not uuid:
            return {"found": False, "exit_code": 1, "error": "Pass an address or uuid."}
        lookup = _load_module(script)
        try:
            dossier, code = lookup.build_dossier(
                address,
                uuid,
                message_limit=int(args.get("messages") or 20),
                activity_limit=int(args.get("activity") or 25),
                include_raw=False,
            )
        except lookup.DataSiftAuthError as e:
            return {
                "found": False,
                "exit_code": 2,
                "error": "auth",
                "detail": str(e),
                "fix": "Set DATASIFT_API_KEY in .env (local) or Fly secrets.",
            }
        except lookup.CRMError as e:
            return {
                "found": False,
                "exit_code": 1,
                "error": "crm",
                "detail": str(e),
                "fix": f"Check the endpoint at {lookup.PORTAL_URL}",
            }
        return {"exit_code": code, **dossier}

    return Tool(
        name="datasift_record_lookup",
        skill="datasift-record-lookup",
        schema={
            "name": "datasift_record_lookup",
            "description": (
                "Read-only lookup of one property record in the operator's DataSift CRM. "
                "Returns owner, phones, status, assignee, tags, lists, pipeline cards, "
                "open tasks, message-board notes, custom fields, recent activity, "
                "duplicate matches, and an exit_code (0 found, 3 no match, 2 auth, 1 API error). "
                "Pass an address (street line is enough) or a CRM record uuid."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "Property address, e.g. '606 W Yukon St, Tampa, FL'"},
                    "uuid": {"type": "string", "description": "DataSift CRM property uuid (skips the address search)"},
                    "messages": {"type": "integer", "description": "Max message-board notes (default 20)"},
                    "activity": {"type": "integer", "description": "Max activity events (default 25)"},
                },
            },
        },
        run=run,
    )


def _compact_window(window: dict | None) -> dict | None:
    """Per-task no-call lists stay off the model payload; it gets the counts."""
    if not window:
        return None
    window = dict(window)
    no_call = window.pop("no_call", None) or []
    window.pop("closed_no_call", None)
    window["tasks_completed_no_call"] = len(no_call)
    window["tasks_completed_no_call_by_user"] = dict(Counter(x["by"] for x in no_call))
    return window


def _lead_kpi_qa(agent: Agent) -> Tool:
    script = agent.skills_dir / "lead-management-kpi-qa" / "scripts" / "kpi_qa.py"
    state_key = f"skill:{agent.name}:lead-management-kpi-qa:last"

    def run(args: dict) -> dict:
        kpi = _load_module(script)
        try:
            previous = state.get(state_key)
        except Exception as e:  # noqa: BLE001 — no kv_state yet: report without the +/- vs yesterday line
            print(f"[skills] {agent.name}: kv_state unavailable, skipping day-over-day ({type(e).__name__})", file=sys.stderr, flush=True)
            previous = None
        result = kpi.run_safely(previous=previous, config=kpi.load_config(script.parents[1] / "config.json"))
        attach_text = result.get("dashboard") or ""
        if not result.get("ok"):
            return {"ok": False, "exit_code": result.get("exit_code", 1), "error": result.get("error"),
                    "_attach_text": attach_text}
        try:
            state.put(state_key, result["state"])
        except Exception as e:  # noqa: BLE001
            print(f"[skills] {agent.name}: couldn't save day-over-day state ({type(e).__name__})", file=sys.stderr, flush=True)
        metrics = {
            **result["metrics"],
            "window": _compact_window(result["metrics"]["window"]),
            "saturday": _compact_window(result["metrics"].get("saturday")),
        }
        return {
            "ok": True,
            "exit_code": 0,
            "account": result["account"],
            "run_at": result["run_at"],
            "report_window": result["window"],
            "metrics": metrics,
            "callouts": result["callouts"],
            "fix_first": result["fix_first"],
            "patterns": result["flag_patterns"],
            "flagged_records": result["flagged_records"],
            "api_errors": result["api_errors"],
            "note": "The dashboard posts automatically under your reply, including every address that needs a fix. "
                    "Write only your summary: at most 4 sentences, under 700 characters, numbers "
                    "exactly as they appear here (no percentages or sums of your own).",
            "_attach_text": attach_text,
        }

    return Tool(
        name="lead_management_kpi_qa",
        skill="lead-management-kpi-qa",
        schema={
            "name": "lead_management_kpi_qa",
            "description": (
                "Read-only Lead Management KPI and QA report from DataSift: counts every lead on the "
                "Lead Management board by bucket, runs the STAB'M audit (status, task, assignee, boards, "
                "messages) on each, and scores yesterday's follow-up. Takes several minutes. Returns the "
                "metrics, callouts, top fixes and patterns; the dashboard posts automatically."
            ),
            "input_schema": {"type": "object", "properties": {}},
        },
        run=run,
    )


def _kpi_engine(agent: Agent) -> Tool:
    script = agent.skills_dir / "kpi-engine" / "scripts" / "kpi_engine.py"

    def run(args: dict) -> dict:
        engine = _load_module(script)
        result = engine.run_safely(
            config=engine.load_config(script.parents[1] / "config.json"),
            period=str(args.get("period") or "").strip(),
            day_from=str(args.get("from") or "").strip(), day_to=str(args.get("to") or "").strip(),
            weekly=True if args.get("weekly") else None,
        )
        attach_text = result.get("dashboard") or ""
        if not result.get("ok"):
            return {"ok": False, "exit_code": result.get("exit_code", 1), "error": result.get("error"),
                    "_attach_text": attach_text}
        keep = ("account", "run_at", "period", "complete", "unavailable", "totals", "uploads", "deals", "phones",
                "team", "nothing_logged", "dial_floor", "pipeline", "usage", "callouts", "api_errors", "compare")
        return {
            "ok": True,
            "exit_code": 0,
            **{k: result[k] for k in keep if k in result},
            "note": "The brief posts automatically under your reply. Write only your summary: at most 4 "
                    "sentences, under 700 characters, numbers exactly as they appear here (no percentages, "
                    "sums or differences of your own). Lead with what moved the business; name one thing to fix. "
                    "Anything marked available false or listed in unavailable couldn't be read: say so, never "
                    "call it zero. complete false means the activity log was cut off: totals are low.",
            "_attach_text": attach_text,
        }

    return Tool(
        name="kpi_engine",
        skill="kpi-engine",
        schema={
            "name": "kpi_engine",
            "description": (
                "Read-only business KPI brief from DataSift for the whole company: records uploaded, texts, "
                "dials, answer and conversation rates, correct numbers, first-time vs follow-up dials with the "
                "phone statuses they landed on, contact rate, the sales funnel (new leads, unqualified, qualified "
                "cold/warm/hot, not interested, lead to ghosting or dead, lost deals), sent to "
                "acquisitions, appointments, offers, contracts, closings, deals logged, tasks, one line per "
                "teammate with their account role, and the live pipeline on every board, each compared with "
                "the same days a week earlier. No arguments = yesterday, or all of last week (Mon to Sun) on "
                "the weekly day. Takes up to a few minutes on a busy account. The brief posts automatically."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "period": {"type": "string", "enum": ["yesterday", "today", "last_7_days", "last_week", "month_to_date"],
                               "description": "A named period. Omit for the scheduled brief."},
                    "from": {"type": "string", "description": "Start date YYYY-MM-DD (31 days max)."},
                    "to": {"type": "string", "description": "End date YYYY-MM-DD. Only with from."},
                    "weekly": {"type": "boolean", "description": "The weekly brief: all of last week, Monday to Sunday."},
                },
            },
        },
        run=run,
    )


def _hygiene_audit(agent: Agent, skill: str, script_name: str, tool_name: str, label: str) -> Tool:
    script = agent.skills_dir / skill / "scripts" / script_name

    def run(args: dict) -> dict:
        audit = _load_module(script)
        result = audit.run_safely(config=audit.load_config(script.parents[1] / "config.json"))
        attach_text = result.get("dashboard") or ""
        if not result.get("ok"):
            return {"ok": False, "exit_code": result.get("exit_code", 1), "error": result.get("error"),
                    "_attach_text": attach_text}
        return {
            "ok": True,
            "exit_code": 0,
            "board": result["board"],
            "run_at": result["run_at"],
            "cards": result["cards"],
            "flagged": result["flagged"],
            "phase_counts": result["phase_counts"],
            "flag_counts": result["flag_counts"],
            "fix_first": result["fix_first"],
            "api_errors": result["api_errors"],
            "note": "The dashboard posts automatically under your reply, including every address that needs a fix. "
                    "Write only your summary: at most 4 sentences, under 700 characters, numbers "
                    "exactly as they appear here (no percentages or sums of your own).",
            "_attach_text": attach_text,
        }

    return Tool(
        name=tool_name,
        skill=skill,
        schema={
            "name": tool_name,
            "description": (
                f"Read-only {label} board hygiene from DataSift. Checks every card against the default "
                "build and returns counts plus the first fixes. The dashboard, with every flagged "
                "address, posts automatically."
            ),
            "input_schema": {"type": "object", "properties": {}},
        },
        run=run,
    )


def _lm_hygiene_audit(agent: Agent) -> Tool:
    return _hygiene_audit(agent, "lm-hygiene-audit", "lm_hygiene.py", "lm_hygiene_audit", "Lead Management")


def _acq_hygiene_audit(agent: Agent) -> Tool:
    return _hygiene_audit(agent, "acq-hygiene-audit", "acq_hygiene.py", "acq_hygiene_audit", "Acquisitions")


def _account_ops(agent: Agent) -> Tool:
    ops = _load_module(agent.skills_dir / "datasift-account" / "scripts" / "account_ops.py")

    def run(args: dict) -> dict:
        action = (args.get("action") or "").strip()
        if not action:
            return {"ok": False, "exit_code": 1, "error": "Name the action. Use help to see them."}
        if args.get("commit") or args.get("confirm"):
            return {"ok": False, "exit_code": 4,
                    "error": "Nothing was sent. Shared account access can read and preview, never commit a CRM change."}
        values = args.get("args") or {}
        if isinstance(values, str):
            values = json.loads(values)
        if not isinstance(values, dict) or {"action", "commit", "confirm", "detail_opens_per_pull"} & set(values):
            return {"ok": False, "exit_code": 1,
                    "error": "Pass only the action's own values in args. Access limits cannot be overridden."}
        out = ops.run(
            action,
            commit=False,
            detail_opens_per_pull=getattr(agent, "detail_opens_per_pull", 1000),
            **values,
        )
        if out.get("exit_code") == 2:
            out["error"] = "DataSift rejected account access."
        elif not out.get("ok") and re.search(r"HTTP \d+|Network error", str(out.get("error"))):
            err = str(out.get("error"))
            # 400s name the bad filter key or title. The agent needs that to retry.
            out["error"] = err[:400] if "HTTP 400" in err else (
                "DataSift did not return a usable response. No result verified."
            )
        plan = out.get("result")
        if isinstance(plan, dict) and plan.get("commit") is False and "risk" in plan:
            plan.pop("confirm_code", None)
            plan["next"] = ("Over the per-pull limit. No detail opened. Size it with plan_batch instead."
                            if action == "map-detail"
                            else "Preview only. Only an installed specialist skill can perform a write.")
        return out

    return Tool(
        name="datasift_account",
        skill="datasift-account",
        schema={
            "name": "datasift_account",
            "description": (
                "Read the operator's DataSift account. A [write] only previews; this tool cannot commit CRM changes. "
                "? marks an optional value. Records, lists, tags, presets, and boards can be named by title or address. "
                f"map-detail: one call may open up to {getattr(agent, 'detail_opens_per_pull', 1000)} properties with no confirm code. "
                "Pass every id in that pull as property_id. The next call starts over. "
                "For more than that, call plan_batch: it quotes steps, usage and time, and runs in steps after "
                "the operator approves. Never split a pull by hand. Out of monthly usage still stops the pull "
                "unless Auto-use credits is on in Settings, then Credits. "
                "Actions by area:\n" + ops.menu()
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One action from the list, or help"},
                    "args": {"type": "object", "description": "The action's values, by name"},
                },
                "additionalProperties": False,
                "required": ["action"],
            },
        },
        run=run,
    )


def _doors_to_deal(agent: Agent) -> Tool:
    script = agent.skills_dir / "doors-to-deal" / "scripts" / "doors_to_deal.py"

    def run(args: dict) -> dict:
        result = _load_module(script).run_safely(
            county=str(args.get("county") or "").strip(), state=str(args.get("state") or "").strip())
        digest = result.pop("digest", None)
        if digest:
            result["_attach_text"] = digest
            result["note"] = (
                "The operator already sees the full digest, posted under your reply. Your whole reply is ONE sentence, "
                "under 200 characters. No list, no headings, no second paragraph. Do not call update_brain."
            )
        return result

    return Tool(
        name="doors_to_deal",
        skill="doors-to-deal",
        schema={
            "name": "doors_to_deal",
            "description": (
                "Doors to Deal: for one US county, which distressor combinations, zips, and neighborhoods take the "
                "fewest properties per investor sale over the last six months. Read-only, about a minute. The digest "
                "posts automatically. With no county, runs the default county."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string", "description": "County name, e.g. Pinellas"},
                    "state": {"type": "string", "description": "Two-letter state, e.g. FL"},
                },
            },
        },
        run=run,
    )


def _posted_block(result: dict) -> dict:
    """Keep the actual evidence for the owner even when Discord shows a compact note."""
    if not isinstance(result, dict) or result.get("ok") is False:
        return result
    note = result.get("board_note") or result.get("_attach_text")
    if not note:
        return result
    posted = bool((result.get("note_write") or {}).get("commit"))
    if posted:
        where = " and it is on the record message board"
    elif "note_write" in result and result["note_write"] is None:
        where = ". There is no CRM record, so it was not posted to a message board"
    else:
        where = ". It was not written to the message board"
    return {
        "ok": True,
        "address": result.get("address"),
        "posted_to_message_board": posted,
        "findings": {k: result[k] for k in (
            "crm_uuid", "property_id", "subject", "arv", "as_is", "wholesale", "market",
            "usable_count", "thin_market", "caveats", "charged", "recommended",
            "recommended_base", "recommended_buffered", "capex", "capex_costs", "capex_sources",
            "interior_plus_capex_add_on", "scenarios", "flags", "rehab_plan", "arv_source",
            "listings", "dom", "size_adjustment", "comp_analysis", "disclosure", "signals",
            "estimate_kind", "custom_sow", "search", "price_revision", "deal_terms", "interview_needed",
        ) if k in result},
        "note": (
            "The block under your reply is the message-board note"
            f"{where}. Your whole reply is ONE sentence, under 200 characters. "
            "Do not retype the numbers, the list, or the block."
        ),
        "_attach_text": note,
    }


def _keep_for_underwrite(address: str, part: str, result: dict) -> None:
    """A standalone comps or rehab run feeds the next underwrite on the same address."""
    try:
        import deal_packet

        deal_packet.save(address, part, result)
    except (ImportError, OSError, TypeError, ValueError):
        pass


def _real_estate_comping(agent: Agent) -> Tool:
    script = agent.skills_dir / "real-estate-comping" / "scripts" / "comps.py"

    def run(args: dict) -> dict:
        address = (args.get("address") or "").strip()
        if not address:
            return {"ok": False, "exit_code": 1, "error": "Pass an address."}
        comps = _load_module(script)
        post_note = args.get("post_note") is True and args.get("commit_note") is True
        commit_map = args.get("commit_map") is True
        with comps.Account.detail_budget(agent.detail_opens_per_pull if commit_map else 0):
            result = comps.run_safely(
                address, post_note=post_note, commit_map=commit_map, commit_note=post_note,
            )
        _keep_for_underwrite(address, "comps", result)
        return _posted_block(result)

    return Tool(
        name="real_estate_comping",
        skill="real-estate-comping",
        schema={
            "name": "real_estate_comping",
            "description": (
                "Comps for one address via DataSift SiftMap: ARV (flip resales), wholesale buy "
                "anchor (flip/wholesale/wholetail acquisitions), and classifier tags. Does not "
                "estimate rehab. Opening SiftMap detail needs commit_map=true (usage). "
                "Only a direct, explicitly approved board post sets both post_note and commit_note true. "
                "Otherwise the result stays in this conversation."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "Property address"},
                    "commit_map": {
                        "type": "boolean",
                        "description": "Spend property usage to open SiftMap detail",
                    },
                    "commit_note": {
                        "type": "boolean",
                        "description": "Post the comps summary to the CRM message board",
                    },
                    "post_note": {
                        "type": "boolean",
                        "description": "False when the underwrite playbook will post instead",
                    },
                },
                "required": ["address"],
            },
        },
        run=run,
    )


_TURN: ContextVar[dict | None] = ContextVar("trusted_turn", default=None)
_NOT_DIRECT = ("internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id", "read_only")


@contextmanager
def trusted_turn(payload: dict):
    """Who asked, from the authenticated task. Tool input can't name a reviewer or another account."""
    operator = str((payload or {}).get("operator_id") or "")
    direct = bool(operator) and not any((payload or {}).get(k) for k in _NOT_DIRECT)
    token = _TURN.set({"operator_id": operator, "direct": direct})
    try:
        yield
    finally:
        _TURN.reset(token)


def trusted() -> dict:
    return _TURN.get() or {}


class PriceBookUnavailable(RuntimeError):
    """The saved book couldn't be read. Never estimate on defaults in its place."""


def _price_account() -> str:
    """The connected DataSift account, as a one-way id. Never from tool input, never shown."""
    from throttle import account_id

    return account_id()


def _rehab_price_book_key(account: str | None = None) -> str:
    # One book per DataSift account, the same for reads, edits and estimates.
    return f"rehab:price_book:{(_price_account() if account is None else account) or 'none'}"


def _book_revision(pb: ModuleType, overrides: dict | None, account: str) -> str:
    """The prices and whose they are. Two accounts with the same prices still get different revisions,
    so a change previewed on one can't be saved to the other."""
    return hashlib.sha256(f"{account}:{pb.revision(overrides)}".encode()).hexdigest()[:16]


_HELD_BOOK = (
    "This connection has no saved rehab prices, and a saved price book is on file for another connection. "
    "Nothing was estimated. Reconnect the key that saved those prices, or approve starting this connection "
    "on the starter prices. Prices are never copied just because the operator or the machine is the same."
)


def _foreign_price_book(account: str) -> bool:
    """True when some other connection already saved a book. Never returns that book's prices."""
    prefix, mine = "rehab:price_book:", _rehab_price_book_key(account)
    try:
        found = state.keys(prefix)
    except Exception as exc:  # noqa: BLE001 — storage errors may carry connection details
        raise PriceBookUnavailable(
            "Couldn't read your saved rehab prices, so nothing was estimated. Try again in a minute."
        ) from exc
    for key in found:
        if key == mine or str(key).endswith(":none"):
            continue
        try:
            val = state.get(key)
        except Exception as exc:  # noqa: BLE001
            raise PriceBookUnavailable(
                "Couldn't read your saved rehab prices, so nothing was estimated. Try again in a minute."
            ) from exc
        if isinstance(val, dict):
            return True
    return False


def _load_rehab_overrides(account: str | None = None, *, hold: bool = False) -> dict | None:
    """None means no saved book yet (defaults apply). A failed read raises instead.
    hold=True stops an estimate when this connection has no book and another connection does."""
    account = _price_account() if account is None else account
    try:
        val = state.get(_rehab_price_book_key(account))
    except Exception as exc:  # noqa: BLE001 — storage errors may carry connection details
        raise PriceBookUnavailable(
            "Couldn't read your saved rehab prices, so nothing was estimated. Try again in a minute."
        ) from exc
    if val is None or isinstance(val, dict):
        if val is None and hold and _foreign_price_book(account or ""):
            raise PriceBookUnavailable(_HELD_BOOK)
        return val
    raise PriceBookUnavailable("Your saved rehab prices are unreadable, so nothing was estimated.")


_PRICE_EDITS = ("set", "set_tiers", "reset", "complete_interview", "skip_interview", "use_starter")


def _price_plan(pb: ModuleType, action: str, overrides: dict | None, args: dict, reviewer: str) -> dict:
    if action == "set":
        return pb.plan_set_items(overrides, args.get("updates") or [], reviewer=reviewer, source="chat",
                                 force_outlier=args.get("force_outlier") is True)
    if action == "set_tiers":
        return pb.plan_set_tiers(overrides, args.get("tier_updates") or {}, reviewer=reviewer, source="chat")
    if action == "reset":
        return pb.plan_reset(overrides, args.get("keys") or [])
    if action == "use_starter":
        if overrides is not None:
            return {"ok": False, "error": "This connection already has a price book. Nothing changed."}
        return {"ok": True, "next_overrides": {}, "changes": [{"key": "starter", "new": True}]}
    flag = "interview_completed" if action == "complete_interview" else "interview_skipped"
    return {"ok": True, "next_overrides": {**(overrides or {}), flag: True}, "changes": [{"key": flag, "new": True}]}


_ITEM_FIELDS = ("price", "material", "labor", "includes_labor", "unit", "ref_qty", "label", "category")
_DEAL_FIELDS = ("price",)


def _price_change(pb: ModuleType, action: str, plan: dict, overrides: dict | None, args: dict) -> object:
    """What the operator approves: effective before and after, ignoring bookkeeping and true no-ops."""
    before = pb.merge_price_book(overrides)
    after = pb.merge_price_book(plan.get("next_overrides"))
    if action == "set":
        return _book_rows(before, after)
    if action == "set_tiers":
        asked = args.get("tier_updates") or {}
        asked = asked if isinstance(asked, dict) else {}
        changed = {}
        for key in ("lipstick", "medium", "full_gut"):
            if not isinstance(asked.get(key), dict):
                continue
            row = _tier_row(key, before["tiers"][key], after["tiers"][key])
            if row:
                changed[key] = row
        for row in _book_rows(before, after):
            if row["key"] not in changed and row["key"] in after.get("tiers", {}):
                changed[row["key"]] = {
                    "old_per_sqft": row.get("old_price"), "new_per_sqft": row.get("new_price"),
                    "old_items": row.get("old_items"), "new_items": row.get("new_items"),
                    "items": row.get("new_items"),
                }
        return changed
    if action == "reset":
        keys = plan["reset"]
        whole = keys == "all" or (isinstance(keys, list) and "all" in keys)
        changes = _book_rows(before, after)
        if not whole and isinstance(keys, list):
            wanted = {str(key).strip().lower() for key in keys}
            # A keyed reset can also move derived tier rates. Keep those, plus the named rows.
            changes = [row for row in changes if row["key"] in wanted or row["key"] in (after.get("tiers") or {})]
        if whole:
            custom = {str(key) for key in ((overrides or {}).get("custom_items") or {})}
            changes = [row for row in changes if row["key"] not in custom]
            changes.extend(_reset_extras(overrides, after))
        return {"reset": plan["reset"], "changes": changes}
    return plan["changes"]


def _price_moved(action: str, change: object) -> bool:
    if action == "reset":
        return bool(isinstance(change, dict) and change.get("changes"))
    return bool(change)


def _same(left: object, right: object) -> bool:
    if left is None or right is None or isinstance(left, bool) or isinstance(right, bool):
        return left == right
    if isinstance(left, (int, float)) or isinstance(right, (int, float)):
        try:
            return float(left) == float(right)
        except (TypeError, ValueError):
            return left == right
    return left == right


def _fields_differ(old: dict, new: dict, fields: tuple[str, ...]) -> bool:
    return any(not _same(old.get(field), new.get(field)) for field in fields)


def _item_row(key: str, old: dict, new: dict) -> dict | None:
    if not isinstance(old, dict) or not isinstance(new, dict) or not _fields_differ(old, new, _ITEM_FIELDS):
        return None
    row = {"key": key, "old_price": old.get("price"), "new_price": new.get("price"),
           "unit": new.get("unit") or old.get("unit")}
    for field, before_key, after_key in (
        ("unit", "old_unit", "new_unit"), ("ref_qty", "old_ref_qty", "new_ref_qty"),
        ("includes_labor", "old_includes_labor", "new_includes_labor"),
        ("material", "old_material", "new_material"), ("labor", "old_labor", "new_labor"),
        ("label", "old_label", "new_label"), ("category", "old_category", "new_category"),
    ):
        if not _same(old.get(field), new.get(field)):
            row[before_key], row[after_key] = old.get(field), new.get(field)
    return row


def _tier_row(key: str, old: dict, new: dict) -> dict | None:
    old_items, new_items = list(old.get("items") or []), list(new.get("items") or [])
    if _same(old.get("per_sqft"), new.get("per_sqft")) and old_items == new_items:
        return None
    return {"key": key, "old_price": old.get("per_sqft"), "new_price": new.get("per_sqft"),
            "old_per_sqft": old.get("per_sqft"), "new_per_sqft": new.get("per_sqft"),
            "old_items": old_items, "new_items": new_items, "items": new_items}


def _book_rows(before: dict, after: dict) -> list[dict]:
    """Every estimate row that actually changes, including quantity and derived tier rates."""
    rows = []
    keys = [*(before.get("items") or {}), *(after.get("items") or {})]
    seen = set()
    for key in keys:
        if key in seen:
            continue
        seen.add(key)
        old, new = (before.get("items") or {}).get(key), (after.get("items") or {}).get(key)
        if not isinstance(old, dict) and isinstance(new, dict):
            old = {}
        if isinstance(old, dict) and not isinstance(new, dict):
            rows.append({"key": key, "ask": f"{str(key).replace('_', ' ')} removed",
                         "old_price": old.get("price"), "new_price": None})
            continue
        row = _item_row(key, old or {}, new or {})
        if row:
            rows.append(row)
    for key in [*(before.get("deal_defaults") or {}), *(after.get("deal_defaults") or {})]:
        if key in seen:
            continue
        seen.add(key)
        old, new = (before.get("deal_defaults") or {}).get(key) or {}, (after.get("deal_defaults") or {}).get(key) or {}
        if _fields_differ(old, new, _DEAL_FIELDS):
            rows.append({"key": key, "old_price": old.get("price"), "new_price": new.get("price"),
                         "unit": new.get("unit") or old.get("unit")})
    for key in ("lipstick", "medium", "full_gut"):
        row = _tier_row(key, (before.get("tiers") or {}).get(key) or {}, (after.get("tiers") or {}).get(key) or {})
        if row:
            rows.append(row)
    return rows


def _reset_extras(overrides: dict | None, starter: dict) -> list[dict]:
    """Non-price settings a full reset clears. Disclose them so a one-price yes cannot wipe them."""
    ov = overrides if isinstance(overrides, dict) else {}
    extras = []
    if ov.get("interview_completed") or ov.get("interview_skipped"):
        extras.append({"key": "interview", "ask": "interview back to needed"})
    ref, base = ov.get("reference_house"), starter.get("reference_house") or {}
    if isinstance(ref, dict) and any(ref.get(k) is not None and ref.get(k) != base.get(k) for k in ("beds", "baths", "sqft")):
        extras.append({"key": "reference house", "ask": "reference house back to starter"})
    custom = ov.get("custom_items") if isinstance(ov.get("custom_items"), dict) else {}
    for key in custom:
        extras.append({"key": key, "ask": f"{str(key).replace('_', ' ')} removed"})
    return extras


def _rehab_price_book(agent: Agent) -> Tool:
    pb_script = agent.skills_dir / "rehab-estimator" / "scripts" / "price_book.py"

    def run(args: dict) -> dict:
        action = str(args.get("action") or "show").strip().lower()
        pb = _load_module(pb_script)
        account = _price_account()  # Read once, so the check and the save can't land on different accounts.
        try:
            overrides = _load_rehab_overrides(account)
        except PriceBookUnavailable as exc:
            return {"ok": False, "error": str(exc)}
        current = _book_revision(pb, overrides, account)

        if action in ("show", "interview"):
            read = pb.show_price_book if action == "show" else pb.build_interview_step
            shown = read(overrides, category=args.get("category"))
            return {**shown, "revision": current} if shown.get("ok") else shown
        if action not in _PRICE_EDITS:
            return {"ok": False, "error": "Unknown action. Use show | interview | " + " | ".join(_PRICE_EDITS) + "."}

        turn = trusted()
        if not turn.get("direct"):
            return {"ok": False, "error": "Only the operator, asking in their own chat turn, can change the price book. "
                                          "Nothing changed. Showing prices is still fine."}
        if not account:
            return {"ok": False, "error": "No DataSift account is connected, so there's no price book to change. Nothing changed."}
        base = str(args.get("base_revision") or "").strip()
        if base != current:
            return {
                "ok": False, "stale": True, "revision": current,
                "error": (f"Revision {base} isn't this account's current price book: the prices changed, or a different "
                          f"DataSift account is connected. Nothing was saved. Show it again and preview against {current}."
                          if base else f"Pass base_revision {current} (from show, interview or this reply) to preview a change."),
            }
        reviewer = turn["operator_id"]
        plan = _price_plan(pb, action, overrides, args, reviewer)
        if not plan.get("ok"):
            return plan
        change = _price_change(pb, action, plan, overrides, args)
        if action in ("set", "set_tiers", "reset") and not _price_moved(action, change):
            return {"ok": False, "error": "Nothing in the price book would change. Showing prices is still fine."}
        if args.get("commit") is not True:
            return {
                "ok": True, "commit": False, "risk": "low", "revision": current, "action": action,
                "writes": [{"target": "rehab price book for this DataSift account", "change": change}],
            }

        def decide(old: dict | None) -> tuple[dict | None, dict]:
            # Compare and write in one locked step: a concurrent edit makes this one a visible conflict.
            if _book_revision(pb, old, account) != base:
                return old, {"ok": False, "conflict": True, "revision": _book_revision(pb, old, account),
                             "error": "Someone changed the price book after this preview. Nothing was saved. Preview again."}
            fresh = _price_plan(pb, action, old, args, reviewer)
            if not fresh.get("ok"):
                return old, fresh
            nxt = fresh["next_overrides"]
            return nxt, {"ok": True, "committed": True, "action": action, "reviewer": reviewer,
                         "previous_revision": base, "revision": _book_revision(pb, nxt, account),
                         "change": _price_change(pb, action, fresh, old, args)}

        return state.update(_rehab_price_book_key(account), decide)

    return Tool(
        name="rehab_price_book",
        skill="rehab-estimator",
        schema={
            "name": "rehab_price_book",
            "description": (
                "View or calibrate the operator's local rehab price book (per-sqft, per-LF, per-unit, flat on a "
                "3/2 1,500 sqft reference house, Light/Medium/Heavy tier recipes, and holding/closing defaults). "
                "show and interview only read. A change (set, set_tiers, reset, complete_interview, skip_interview, "
                "use_starter) needs base_revision from the book you showed: preview with commit=false, then commit=true "
                "with the same inputs after the operator approves on a later turn. use_starter starts this connection "
                "on the starter prices and never copies another connection's book. This never runs an estimate."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "action": {
                        "type": "string",
                        "enum": ["show", "interview", "set", "set_tiers", "complete_interview", "skip_interview", "reset",
                                 "use_starter"],
                    },
                    "category": {"type": "string", "description": "Optional category filter for show or interview"},
                    "updates": {
                        "type": "array",
                        "description": "List of {key, price | material+labor, includes_labor, unit, ref_qty, add_custom, label, category} for action=set",
                    },
                    "tier_updates": {
                        "type": "object",
                        "description": "For action=set_tiers: {lipstick|medium|full_gut: {items: [...], per_sqft?: number}}",
                    },
                    "keys": {"description": "For action=reset: list of item keys or 'all'"},
                    "force_outlier": {"type": "boolean", "description": "Allow >3x or <1/3x default price after operator confirms"},
                    "base_revision": {"type": "string", "description": "Revision of the book the change is based on (from show, interview or a preview)"},
                    "commit": {"type": "boolean", "description": "False to preview, true to save after operator says yes"},
                },
                "required": ["action"],
            },
        },
        run=run,
    )


def _rehab_estimator(agent: Agent) -> Tool:
    script = agent.skills_dir / "rehab-estimator" / "scripts" / "rehab.py"

    def run(args: dict) -> dict:
        address = (args.get("address") or "").strip()
        if not address:
            return {"ok": False, "exit_code": 1, "error": "Pass an address."}
        rehab = _load_module(script)
        gla = args.get("gla")
        arv = args.get("arv")
        try:
            gla_n = int(gla) if gla is not None and str(gla).strip() != "" else None
        except (TypeError, ValueError):
            gla_n = None
        try:
            arv_n = float(arv) if arv is not None and str(arv).strip() != "" else None
        except (TypeError, ValueError):
            arv_n = None
        capex = args.get("capex")
        if capex is not None and not isinstance(capex, dict):
            return {"ok": False, "exit_code": 1, "error": "capex must be an object of CapEx statuses."}
        post_note = args.get("post_note") is True and args.get("commit_note") is True
        dimensions = args.get("dimensions")
        if dimensions is not None and not isinstance(dimensions, dict):
            return {"ok": False, "exit_code": 1, "error": "dimensions must be an object."}
        scope = args.get("scope")
        if scope is not None and not isinstance(scope, dict):
            return {"ok": False, "exit_code": 1, "error": "scope must be an object."}
        commit_map = args.get("commit_map") is True
        try:
            overrides = _load_rehab_overrides(hold=True)
        except PriceBookUnavailable as exc:
            return {"ok": False, "exit_code": 1, "error": str(exc)}
        with rehab.Account.detail_budget(agent.detail_opens_per_pull if commit_map else 0):
            result = rehab.run_safely(
                address,
                commit_map=commit_map,
                commit_note=post_note,
                post_note=post_note,
                gla=gla_n,
                arv=arv_n,
                scenario=(str(args.get("scenario") or "").strip() or None),
                capex=capex,
                agent=agent.name,
                mode=(str(args.get("mode") or "").strip() or None),
                dimensions=dimensions,
                photo_notes=(str(args.get("photo_notes") or "").strip() or None),
                dropbox_url=(str(args.get("dropbox_url") or "").strip() or None),
                scope=scope,
                price_book_overrides=overrides,
            )
        _keep_for_underwrite(address, "rehab", result)
        return _posted_block(result)

    return Tool(
        name="rehab_estimator",
        skill="rehab-estimator",
        schema={
            "name": "rehab_estimator",
            "description": (
                "Rehab for one address. Posts one short block: lipstick, medium, and full gut, "
                "then what the Default Build fields added and what they left off. "
                "No interior detail recommends medium. Unknown CapEx adds $0. "
                "The three prices are interior only. A system dollar is added on every row "
                "only when a Default Build dropdown says replace. A board post requires a direct, "
                "explicitly approved request and both post_note and commit_note true."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "Property address"},
                    "commit_map": {
                        "type": "boolean",
                        "description": "Spend property usage to open SiftMap detail when GLA is missing",
                    },
                    "commit_note": {
                        "type": "boolean",
                        "description": "Post the signed rehab note to the CRM message board",
                    },
                    "post_note": {
                        "type": "boolean",
                        "description": "False to skip board note entirely",
                    },
                    "gla": {
                        "type": "integer",
                        "description": "Living sqft override when SiftMap GLA is missing",
                    },
                    "arv": {
                        "type": "number",
                        "description": "ARV dollars for MAO (ARV×70% − buffered interior − $15k)",
                    },
                    "scenario": {
                        "type": "string",
                        "description": "Force lipstick | medium | full_gut",
                    },
                    "capex": {
                        "type": "object",
                        "description": (
                            "CapEx overrides: roof, hvac, water_heater, plumbing, electrical, junk → "
                            "good | needs_replacement | unknown"
                        ),
                    },
                    "mode": {
                        "type": "string",
                        "description": "auto (default) | quick | custom | both",
                    },
                    "dimensions": {
                        "type": "object",
                        "description": (
                            "Custom SOW qty: kitchen_sf, kitchen_size sm|lg, bath_full, bath_half, "
                            "lvp_sf, carpet_sf, tile_sf, paint_wall_sf, windows_replace, doors_interior, "
                            "doors_exterior, fence_lf, demo light|moderate|full, appliances ss|wb|none, "
                            "source operator|notes|photo_estimate, optional lines{} overrides"
                        ),
                    },
                    "scope": {
                        "type": "object",
                        "description": "Flags: do_kitchen, do_paint, do_pool, do_power_wash, do_landscaping, demo, appliances",
                    },
                    "photo_notes": {
                        "type": "string",
                        "description": "Free text from photo review / board (dims + condition); parsed for qty",
                    },
                    "dropbox_url": {
                        "type": "string",
                        "description": "Optional Dropbox share link for photos (not required)",
                    },
                },
                "required": ["address"],
            },
        },
        run=run,
    )


def _digest_result(result: dict, note: str) -> dict:
    digest = result.pop("digest", None)
    if digest:
        result["_attach_text"] = digest
        result["note"] = note
    return result


_DIGEST_NOTE = (
    "The operator already sees the digest, posted under your reply. "
    "Answer the question they asked. Copy numbers exactly. "
    "Name the window, the property type, and any missing number. "
    "Do not repeat buyer names. Do not call update_brain."
)


def _market_weather(agent: Agent) -> Tool:
    script = agent.skills_dir / "market-weather" / "scripts" / "market_weather.py"

    def run(args: dict) -> dict:
        result = _load_module(script).run_safely(
            county=str(args.get("county") or "").strip(),
            state=str(args.get("state") or "").strip(),
            property_type=str(args.get("property_type") or "").strip(),
            zip_code=str(args.get("zip") or "").strip(),
            neighborhood=str(args.get("neighborhood") or "").strip(),
        )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="market_weather",
        skill="market-weather",
        schema={
            "name": "market_weather",
            "description": (
                "Market Finder weather for a county, ZIP, or neighborhood: investor transactions, sold, DOM, "
                "inventory, median value. Last six completed months, filtered to the named property type. Not a farm rank."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "zip": {"type": "string"},
                    "neighborhood": {"type": "string"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _property_counts(agent: Agent) -> Tool:
    script = agent.skills_dir / "property-counts" / "scripts" / "property_counts.py"

    def run(args: dict) -> dict:
        result = _load_module(script).run_safely(
            county=str(args.get("county") or "").strip(),
            state=str(args.get("state") or "").strip(),
            property_type=str(args.get("property_type") or "").strip(),
            zip_code=str(args.get("zip") or "").strip(),
            neighborhood=str(args.get("neighborhood") or "").strip(),
        )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="property_counts",
        skill="property-counts",
        schema={
            "name": "property_counts",
            "description": (
                "SiftMap inventory for a county, each ZIP, and each neighborhood. If the county has Off-Market Investor Score, "
                "also count 40-100 and Sold Properties 40-100 accuracy. A named neighborhood keeps the parent ZIP."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "zip": {"type": "string"},
                    "neighborhood": {"type": "string"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _unique_buyers(agent: Agent) -> Tool:
    script = agent.skills_dir / "unique-buyers" / "scripts" / "unique_buyers.py"

    def run(args: dict) -> dict:
        spend = usage.may_spend(args, default=True)
        from datasift_account import Account
        with Account.detail_budget(getattr(agent, "detail_opens_per_pull", 1000) if spend else 0):
            result = _load_module(script).run_safely(
                county=str(args.get("county") or "").strip(),
                state=str(args.get("state") or "").strip(),
                property_type=str(args.get("property_type") or "").strip(),
                zip_code=str(args.get("zip") or "").strip(),
                spend_usage=spend,
                detail_cap=getattr(agent, "detail_opens_per_pull", 1000),
            )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="unique_buyers",
        skill="unique-buyers",
        schema={
            "name": "unique_buyers",
            "description": (
                "Count unique investor buyers from SiftMap History over 12 months. Names never come back. "
                "Detail opens spend property usage."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "zip": {"type": "string"},
                    "spend_usage": {"type": "boolean"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _value_band(agent: Agent) -> Tool:
    script = agent.skills_dir / "value-band" / "scripts" / "value_band.py"

    def run(args: dict) -> dict:
        result = _load_module(script).run_safely(
            county=str(args.get("county") or "").strip(),
            state=str(args.get("state") or "").strip(),
            property_type=str(args.get("property_type") or "").strip(),
        )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="value_band",
        skill="value-band",
        schema={
            "name": "value_band",
            "description": "Property-weighted middle 80% value band for a county.",
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _demand_score(agent: Agent) -> Tool:
    script = agent.skills_dir / "demand-score" / "scripts" / "demand_score.py"

    def run(args: dict) -> dict:
        spend = usage.may_spend(args, default=True)
        from datasift_account import Account
        with Account.detail_budget(getattr(agent, "detail_opens_per_pull", 1000) if spend else 0):
            result = _load_module(script).run_safely(
                county=str(args.get("county") or "").strip(),
                state=str(args.get("state") or "").strip(),
                property_type=str(args.get("property_type") or "").strip(),
                spend_usage=spend,
                detail_cap=getattr(agent, "detail_opens_per_pull", 1000),
            )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="demand_score",
        skill="demand-score",
        schema={
            "name": "demand_score",
            "description": (
                "Demand Score: unique investor buyers divided by property count, county-relative. "
                "High demand alone is not the farm."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "spend_usage": {"type": "boolean"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _farm_rank(agent: Agent) -> Tool:
    script = agent.skills_dir / "farm-rank" / "scripts" / "farm_rank.py"

    def run(args: dict) -> dict:
        spend = usage.may_spend(args, default=True)
        from datasift_account import Account
        with Account.detail_budget(getattr(agent, "detail_opens_per_pull", 1000) if spend else 0):
            result = _load_module(script).run_safely(
                county=str(args.get("county") or "").strip(),
                state=str(args.get("state") or "").strip(),
                property_type=str(args.get("property_type") or "").strip(),
                spend_usage=spend,
                detail_cap=getattr(agent, "detail_opens_per_pull", 1000),
            )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="farm_rank",
        skill="farm-rank",
        schema={
            "name": "farm_rank",
            "description": (
                "Rank farm ZIPs with high demand, high opportunity, and inside the value band. "
                "Refuse a high-demand ZIP with no opportunity or outside the band."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "spend_usage": {"type": "boolean"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _buy_box(agent: Agent) -> Tool:
    script = agent.skills_dir / "buy-box" / "scripts" / "buy_box.py"

    def run(args: dict) -> dict:
        result = _load_module(script).run_safely(
            county=str(args.get("county") or "").strip(),
            state=str(args.get("state") or "").strip(),
            property_type=str(args.get("property_type") or "").strip(),
            zip_code=str(args.get("zip") or "").strip(),
        )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="buy_box",
        skill="buy-box",
        schema={
            "name": "buy_box",
            "description": (
                "Buy box: the property avatar investors bought (year built range, value band, farm ZIPs), then "
                "the four REISift buckets (Vacant, Stacked, Ouchies, Equity only), the AI Score breakdown of "
                "investor sales, combo niches, single situations by doors per sale, and the data priority pyramid. "
                "Each list: SiftMap records, investor sales, unique buyers, doors per sale, and the exact SiftMap filter."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "zip": {"type": "string"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _market_analysis(agent: Agent) -> Tool:
    script = agent.skills_dir / "market-analysis" / "scripts" / "market_analysis.py"

    def run(args: dict) -> dict:
        spend = usage.may_spend(args, default=False)
        cap = getattr(agent, "detail_opens_per_pull", 1000)
        from datasift_account import Account
        with Account.detail_budget(cap if spend else 0):
            return _load_module(script).run_safely(
                county=str(args.get("county") or "").strip(),
                state=str(args.get("state") or "").strip(),
                property_type=str(args.get("property_type") or "").strip(),
                spend_usage=spend,
                detail_cap=cap,
                closed_deals=str(args.get("closed_deals") or ""),
                leads=args.get("leads") is True,
                lead_addresses=str(args.get("lead_addresses") or ""),
            )

    return Tool(
        name="market_analysis",
        skill="market-analysis",
        schema={
            "name": "market_analysis",
            "description": (
                "Full county market analysis in one call: weather, counts, value band, unique buyers, Demand Score, "
                "farm rank, buy box, then the closed-deal or leads overlay when asked. Use for a whole market analysis, "
                "best ZIPs, or where to market. One piece alone uses that piece's tool."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "closed_deals": {"type": "string", "description": "One closed-deal address per line, if they shared them."},
                    "leads": {"type": "boolean", "description": "True when they asked to rank their leads against the farm."},
                    "lead_addresses": {"type": "string", "description": "One lead address per line, if they pasted a list."},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


def _closed_deal_overlay(agent: Agent) -> Tool:
    script = agent.skills_dir / "closed-deal-overlay" / "scripts" / "closed_deal_overlay.py"

    def run(args: dict) -> dict:
        spend = usage.may_spend(args, default=False)
        from datasift_account import Account
        with Account.detail_budget(getattr(agent, "detail_opens_per_pull", 1000) if spend else 0):
            result = _load_module(script).run_safely(
                county=str(args.get("county") or "").strip(),
                state=str(args.get("state") or "").strip(),
                property_type=str(args.get("property_type") or "").strip(),
                addresses=str(args.get("addresses") or ""),
                spend_usage=spend,
            )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="closed_deal_overlay",
        skill="closed-deal-overlay",
        schema={
            "name": "closed_deal_overlay",
            "description": (
                "Overlay their closed deals on the farm. Needs their addresses. "
                "Keep closing where they already produce; name farm ZIPs they are missing."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "addresses": {"type": "string", "description": "One closed-deal address per line."},
                    "spend_usage": {"type": "boolean"},
                },
                "required": ["county", "state", "addresses"],
            },
        },
        run=run,
    )


def _leads_overlay(agent: Agent) -> Tool:
    script = agent.skills_dir / "leads-overlay" / "scripts" / "leads_overlay.py"

    def run(args: dict) -> dict:
        result = _load_module(script).run_safely(
            county=str(args.get("county") or "").strip(),
            state=str(args.get("state") or "").strip(),
            property_type=str(args.get("property_type") or "").strip(),
            addresses=str(args.get("addresses") or ""),
            source=str(args.get("source") or "account").strip() or "account",
        )
        return _digest_result(result, _DIGEST_NOTE)

    return Tool(
        name="leads_overlay",
        skill="leads-overlay",
        schema={
            "name": "leads_overlay",
            "description": (
                "Rank their leads against the farm. Account Records first; pasted addresses when they share a list. "
                "A lead that already sold is a lost deal."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "county": {"type": "string"},
                    "state": {"type": "string"},
                    "property_type": {"type": "string"},
                    "addresses": {"type": "string"},
                    "source": {"type": "string", "description": "account or file"},
                },
                "required": ["county", "state"],
            },
        },
        run=run,
    )


_BUYER_NOTE = (
    "The buyer list posts under your reply. Answer what they asked in one or two sentences. "
    "Copy numbers exactly. Name the window and how many paid opens it used. "
    "Never invent phone numbers or emails. Do not call update_brain."
)


def _buyer_finder(agent: Agent) -> Tool:
    from buyer_list import PAID_CAP

    script = agent.skills_dir / "siftmap-buyer-finder" / "scripts" / "buyer_finder.py"
    limit = min(PAID_CAP, agent.detail_opens_per_pull)

    def run(args: dict) -> dict:
        from datasift_account import Account

        cap = limit if usage.may_spend(args, default=True) else 0
        try:
            months = int(args.get("months") or 6)
        except (TypeError, ValueError):
            months = 6
        with Account.detail_budget(cap):
            result = _load_module(script).run_safely(
                address=str(args.get("address") or "").strip(),
                zip_code=str(args.get("zip") or "").strip(),
                county=str(args.get("county") or "").strip(),
                state=str(args.get("state") or "").strip(),
                property_type=str(args.get("property_type") or "").strip(),
                months=months,
                paid_cap=cap,
                refresh=args.get("refresh") is True,
            )
        return _digest_result(result, _BUYER_NOTE)

    return Tool(
        name="siftmap_buyer_finder",
        skill="siftmap-buyer-finder",
        schema={
            "name": "siftmap_buyer_finder",
            "description": (
                "Ranked cash-buyer list around one address or ZIP from SiftMap sale history: flippers, wholesalers, "
                "wholetailers, buy-and-hold, portfolio size, cash share, $/sqft, tiers. Opens already-opened records "
                f"first; paid opens stop at {limit}. Not comps."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "Subject address"},
                    "zip": {"type": "string", "description": "ZIP when there is no subject address"},
                    "county": {"type": "string"},
                    "state": {"type": "string", "description": "Two-letter state"},
                    "property_type": {"type": "string", "description": "Default single family"},
                    "months": {"type": "integer", "description": "Window, 1-12 months. Default 6"},
                    "refresh": {"type": "boolean", "description": "Ignore the 6-hour cache"},
                },
            },
        },
        run=run,
    )


def _client_usage(names: tuple[str, ...]) -> str:
    from datasift_account import usage

    return " Account client: " + "; ".join(usage(name) for name in names) + "."


def _preset_skill(
    agent: Agent, skill: str, script_name: str, tool_name: str, description: str,
    client_actions: tuple[str, ...] = (),
) -> Tool:
    script = agent.skills_dir / skill / "scripts" / script_name

    def run(args: dict) -> dict:
        payload = dict(args or {})
        if payload.get("commit") or payload.get("confirm"):
            payload["commit"] = payload.get("commit") is True
        return _load_module(script).run(payload)

    return Tool(
        name=tool_name,
        skill=skill,
        schema={
            "name": tool_name,
            "description": description + _client_usage(client_actions),
            "input_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One action from the skill runbook"},
                    "commit": {"type": "boolean", "description": "True only after the operator says yes"},
                    "confirm": {"type": "string", "description": "Confirm code from a delete or auto-add preview"},
                },
                "additionalProperties": True,
                "required": ["action"],
            },
        },
        run=run,
    )


def _records_filter_presets(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "records-filter-presets", "records_presets.py", "records_filter_presets",
        "Build Records filter-preset folders and presets from a folder and the named filters. "
        "Preview writes, and commit only after the operator says yes. Shared account access cannot save these.",
        ("filter-folders", "filter-presets", "filter-preset", "create-filter-folder", "create-filter-preset",
         "update-filter-preset", "delete-filter-preset"),
    )


def _siftmap_filter_presets(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "siftmap-filter-presets", "siftmap_presets.py", "siftmap_filter_presets",
        "Save and search SiftMap filter presets. Preview writes. Auto-add and delete need a confirm code. "
        "Search returns rows; there is no SiftMap CSV export. There are no SiftMap filter folders.",
        ("map-filters", "map-filter", "map-filter-keys", "create-map-filter", "update-map-filter", "delete-map-filter"),
    )


def _account_tags(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "account-tags", "account_tags.py", "account_tags",
        "Create and list property tags and tag folders. Preview writes. Commit only after the operator says yes.",
        ("tags", "tag-folders", "phone-tags", "create-tag", "create-tag-folder", "rename-tag", "delete-tag",
         "create-phone-tag"),
    )


def _account_lists(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "account-lists", "account_lists.py", "account_lists",
        "Create and list custom lists and list folders. A named list is the custom list "
        "unless they asked for the system list. Preview writes. Commit only after the operator says yes.",
        ("lists", "system-lists", "list-folders", "create-list", "create-list-folder", "rename-list", "delete-list"),
    )


def _task_presets(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "task-presets", "task_presets.py", "task_presets",
        "Create and list task preset groups and task presets. Preview writes. "
        "Commit only after the operator says yes.",
        ("task-presets", "task-preset", "create-task-group", "create-task-preset", "update-task-preset",
         "delete-task-preset", "rename-task-group", "delete-task-group"),
    )


def _siftline(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "siftline", "siftline_boards.py", "siftline",
        "List SiftLine boards and phases, and create or rename boards and phases. "
        "Preview writes. Commit only after the operator says yes.",
        ("siftline", "create-board", "update-board", "create-column", "update-column", "delete-column"),
    )


def _custom_fields(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "custom-fields", "custom_fields.py", "custom_fields",
        "Create custom field groups and fields, including field types and select options. "
        "Preview writes. Commit only after the operator says yes.",
        ("custom-fields", "custom-field-groups", "create-custom-field-group", "update-custom-field-group",
         "create-custom-field", "update-custom-field", "add-field-option"),
    )


def _account_statuses(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "account-statuses", "account_statuses.py", "account_statuses",
        "Create property statuses and turn them on or off. Preview writes. "
        "Commit only after the operator says yes.",
        ("property-statuses", "statuses", "create-status", "update-status", "delete-status"),
    )


def _sequences(agent: Agent) -> Tool:
    return _preset_skill(
        agent, "sequences", "account_sequences.py", "sequences",
        "List sequences and create a sequence from a trigger, conditions, and actions. A new sequence is always "
        "saved switched off; turn-on is its own preview and its own yes, after the sequence exists. "
        "Preview writes. Commit only after the operator says yes.",
        ("sequence-folders", "sequences", "sequence", "sequence-catalog", "create-sequence-folder",
         "create-sequence", "update-sequence", "delete-sequence"),
    )


def _underwrite(agent: Agent) -> Tool:
    script = agent.skills_dir / "underwrite" / "scripts" / "underwrite.py"

    def run(args: dict) -> dict:
        from datasift_account import Account

        address = str(args.get("address") or "").strip()
        if not address:
            return {"ok": False, "exit_code": 1, "error": "Pass an address."}
        try:
            arv = float(args["arv"]) if args.get("arv") not in (None, "") else None
        except (TypeError, ValueError):
            arv = None
        spend = usage.may_spend(args, default=False)
        try:
            overrides = _load_rehab_overrides(hold=True)
        except PriceBookUnavailable as exc:
            return {"ok": False, "exit_code": 1, "error": str(exc)}
        with Account.detail_budget(agent.detail_opens_per_pull if spend else 0):
            return _load_module(script).run_safely(
                address,
                mode=str(args.get("mode") or "quick"),
                arv=arv,
                post=args.get("post") is True,
                spend_usage=spend,
                buyers=args.get("buyers") is not False,
                agent=agent.label,
                refresh=args.get("refresh") is True,
                price_book_overrides=overrides,
            )

    return Tool(
        name="underwrite",
        skill="underwrite",
        schema={
            "name": "underwrite",
            "description": (
                "Underwrite one address. quick: comps + rehab + Rough MAO, note and QUICK-SCREEN tag on the record. "
                "full: adds the holding-and-financing MAO, the buyer list, a PDF on the record's Documents tab, "
                "and UNDERWRITTEN tags. Reuses comps and rehab from the last 6 hours. Posting and usage come from "
                "the operator's own underwrite request, never from this input."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "address": {"type": "string", "description": "Property address"},
                    "mode": {"type": "string", "description": "quick (default) or full"},
                    "arv": {"type": "number", "description": "Operator's own ARV, when they give one"},
                    "buyers": {"type": "boolean", "description": "False skips the buyer list on full"},
                    "refresh": {"type": "boolean", "description": "Re-pull comps and rehab"},
                },
                "required": ["address"],
            },
        },
        run=run,
    )


def _trace_tool(agent: Agent, skill: str) -> Tool:
    from . import trace_chat
    name = skill.replace("-", "_")
    schema = {
        "name": name,
        "description": (
            "Direct text operator only. One eligible property in a named Records preset. "
            "Run previews this provider, status checks saved progress, save previews CRM changes. "
            "For multiple providers, wait for all selected results before a single combined save. "
            "Call ask_approval after each preview. Only repeat with commit true and the operator's "
            "confirmation code on a later turn. Never pass contact data or prices."
        ),
        "input_schema": {"type": "object", "properties": {
            "action": {"type": "string", "enum": ["run", "status", "save"]},
            "preset": {"type": "string", "description": "Exact Records preset name or UUID, same on every step"},
            "property_id": {"type": "string", "description": "Exact selected property UUID if the preset has multiple rows"},
            "commit": {"type": "boolean"}, "confirm": {"type": "string"},
        }, "required": ["action", "preset"], "additionalProperties": False},
    }
    return Tool(name=name, skill=skill, schema=schema, run=lambda args: trace_chat.invoke(agent, skill, args))


def _datasift_skip_trace(agent: Agent) -> Tool:
    return _trace_tool(agent, "datasift-skip-trace")


def _smartskip_skip_trace(agent: Agent) -> Tool:
    return _trace_tool(agent, "smartskip-skip-trace")


def _directskip_skip_trace(agent: Agent) -> Tool:
    return _trace_tool(agent, "directskip-skip-trace")


def _trestleiq_number_score(agent: Agent) -> Tool:
    return _trace_tool(agent, "trestleiq-number-score")


_ADAPTERS: dict[str, Callable[[Agent], Tool]] = {
    "datasift-skip-trace": _datasift_skip_trace,
    "smartskip-skip-trace": _smartskip_skip_trace,
    "directskip-skip-trace": _directskip_skip_trace,
    "trestleiq-number-score": _trestleiq_number_score,
    "doors-to-deal": _doors_to_deal,
    "market-weather": _market_weather,
    "property-counts": _property_counts,
    "unique-buyers": _unique_buyers,
    "value-band": _value_band,
    "demand-score": _demand_score,
    "farm-rank": _farm_rank,
    "market-analysis": _market_analysis,
    "buy-box": _buy_box,
    "closed-deal-overlay": _closed_deal_overlay,
    "leads-overlay": _leads_overlay,
    "datasift-record-lookup": _record_lookup,
    "lead-management-kpi-qa": _lead_kpi_qa,
    "kpi-engine": _kpi_engine,
    "lm-hygiene-audit": _lm_hygiene_audit,
    "acq-hygiene-audit": _acq_hygiene_audit,
    "datasift-account": _account_ops,
    "records-filter-presets": _records_filter_presets,
    "siftmap-filter-presets": _siftmap_filter_presets,
    "account-tags": _account_tags,
    "account-lists": _account_lists,
    "task-presets": _task_presets,
    "siftline": _siftline,
    "custom-fields": _custom_fields,
    "account-statuses": _account_statuses,
    "sequences": _sequences,
    "real-estate-comping": _real_estate_comping,
    "rehab-estimator": _rehab_estimator,
    "siftmap-buyer-finder": _buyer_finder,
    "underwrite": _underwrite,
}


# A second tool on the same skill. It gets that skill's assignment, limits and fingerprint.
_COMPANIONS: dict[str, tuple[Callable[[Agent], Tool], ...]] = {"rehab-estimator": (_rehab_price_book,)}


_WRITE_FLAGS = ("commit", "confirm", "post_note", "commit_note", "post")


def paid_limits(agent: Agent) -> dict[str, int]:
    """Paid opens per call for every skill this agent has installed. One that's off opens nothing."""
    return {s: agent.opens_for(s) if agent.assigned(s) else 0 for s in agent.installed_skills()}


def _assigned_tool(agent: Agent, skill: str, build: Callable[[Agent], Tool] | None = None) -> Tool:
    """The adapter as this agent's assignment allows: its own paid ceiling, and no writes when set so.

    Every tool runs inside its own limit and its agent's skill gate, so an adapter, a playbook step
    or a shared pull can't open more than the smallest limit that applies to it."""
    tool = (build or _ADAPTERS[skill])(dataclasses.replace(agent, detail_opens_per_pull=agent.opens_for(skill)))
    bare = tool.run

    def held(args: dict) -> dict:
        with skill_gate.allowed(steps_allowed(agent) | {skill}, {**paid_limits(agent), skill: agent.opens_for(skill)}), \
                skill_gate.step(skill):
            return bare(args)

    tool = dataclasses.replace(tool, run=held)
    if agent.may_write(skill):
        return tool
    inner = tool.run

    def run(args: dict) -> dict:
        from . import jobs

        flags = [f for f in _WRITE_FLAGS if args.get(f) not in (None, False, "", "false")]
        if not flags:
            return inner(args)
        if not jobs.turn_grants(tool.name):
            return {"ok": False, "error": f"{agent.label} can read and preview with {skill} but can't make changes "
                                          "with it. Nothing was sent."}
        # The operator's request granted the post; this agent's assignment holds it back.
        out = inner({**args, **dict.fromkeys(flags, False)})
        if isinstance(out, dict):
            out["not_posted"] = (f"{agent.label} is set to read only with {skill}, so nothing was posted to the "
                                 "record. Say so.")
        return out

    return dataclasses.replace(tool, run=run)


def tools_for(agent: Agent, *, require_routing: bool = True) -> list[Tool]:
    active = [s for s in active_skills(agent, require_routing=require_routing) if s in _ADAPTERS]
    return [_assigned_tool(agent, s, build) for s in active for build in (_ADAPTERS[s], *_COMPANIONS.get(s, ()))]


def revision(agent: Agent, skill: str) -> str:
    """What an approval or queued job was made against: the installed copy, its adapter, the
    clients it imports, this agent's settings and its steps (app/fingerprint.py)."""
    from . import fingerprint

    return fingerprint.revision(agent, skill)


def approval_tool(ask: Callable[[list | None, bool], dict]) -> Tool:
    """The agent says which previews to ask about. The app writes and posts the question (app/jobs.py)."""
    def run(args: dict) -> dict:
        out = ask(args.get("changes") or None, args.get("choose") is True)
        return {**out, "exit_code": 0 if out.get("ok") else 1}

    return Tool(
        name="ask_approval",
        skill="",
        schema={
            "name": "ask_approval",
            "description": (
                "Ask the operator to approve changes you previewed. Call it after the previews, as the last tool before "
                "your reply. The app writes the exact question and adds it to the end of your reply, so describe the "
                "changes and don't write a question yourself. This asks. It never approves or saves anything: only "
                "the operator's next message can. Skip it when you're explaining, or need something else from them first."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "changes": {"type": "array", "items": {"type": "string"},
                                "description": "approval_id of each preview to ask about. Leave out for all that are waiting."},
                    "choose": {"type": "boolean",
                               "description": "True to ask which of them they want. Otherwise one yes covers every one listed."},
                },
            },
        },
        run=run,
    )


def _called(name: str, agent: Agent) -> str:
    """The id to pass, with the name people use when that differs."""
    return name if str(agent.label).casefold() == name.casefold() else f"{name} [{agent.label}]"


def _tool_name(agent: Agent, skill: str) -> str:
    """The adapter's own tool name. Building a tool runs nothing."""
    try:
        return _ADAPTERS[skill](agent).name
    except Exception:  # noqa: BLE001 — a broken adapter must not take every other agent's turn down
        return skill.replace("-", "_")


def skill_for_tool(tool_name: str) -> str:
    for agent in registry.roster().values():
        for skill in active_skills(agent):
            if skill in _ADAPTERS and _tool_name(agent, skill) == tool_name:
                return skill
    return ""


def handoff_tool(agent: Agent, sink: dict) -> Tool:
    """Every agent can pass a request to a teammate. The runner turns `sink` into a handoff task."""
    teammates = {name: a for name, a in load_agents().items() if name != agent.name}

    def run(args: dict) -> dict:
        target = (args.get("teammate") or "").strip().lower()
        target = target if target in teammates else registry.resolve(target, teammates) or target
        request = (args.get("request") or "").strip()
        if target not in teammates:
            return {"ok": False, "exit_code": 1, "error": f"Unknown teammate. Pick one of: {sorted(teammates)}"}
        if not request:
            return {"ok": False, "exit_code": 1, "error": "Say what the teammate should do."}
        if sink:
            return {"ok": False, "exit_code": 1, "error": f"Already handed off to {sink['target']} this turn."}
        sink.update(target=target, request=request)
        label = teammates[target].label
        return {
            "ok": True,
            "teammate": label,
            "note": f"{label} will answer the operator in this channel. Tell the operator in one "
                    "short line that you passed it along. Don't answer the request yourself.",
        }

    roster = "; ".join(
        f"{_called(n, a)} ({a.role}): " + ", ".join(s for s in active_skills(a) if s in _ADAPTERS and s != "datasift-account")
        for n, a in sorted(teammates.items()))
    return Tool(
        name="hand_off",
        skill="",
        schema={
            "name": "hand_off",
            "description": (
                "Give a teammate the job. They answer the operator in this same channel and can take the "
                "operator's yes there. Use it when the operator wants a teammate to take something, however "
                "they word it (send <name> a task, have <name> build it, get this to <name>), and when the next "
                "step is a change only a teammate's skill can make. Pick the teammate whose skills cover the "
                "job, even if the operator named someone else, and say so. The teammate gets your saved "
                "results from this conversation with it. For a finding you need for your own answer, use "
                f"delegate. Teammates and their skills: {roster}"
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "teammate": {"type": "string", "enum": sorted(teammates)},
                    "request": {
                        "type": "string",
                        "description": "What the operator wants done, and which result it is about: the "
                                       "address, the county, the exact niche or list, the name to use. Point "
                                       "to your saved results; don't retype their numbers. Don't add steps "
                                       "the operator didn't ask for.",
                    },
                },
                "required": ["teammate", "request"],
            },
        },
        run=run,
    )


_CHANGE = re.compile(r"(?:create|update|delete|ensure|apply|add|remove|rename|move|save|set|turn|enable|disable)", re.I)


def delegate_tool(agent: Agent, sink: list[dict], *, ancestors=()) -> Tool:
    """Collect written branches. Dispatcher commits the whole set with the owner's checkpoint."""
    from . import delegable, jobs

    roster, called, reviewed = {}, {}, {}
    for name, other in load_agents().items():
        if name != agent.name:
            roster[name] = []
            for s in active_skills(other):
                if s in _ADAPTERS and jobs.delegable(other, s, tool_name := _tool_name(other, s)):
                    roster[name].append(tool_name)
                    if s in delegable.ENTRIES:
                        reviewed[tool_name] = delegable.describe(s)
            if _called(name, other) != name:
                called[name] = other.label

    def run(args: dict) -> dict:
        name = str(args.get("teammate") or "").lower().strip()
        name = name if name in roster else registry.resolve(name) or name
        request = str(args.get("request") or "").strip()
        expected = str(args.get("expected") or "").strip()
        tool = str(args.get("tool") or "analysis")
        inputs = args.get("inputs") or {}
        # The list stays the same on every turn so the cached prompt still matches.
        if name in ancestors:
            raise ValueError(f"{name} gave you this request. Answer it, or ask the operator.")
        if name not in roster or not request or not expected or not isinstance(inputs, dict):
            raise ValueError("Choose a listed teammate and give the request, resolved inputs and expected finding.")
        if tool == "analysis":
            job = jobs.analysis(name, request, inputs, expected)
        elif tool == "read_objective":
            if "datasift_account" not in roster[name]:
                raise ValueError(f"{name} has no installed and routed account access.")
            if {"commit", "confirm", "commit_map", "post_note", "approvals", "detail_opens_per_pull"} & set(inputs):
                raise ValueError("Send context, not approvals. An investigation is read-only.")
            job = jobs.investigation(name, request, inputs, expected)
        else:
            other = load_agents()[name]
            active = next((t for t in tools_for(other) if t.name == tool), None)
            if active is None:
                raise ValueError(f"{name} does not have {tool} installed and routed.")
            if jobs.preview_write_tool(active) and _CHANGE.match(str(inputs.get("action") or "")):
                raise ValueError(f"That changes the account, so {name} has to show the operator the preview and get "
                                 "their yes. Use hand_off.")
            job = jobs.branch(other, active, inputs, request, delegated=True, expected=expected)
        if not any(j["retry_key"] == job["retry_key"] for j in sink):
            if len(sink) >= jobs.MAX_BRANCHES:
                raise ValueError("At most eight independent branches. Use one dataset for all pages.")
            sink.append(job)
        return {"ok": True, "pending": job["retry_key"]}

    return Tool(
        name="delegate", skill="", run=run,
        schema={
            "name": "delegate",
            "description": (
                "Get a written result back from a specialist. You keep ownership. Send independent "
                "requests in parallel. Use read_objective for a live outcome with multiple reads or unknown "
                "IDs: give the goal, known context in inputs, and coverage needed in expected. They discover "
                "the steps and return verified datasets for your calculations. Example: get every address, "
                "county, ZIP and phase on a named board. Do not assign one job per phase. "
                "Use a listed tool for real data, with that tool's own inputs, e.g. datasift_account with "
                "action and args. analysis is advice from their brain, never a live pull: use it whenever the "
                "operator asks for a teammate's opinion, advice or judgment. No writes, implicit approvals, "
                "or usage overrides. If missing inputs ask once. Active tools: " + json.dumps(roster)
                + (f". Names: {json.dumps(called)}" if called else "")
                + (f". Inputs for reviewed reads: {json.dumps(reviewed)}" if reviewed else "")
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "teammate": {"type": "string", "enum": sorted(roster)},
                    "request": {"type": "string"},
                    "inputs": {"type": "object"},
                    "tool": {"type": "string", "enum": sorted({"analysis", "read_objective", *(t for names in roster.values() for t in names)})},
                    "expected": {"type": "string", "description": "Facts, units, source or gaps to return."},
                },
                "required": ["teammate", "request", "inputs", "expected", "tool"],
            },
        },
    )


def skill_docs(agent: Agent, *, require_routing: bool = True) -> list[tuple[str, str]]:
    """(skill name, SKILL.md text) for every active skill, so agents never read about a skill they can't use."""
    return [
        (s, (agent.skills_dir / s / "SKILL.md").read_text(encoding="utf-8"))
        for s in active_skills(agent, require_routing=require_routing)
    ]


# Every employee calls this on most turns, so its full runbook stays in the prompt.
# A runbook at or under OPEN_CHARS also stays; reading it costs less than the extra round.
# Any longer skill shows its description until its tool is first called in a conversation.
ALWAYS_OPEN = frozenset({"datasift-account"})
OPEN_CHARS = 8_000
_OPENED = "SKILL.md opened: "


def loads_inline(agent: Agent, skill: str) -> bool:
    if skill in ALWAYS_OPEN:
        return True
    try:
        return (agent.skills_dir / skill / "SKILL.md").stat().st_size <= OPEN_CHARS
    except OSError:
        return True


def skill_summary(agent: Agent, skill: str) -> str:
    try:
        description = skill_frontmatter(agent, skill).get("description") or ""
    except (OSError, yaml.YAMLError):
        description = ""
    return " ".join(str(description).split())


def opened_skills(messages: list[dict]) -> set[str]:
    """Skills whose SKILL.md was already returned in this conversation, including resumed turns."""
    found: set[str] = set()
    for message in messages:
        content = message.get("content")
        if message.get("role") != "user" or not isinstance(content, list):
            continue
        for block in content:
            text = block.get("content") if block.get("type") == "tool_result" else None
            if isinstance(text, str) and text.startswith(_OPENED):
                found.add(text[len(_OPENED):].split("\n", 1)[0].strip())
    return found


def open_skill(agent: Agent, skill: str, tool_name: str) -> str:
    """The tool result for a first call: the runbook, and nothing run yet."""
    doc = (agent.skills_dir / skill / "SKILL.md").read_text(encoding="utf-8").strip()
    return (
        f"{_OPENED}{skill}\n"
        f"Not run yet. This is the {skill} SKILL.md. Read it, then call {tool_name} again "
        "with arguments that follow it. Nothing was charged or changed.\n\n" + doc
    )


def run_tool(tool: Tool, args: dict, attachments: list[dict] | None = None, *, private=False) -> tuple[str, bool]:
    """Run a tool; return (JSON text for the model, is_error).

    A tool can hand back `_attach_text` (posted verbatim under the agent's reply, so numbers are
    never retyped by a model) and `_attach_files` ([{name, content}]). Both go to `attachments`."""
    started = time.monotonic()
    try:
        result = tool.run(args or {})
        if not (isinstance(result, dict) and (result.get("ok") is False or result.get("exit_code") not in (None, 0, "0"))):
            timings.record(timings.activity(tool.name, args), time.monotonic() - started,
                           items=timings.items(tool.name, args))
    except Exception as e:  # noqa: BLE001 — provider exceptions may include request headers or body
        local = tool.name in {"delegate", "plan_reads", "read_dataset", "analyze_data"}
        reason = str(e) if local and isinstance(e, ValueError) else f"{tool.name} failed ({type(e).__name__})."
        return json.dumps({"ok": False, "error": privacy.mask_text(reason)}), True
    if isinstance(result, dict):
        result = dict(result)
        text = result.pop("_attach_text", None)
        files = result.pop("_attach_files", None) or []
        if private and (text or files):
            # Presentation instructions for a standalone report don't apply to a private finding.
            result.pop("note", None)
        if attachments is not None:
            if text:
                attachments.append({"text": privacy.mask_phones(text)})
            attachments.extend({"file": f} for f in files)
    # Phone numbers reach the model and the chat as their last four digits only (app/privacy.py).
    result = privacy.mask_phones(result)
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + " …[truncated]"
    is_error = isinstance(result, dict) and (
        result.get("ok") is False or result.get("found") is False or result.get("exit_code") not in (None, 0, "0")
    )
    return text, is_error
