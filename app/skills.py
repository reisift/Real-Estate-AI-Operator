"""Installed skills → tools for Discord chat.

An agent gets a tool only when the skill folder is installed under
agents/<name>/.claude/skills/<skill>/ AND the skill has an adapter here.
Each skill picks its own model in SKILL.md frontmatter (`model.primary` / `model.fallback`),
written by `scripts/ab_test_skill.py --apply`. A skill without `model.primary` stays off.
"""
from __future__ import annotations

import importlib.util
import json
import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType
from typing import Callable

import yaml

from . import privacy, state
from .registry import Agent, load_agents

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
    """Model chain for the rest of a turn once this skill runs: primary, then fallback,
    then the agent's Anthropic default. Set by A/B test (reference/models.md)."""
    model = (skill_frontmatter(agent, skill).get("model") or {}) if skill else {}
    chain = [m for m in (model.get("primary"), model.get("fallback"), agent.model_spec) if m]
    return list(dict.fromkeys(chain))


def is_routed(agent: Agent, skill: str) -> bool:
    """A skill is routed once scripts/ab_test_skill.py --apply has written `model.primary`."""
    try:
        return bool((skill_frontmatter(agent, skill).get("model") or {}).get("primary"))
    except (OSError, yaml.YAMLError):
        return False


_warned: set[tuple[str, str]] = set()


def active_skills(agent: Agent, *, require_routing: bool = True) -> list[str]:
    """Installed skills the agent may use. Unrouted skills stay off until they pass an A/B test."""
    skills = []
    for s in agent.installed_skills():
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
    """Per-task no-call lists go to the CSV; the model gets the counts."""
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
            "note": "The dashboard and the flagged-records CSV post automatically under your reply. "
                    "Write only your summary: at most 4 sentences, under 700 characters, numbers "
                    "exactly as they appear here (no percentages or sums of your own).",
            "_attach_text": attach_text,
            "_attach_files": [{"name": f"lead-management-flagged-{result['window']}.csv", "content": result["csv"]}],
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
                "metrics, callouts, top fixes and patterns; the dashboard and CSV post automatically."
            ),
            "input_schema": {"type": "object", "properties": {}},
        },
        run=run,
    )


def _account_ops(agent: Agent) -> Tool:
    ops = _load_module(agent.skills_dir / "datasift-account" / "scripts" / "account_ops.py")
    # Tools are rebuilt for each message, so a code shown here was never seen by the operator yet.
    shown_this_turn: set[str] = set()

    def run(args: dict) -> dict:
        action = (args.get("action") or "").strip()
        if not action:
            return {"ok": False, "exit_code": 1, "error": "Name the action. Use help to see them."}
        confirm = str(args.get("confirm") or "").strip()
        if confirm and confirm in shown_this_turn:
            return {"ok": False, "exit_code": 1,
                    "error": "Nothing was sent. Show the operator this preview and its code, then stop. "
                             "They have to reply with the code themselves."}
        values = args.get("args") or {}
        if isinstance(values, str):
            values = json.loads(values)
        if not isinstance(values, dict) or {"action", "commit", "confirm"} & set(values):
            return {"ok": False, "exit_code": 1,
                    "error": "args is an object of the action's own values. action, commit, and confirm go beside it."}
        out = ops.run(action, commit=args.get("commit") or False, confirm=confirm, **values)
        shown_this_turn.update(re.findall(r'(?:confirm_code": "|Code: )([0-9a-f]{6})', json.dumps(out, default=str)))
        return out

    return Tool(
        name="datasift_account",
        skill="datasift-account",
        schema={
            "name": "datasift_account",
            "description": (
                "Read or change the operator's DataSift account. A [write] only previews until commit is true. "
                "? marks an optional value. Records, lists, tags, presets, and boards can be named by title or address. "
                "Actions by area:\n" + ops.menu()
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "description": "One action from the list, or help"},
                    "args": {"type": "object", "description": "The action's values, by name"},
                    "commit": {"type": "boolean", "description": "Send a write the operator agreed to. Omit it to preview."},
                    "confirm": {"type": "string", "description": "The code the operator replied with, for a write that needs one"},
                },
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
    """Discord shows the message-board note once. The model adds one sentence, not a second copy."""
    if not isinstance(result, dict) or result.get("ok") is False:
        return result
    note = result.get("board_note") or result.get("_attach_text")
    if not note:
        return result
    posted = bool((result.get("note_write") or {}).get("commit"))
    if posted:
        where = " and it is on the record message board"
    elif result.get("note_write") is None:
        where = ". There is no CRM record, so it was not posted to a message board"
    else:
        where = ". It was not written to the message board"
    return {
        "ok": True,
        "address": result.get("address"),
        "posted_to_message_board": posted,
        "note": (
            "The block under your reply is the message-board note"
            f"{where}. Your whole reply is ONE sentence, under 200 characters. "
            "Do not retype the numbers, the list, or the block."
        ),
        "_attach_text": note,
    }


def _real_estate_comping(agent: Agent) -> Tool:
    script = agent.skills_dir / "real-estate-comping" / "scripts" / "comps.py"

    def run(args: dict) -> dict:
        address = (args.get("address") or "").strip()
        if not address:
            return {"ok": False, "exit_code": 1, "error": "Pass an address."}
        comps = _load_module(script)
        # Standalone Discord runs post a note when the operator confirms (--commit paths).
        # Playbook passes post_note=false so only the underwrite summary hits the board.
        post_note = args.get("post_note")
        if post_note is None:
            post_note = True
        post_note = bool(post_note)
        return _posted_block(comps.run_safely(
            address,
            post_note=post_note,
            commit_map=bool(args.get("commit_map")),
            commit_note=post_note,
        ))

    return Tool(
        name="real_estate_comping",
        skill="real-estate-comping",
        schema={
            "name": "real_estate_comping",
            "description": (
                "Comps for one address via DataSift SiftMap: ARV (flip resales), wholesale buy "
                "anchor (flip/wholesale/wholetail acquisitions), and classifier tags. Does not "
                "estimate rehab. Opening SiftMap detail needs commit_map=true (usage). "
                "A standalone run posts the comps block to the record message board and under the Discord reply. "
                "For the underwrite playbook, set post_note=false."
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
        post_note = args.get("post_note")
        if post_note is None:
            post_note = True
        post_note = bool(post_note)
        dimensions = args.get("dimensions")
        if dimensions is not None and not isinstance(dimensions, dict):
            return {"ok": False, "exit_code": 1, "error": "dimensions must be an object."}
        scope = args.get("scope")
        if scope is not None and not isinstance(scope, dict):
            return {"ok": False, "exit_code": 1, "error": "scope must be an object."}
        return _posted_block(rehab.run_safely(
            address,
            commit_map=bool(args.get("commit_map")),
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
        ))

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
                "only when a Default Build dropdown says replace. A standalone run posts the block to the message board "
                "and under the Discord reply. Pass post_note=false to skip the board."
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


_ADAPTERS: dict[str, Callable[[Agent], Tool]] = {
    "doors-to-deal": _doors_to_deal,
    "datasift-record-lookup": _record_lookup,
    "lead-management-kpi-qa": _lead_kpi_qa,
    "datasift-account": _account_ops,
    "real-estate-comping": _real_estate_comping,
    "rehab-estimator": _rehab_estimator,
}


def tools_for(agent: Agent, *, require_routing: bool = True) -> list[Tool]:
    return [_ADAPTERS[s](agent) for s in active_skills(agent, require_routing=require_routing) if s in _ADAPTERS]


def handoff_tool(agent: Agent, sink: dict) -> Tool:
    """Every agent can pass a request to a teammate. The runner turns `sink` into a handoff task."""
    teammates = {name: a for name, a in load_agents().items() if name != agent.name}

    def run(args: dict) -> dict:
        target = (args.get("teammate") or "").strip().lower()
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

    roster = "; ".join(f"{n}: {a.role} — {a.job_for_operator.strip()}" for n, a in sorted(teammates.items()))
    return Tool(
        name="hand_off",
        skill="",
        schema={
            "name": "hand_off",
            "description": (
                "Pass the operator's request to the teammate who owns it. They answer in this same "
                "channel. Use it when the request needs a skill a teammate has and you don't "
                f"(see TEAM.md). Teammates: {roster}"
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "teammate": {"type": "string", "enum": sorted(teammates)},
                    "request": {
                        "type": "string",
                        "description": "Everything the teammate needs: the operator's ask plus any "
                                       "addresses, ids, or details from the conversation.",
                    },
                },
                "required": ["teammate", "request"],
            },
        },
        run=run,
    )


def skill_docs(agent: Agent, *, require_routing: bool = True) -> list[tuple[str, str]]:
    """(skill name, SKILL.md text) for every active skill, so agents never read about a skill they can't use."""
    return [
        (s, (agent.skills_dir / s / "SKILL.md").read_text(encoding="utf-8"))
        for s in active_skills(agent, require_routing=require_routing)
    ]


def run_tool(tool: Tool, args: dict, attachments: list[dict] | None = None) -> tuple[str, bool]:
    """Run a tool; return (JSON text for the model, is_error).

    A tool can hand back `_attach_text` (posted verbatim under the agent's reply, so numbers are
    never retyped by a model) and `_attach_files` ([{name, content}]). Both go to `attachments`."""
    try:
        result = tool.run(args or {})
    except Exception as e:  # noqa: BLE001
        return json.dumps({"error": f"{type(e).__name__}: {e}"}), True
    if isinstance(result, dict):
        text = result.pop("_attach_text", None)
        files = result.pop("_attach_files", None) or []
        if attachments is not None:
            if text:
                attachments.append({"text": privacy.mask_phones(text)})
            attachments.extend({"file": f} for f in files)
    # Phone numbers reach the model and the chat as their last four digits only (app/privacy.py).
    result = privacy.mask_phones(result)
    text = json.dumps(result, ensure_ascii=False, default=str)
    if len(text) > MAX_RESULT_CHARS:
        text = text[:MAX_RESULT_CHARS] + " …[truncated]"
    is_error = int(result.get("exit_code") or 0) in (1, 2) if isinstance(result, dict) else False
    return text, is_error
