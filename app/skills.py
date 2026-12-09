"""Installed skills → tools for Discord chat.

An agent gets a tool only when the skill folder is installed under
agents/<name>/.claude/skills/<skill>/ AND the skill has an adapter here.
Each skill picks its own model in SKILL.md frontmatter (`model.primary` / `model.fallback`),
written by `scripts/ab_test_skill.py --apply`. A skill without `model.primary` stays off.
"""
from __future__ import annotations

import importlib.util
import json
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


def _load_module(path: Path) -> ModuleType:
    path = path.resolve()
    if path not in _modules:
        spec = importlib.util.spec_from_file_location(f"skill_{path.parent.parent.name}", path)
        if spec is None or spec.loader is None:
            raise RuntimeError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        _modules[path] = module
    return _modules[path]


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
    script = agent.skills_dir / "datasift-account" / "scripts" / "account_ops.py"

    def run(args: dict) -> dict:
        action = (args.get("action") or "").strip()
        if not action:
            return {"ok": False, "exit_code": 1, "error": "Name the action. custom-fields, siftline, filter-presets, map-filters, tasks."}
        ops = _load_module(script)
        payload = dict(args)
        payload.pop("action", None)
        commit = bool(payload.pop("commit", False))
        return ops.run(action, commit=commit, **payload)

    return Tool(
        name="datasift_account",
        skill="datasift-account",
        schema={
            "name": "datasift_account",
            "description": (
                "Read or build the operator's DataSift account with the API key. "
                "Actions: custom-fields, custom-field-groups, filter-folders, filter-presets, "
                "siftline, tasks, task-records, task-presets, map-filters, "
                "create-custom-field-group, create-custom-field, create-filter-folder, "
                "create-filter-preset, create-map-filter, create-task. "
                "A create writes nothing unless commit is true. Read first."
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "action": {"type": "string"},
                    "commit": {"type": "boolean", "description": "Send a create. Omit it to preview."},
                    "title": {"type": "string"},
                    "label": {"type": "string"},
                    "field_type": {"type": "string"},
                    "group_id": {"type": "string"},
                    "options": {"type": "string", "description": "Comma-separated select options"},
                    "folder": {"type": "string", "description": "Filter folder uuid"},
                    "must": {"type": "string", "description": "JSON object, the records filter"},
                    "name": {"type": "string", "description": "SiftMap filter name"},
                    "filter_data": {"type": "string", "description": "JSON object"},
                    "auto_add": {"type": "boolean", "description": "SiftMap filter keeps pulling new matches. Spends usage."},
                    "property": {"type": "string", "description": "Property uuid for a task"},
                    "preset": {"type": "string", "description": "Task preset uuid"},
                    "task": {"type": "string", "description": "Task uuid, for task-records"},
                },
                "required": ["action"],
            },
        },
        run=run,
    )


_ADAPTERS: dict[str, Callable[[Agent], Tool]] = {
    "datasift-record-lookup": _record_lookup,
    "lead-management-kpi-qa": _lead_kpi_qa,
    "datasift-account": _account_ops,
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
