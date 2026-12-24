"""Written, scoped assignments. Jobs return findings; only the owner can publish."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from . import privacy, skills, state
from .registry import Agent

MAX_BRANCHES = 8

# Tools that must stay on the turn (fast, conversational). Everything with a
# skill folder goes to the background — except fast datasift_account reads.
_INLINE = frozenset({
    "hand_off",
    "delegate",
    "update_brain",
    "brain_search",
    "brain_list",
    "brain_read",
    "spend",
})

# Probe/check actions: run on the turn so voice/text get an answer immediately.
_FAST_ACCOUNT_ACTIONS = frozenset({
    "help",
    "me",
    "api-rate-status",
    "usage",
    "usage-history",
    "activity",
    "calls",
    "siftline",
    "lists",
    "system-lists",
    "list-folders",
    "tags",
    "tag-folders",
    "phone-tags",
    "phone-tag-count",
    "statuses",
    "property-statuses",
    "sequence-folders",
    "sequences",
    "sequence",
    "sequence-catalog",
    "filter-folders",
    "filter-presets",
    "filter-preset",
    "preset-count",
    "check-filter",
    "record-count",
    "find-record",
    "record",
    "record-notes",
    "record-log",
    "record-fields",
    "record-cards",
    "record-tasks",
    "record-documents",
    "column-cards",
    "card-history",
    "tasks",
    "task",
    "task-records",
    "task-presets",
    "task-preset",
    "custom-fields",
    "custom-field-groups",
    "owner",
    "owner-current",
    "deals",
    "map-filters",
    "map-filter",
    "map-filter-keys",
    "record-filter-keys",
    "map-find",
    "place-lookup",
    "map-autocomplete",
    "map-search",
    "market-finder",
    "sold-properties",
    "api-search",
})

# Operator-facing names — never "datasift account".
_OUTCOME = {
    "record-log": "the activity log",
    "record-notes": "the message board",
    "record": "the property record",
    "find-record": "that address in the account",
    "record-fields": "custom fields on the record",
    "record-cards": "which boards this record is on",
    "record-tasks": "tasks on the record",
    "record-documents": "documents on the record",
    "column-cards": "that SiftLine column",
    "card-history": "when the card moved",
    "siftline": "SiftLine boards",
    "record-count": "the record count",
    "records": "matching account records",
    "preset-count": "how many records are in that preset",
    "preset-counts": "preset counts",
    "preset-records": "records in that preset",
    "task-preset": "that task preset",
    "lists": "lists",
    "tags": "tags",
    "map-search": "the SiftMap search",
    "market-finder": "Market Finder",
    "sold-properties": "Sold Properties",
    "map-filter-search": "that saved SiftMap filter",
    "map-find": "that address on SiftMap",
    "place-lookup": "which county and state that place is in",
    "map-detail": "full SiftMap details",
    "map-filter-keys": "SiftMap filter keys",
    "record-filter-keys": "Records filter keys",
    "skip-trace": "skip tracing",
    "activity": "account activity",
    "usage": "usage and credits",
    "add-note": "posting to the message board",
    "add-card": "adding the card to SiftLine",
    "move-card": "moving the card",
    "real_estate_comping": "comps",
    "rehab_estimator": "the rehab estimate",
    "underwrite": "the underwrite",
    "siftmap_buyer_finder": "the buyer list",
    "market_analysis": "the market analysis",
}

_LONG_READS = {"market-finder", "sold-properties", "map-search", "map-find"}
_READS = _FAST_ACCOUNT_ACTIONS | {"records", "preset-counts", "preset-records", "map-filter-search"}
_ESTIMATES = {
    "real_estate_comping": re.compile(r"\b(?:comps?|comping|arv)\b"),
    "rehab_estimator": re.compile(r"\b(?:rehab|renovation|scope of work|sow|repair estimate)\b"),
}


def outcome_label(tool: skills.Tool | None, args: dict | None = None) -> str:
    """Business phrasing for what we are doing — not the skill folder name."""
    args = args or {}
    if tool and tool.name == "datasift_account":
        action = str(args.get("action") or "").strip()
        if action in _OUTCOME:
            return _OUTCOME[action]
        if action:
            return action.replace("-", " ")
        return "that account lookup"
    if tool and tool.name in _OUTCOME:
        return _OUTCOME[tool.name]
    if tool and tool.skill:
        return tool.skill.replace("-", " ").replace("_", " ")
    if tool:
        return tool.name.replace("_", " ")
    return "that pull"


def preview_write_tool(tool: skills.Tool | None) -> bool:
    """Short account-write skills expose commit. Reads, previews, and commits stay on the turn."""
    if tool is None:
        return False
    props = ((tool.schema or {}).get("input_schema") or {}).get("properties") or {}
    return "commit" in props


_WRITE_APPROVAL = re.compile(
    r"\b(?:yes|yep|yeah|yup|ok|okay|sure|go ahead|do it|approve|approved|create|save|apply|commit|confirm|proceed|looks good|ship it|make it|make them|run it)\b",
    re.I,
)


def write_fingerprint(tool_name: str, args: dict | None) -> str:
    clean = {k: v for k, v in (args or {}).items() if k not in ("commit", "confirm")}
    raw = json.dumps({"tool": tool_name, "args": clean}, sort_keys=True, default=str)
    return hashlib.sha1(raw.encode()).hexdigest()[:24]


def _preview_scope(payload: dict) -> str:
    conv = str(payload.get("conversation_id") or "").strip()
    if conv:
        return f"write_preview:{conv}"
    return f"write_preview:{payload.get('channel_id') or ''}:{payload.get('operator_id') or ''}"


def _turn_id(payload: dict) -> str:
    return str(payload.get("task_id") or payload.get("first_message_id") or "")


def _extract_confirm_code(data: Any) -> str:
    if not isinstance(data, dict):
        return ""
    if data.get("confirm_code"):
        return str(data["confirm_code"]).strip()
    for key in ("result", "write"):
        sub = data.get(key)
        if isinstance(sub, dict):
            found = _extract_confirm_code(sub)
            if found:
                return found
    return ""


def _is_preview_result(data: Any) -> bool:
    if not isinstance(data, dict) or data.get("ok") is False:
        return False
    res = data.get("result")
    if isinstance(res, dict):
        if res.get("commit") is False:
            return True
        if any(k in res for k in ("would_create", "writes", "risk", "confirm_code", "write")):
            return True
    return data.get("commit") is False or "risk" in data


def record_preview(payload: dict, tool_name: str, args: dict, out: str) -> None:
    if not payload.get("operator_id"):
        return
    try:
        parsed = json.loads(out)
    except ValueError:
        return
    if not _is_preview_result(parsed):
        return
    scope = _preview_scope(payload)
    fp = write_fingerprint(tool_name, args)
    turn = _turn_id(payload)
    code = _extract_confirm_code(parsed)
    entry = {
        "tool": tool_name,
        "fp": fp,
        "turn_id": turn,
        "operator_id": str(payload.get("operator_id") or ""),
        "confirm_code": code,
        "used": False,
    }

    def _add(old):
        items = list(old) if isinstance(old, list) else []
        items = [i for i in items if not (i.get("tool") == tool_name and i.get("fp") == fp and not i.get("used"))]
        items.append(entry)
        return items[-30:], entry

    state.update(scope, _add)


def write_op_key(payload: dict, tool_name: str, args: dict) -> str:
    task_id = str(payload.get("task_id") or "").strip()
    if not task_id:
        return ""
    return f"write_op:{task_id}:{write_fingerprint(tool_name, args)}"


def get_write_op(payload: dict, tool_name: str, args: dict) -> dict | None:
    key = write_op_key(payload, tool_name, args)
    if not key:
        return None
    val = state.get(key)
    return val if isinstance(val, dict) else None


def start_write_op(payload: dict, tool_name: str, args: dict) -> None:
    key = write_op_key(payload, tool_name, args)
    if key:
        state.put(key, {"status": "in_flight", "tool": tool_name})


def finish_write_op(payload: dict, tool_name: str, args: dict, out: str, is_error: bool) -> None:
    key = write_op_key(payload, tool_name, args)
    if key:
        state.put(key, {"status": "done", "tool": tool_name, "out": out, "is_error": is_error})


def check_write_approval(payload: dict, heard: str, tool_name: str, args: dict, *, managed: bool = False) -> str:
    if not (args.get("commit") or args.get("confirm")):
        return ""
    if managed or not payload.get("operator_id") or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id", "read_only",
    )):
        return "That needs the operator's direct approval; no action taken."
    if get_write_op(payload, tool_name, args):
        return ""
    text = " ".join(str(heard or "").replace("’", "'").casefold().split())
    if _NO_WRITE.search(text):
        return "The operator asked not to save or write. Preview only."
    items = state.get(_preview_scope(payload))
    if not isinstance(items, list):
        return "Preview this change first, then commit after the operator approves on a later turn."
    fp = write_fingerprint(tool_name, args)
    turn = _turn_id(payload)
    op_id = str(payload.get("operator_id") or "")
    match = next(
        (i for i in reversed(items)
         if i.get("tool") == tool_name and i.get("fp") == fp
         and i.get("operator_id") == op_id and not i.get("used")
         and (not turn or i.get("turn_id") != turn)),
        None,
    )
    if not match:
        return "No matching unused preview from an earlier turn. Preview first, then commit after the operator approves."
    code = str(match.get("confirm_code") or "").strip()
    if code:
        if code.casefold() not in text or str(args.get("confirm") or "").strip() != code:
            return f"This change requires the operator to reply with confirm code {code} on a later turn."
    elif not _WRITE_APPROVAL.search(text):
        return "The operator has not approved committing this previewed change yet."
    return ""


def consume_write_approval(payload: dict, tool_name: str, args: dict) -> None:
    scope = _preview_scope(payload)
    fp = write_fingerprint(tool_name, args)
    op_id = str(payload.get("operator_id") or "")

    def _mark(old):
        items = list(old) if isinstance(old, list) else []
        for item in reversed(items):
            if item.get("tool") == tool_name and item.get("fp") == fp and item.get("operator_id") == op_id and not item.get("used"):
                item["used"] = True
                break
        return items, None

    state.update(scope, _mark)


def is_background_tool(tool: skills.Tool | None, args: dict | None = None) -> bool:
    """True when this tool should not block chat/voice."""
    if tool is None:
        return False
    if tool.name in _INLINE or not tool.skill:
        return False
    if preview_write_tool(tool):
        return False
    if tool.name == "datasift_account":
        action = str((args or {}).get("action") or "").strip()
        if action in _FAST_ACCOUNT_ACTIONS and action not in _LONG_READS and not args.get("commit") and not args.get("confirm"):
            return False
        # Multi-request searches and metered pulls leave the interactive lane.
        return True
    return True


def _args_key(agent_name: str, tool_name: str, args: dict) -> str:
    raw = json.dumps(
        {"agent": agent_name, "tool": tool_name, "args": args or {}},
        sort_keys=True,
        default=str,
    )
    return hashlib.sha1(raw.encode()).hexdigest()[:20]


def scoped_args(tool: skills.Tool, args: dict, *, delegated: bool) -> dict:
    """Enforce at both dispatch and execution. A model cannot grant its own approval."""
    args = dict(args)
    if tool.name == "datasift_account" and (args.get("commit") or args.get("confirm")):
        raise ValueError("Shared account access can read and preview only. No CRM change was sent.")
    if not delegated:
        return args
    if any(args.get(k) for k in ("commit", "confirm", "commit_map")):
        raise ValueError("That needs the operator's direct approval; no action taken.")
    if tool.name == "datasift_account":
        if not isinstance(args.get("action"), str) or args["action"] not in _READS:
            raise ValueError("Delegate a named unmetered read, or use read_objective for a multi-step investigation.")
        values = args.get("args") or {}
        if isinstance(values, str):
            values = json.loads(values)
        if (set(args) - {"action", "args"} or not isinstance(values, dict)
                or {"action", "commit", "confirm", "detail_opens_per_pull"} & set(values)):
            raise ValueError("Only named read inputs are allowed. No permission overrides.")
    elif tool.name in _ESTIMATES:
        args.update(post_note=False, commit_note=False, commit_map=False)
    elif tool.name in {"siftmap_buyer_finder", "market_analysis"}:
        args["spend_usage"] = False
    elif preview_write_tool(tool):
        args["commit"] = False
        args.pop("confirm", None)
    elif tool.name not in {
        "doors_to_deal", "lead_management_kpi_qa", "lm_hygiene_audit", "acq_hygiene_audit",
        "datasift_record_lookup", "kpi_engine",
        "market_weather", "property_counts", "value_band", "buy_box", "leads_overlay",
        "unique_buyers", "demand_score", "farm_rank", "closed_deal_overlay",
    }:
        raise ValueError("No delegated read policy for this tool.")
    elif tool.name in {"unique_buyers", "demand_score", "farm_rank", "closed_deal_overlay"}:
        args["spend_usage"] = False
    if tool.name == "datasift_record_lookup" and not (args.get("address") or args.get("uuid")):
        raise ValueError("Missing address or record ID for the lookup.")
    if tool.name in {
        "doors_to_deal", "market_weather", "property_counts", "unique_buyers", "market_analysis",
        "value_band", "demand_score", "farm_rank", "buy_box", "closed_deal_overlay", "leads_overlay",
    } and not (args.get("county") and args.get("state")):
        raise ValueError("Missing county or state for this assignment.")
    for field in tool.schema.get("input_schema", {}).get("required", []):
        if not args.get(field):
            raise ValueError(f"Missing {field} for {tool.name}.")
    return args


_DIRECT = {
    "underwrite": re.compile(r"\bunderwrit\w*|\boffer package\b|\bquick screen\b"),
    "siftmap_buyer_finder": re.compile(
        r"\bbuyers? (?:list|finder)\b|\bcash buyers?\b|\bfind (?:me |the |some )?buyers?\b"
        r"|\bwho(?:'s| is| are)? (?:buying|the buyers?)\b|\bbuyers? (?:for|around|near|in)\b"
    ),
    "market_analysis": re.compile(
        r"\bmarket (?:analysis|research)\b|\bbest zips?\b|\bbest zip codes?\b"
        r"|\banalyze (?:the )?(?:market|county)\b|\bwhere (?:should|do) we market\b"
    ),
}
_NO_WRITE = re.compile(
    r"\b(?:don't|dont|do not|no|without|never|skip)\b[^.!?;]{0,30}\b(?:post|tag|upload|pdf|board|record|writ\w*|save)\b"
    r"|\b(?:preview|dry run|just show|only show|show me first)\b"
)
_NO_SPEND = re.compile(
    r"\b(?:don't|dont|do not|no|without|never|avoid)\b[^.!?;]{0,40}\b(?:spend\w*|usage|credits?|paid|charg\w*)\b"
    r"|\bfree (?:records?|opens?|reads?) only\b"
)


_UNIT_RE = re.compile(r"\b(?:apt|apartment|unit|ste|suite|lot|bldg|building)\s+([a-z0-9-]+)\b|#\s*([a-z0-9-]+)\b")
_STOP_AFTER_ADDRESS = re.compile(
    r"\b(?:but|without|and|or|please|for|don't|dont|do not|no|never|skip|quick|full|mode|arv|buyers?)\b"
)


def _norm_addr(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", str(text or "").casefold()).split())


def _address_matches_operator(operator_text: str, tool_address: str) -> bool:
    """Require the tool's address to match the full address in the operator's words."""
    raw_addr = str(tool_address or "").strip()
    norm_addr = _norm_addr(raw_addr)
    norm_text = _norm_addr(operator_text)
    if not norm_addr or not re.match(r"^\d+\w*\s+[a-z0-9]+", norm_addr):
        return False
    if re.search(rf"\b{re.escape(norm_addr)}\b", norm_text):
        return True
    parts = [_norm_addr(p) for p in raw_addr.split(",") if _norm_addr(p)]
    if not parts:
        return False
    street = parts[0]
    hit = re.search(rf"\b{re.escape(street)}\b", norm_text)
    if not hit:
        return False
    # Check unit conflicts in either direction.
    addr_units = [m.group(1) or m.group(2) for m in _UNIT_RE.finditer(raw_addr.casefold())]
    text_units = [m.group(1) or m.group(2) for m in _UNIT_RE.finditer(operator_text.casefold())]
    if addr_units != text_units and (addr_units or text_units):
        return False
    # If the operator supplied locality tokens after the street, they must not conflict with tool_address.
    tail = norm_text[hit.end():].strip()
    stop = _STOP_AFTER_ADDRESS.search(tail)
    if stop:
        tail = tail[:stop.start()].strip()
    if tail:
        tail_zips = re.findall(r"\b\d{5}\b", tail)
        addr_zips = re.findall(r"\b\d{5}\b", norm_addr)
        if tail_zips and addr_zips and tail_zips[0] != addr_zips[0]:
            return False
        if tail_zips and not addr_zips:
            return False
        addr_words = set(norm_addr.split())
        tail_words = [w for w in tail.split() if len(w) >= 2]
        if tail_words and any(w not in addr_words for w in tail_words):
            return False
    return True


def direct_grants(payload: dict, args: dict, tool_name: str) -> list[str]:
    """Underwrite and buyer finder: the operator asking for it in their own words is the approval.

    Underwrite gets usage and the record write (note, tags, PDF) unless they hold one back.
    The buyer finder gets paid opens. A teammate's request or a rerun grants nothing.
    """
    pattern = _DIRECT.get(tool_name)
    if pattern is None or not payload.get("operator_id") or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id",
    )):
        return []
    text = " ".join(str(payload.get("text") or "").replace("’", "'").casefold().split())
    if not pattern.search(text) or re.search(r"\b(?:how (?:do|does|would|could)|what happens|explain|(?<!where )should we)\b", text):
        return []
    grants = [] if _NO_SPEND.search(text) else ["commit_map"]
    if tool_name == "underwrite":
        if not _address_matches_operator(text, str(args.get("address") or "")):
            return []
        if "commit_map" not in grants:
            return []
        if not _NO_WRITE.search(text):
            grants.append("post")
    return grants


def apply_direct(tool_name: str, args: dict, grants) -> dict:
    """Grants replace whatever the model put in post / spend_usage."""
    args = dict(args)
    args["spend_usage"] = "commit_map" in grants
    if tool_name == "underwrite":
        args["post"] = "post" in grants
    return args


def approvals(payload: dict, args: dict, tool_name: str) -> list[str]:
    """Derive grants from the authenticated operator turn, never tool input or a teammate's request."""
    if not payload.get("operator_id") or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id",
    )):
        return []
    text = " ".join(str(payload.get("text") or "").replace("’", "'").casefold().split())
    if re.search(r"\b(?:no|not|never|don't|dont|without|should|would|if|unless|avoid|except|maybe|might|"
                 r"preview|example|explain|how to|how do|how can|what happens|what does|could we)\b", text):
        return []
    # Don't infer which report to publish or expand a partial address to a different city.
    named = [name for name, pattern in _ESTIMATES.items() if pattern.search(text)]
    address = " ".join(re.findall(r"\w+", str(args.get("address") or "").casefold()))
    request = " ".join(re.findall(r"\w+", text))
    if (named != [tool_name] or not re.match(r"\d+\w* \w", address)
            or f" {address} " not in f" {request} "):
        return []
    grants = []
    if re.search(r"\b(?:post|put|write|save) (?:it |that |the |this |a |my |your |comps? |rehab |"
                 r"report |summary |estimate |results? |on |to |record |message )*(?:board|note)\b", text):
        grants.append("post_note")
    if re.search(r"\b(?:i (?:approve|authorize)|use|spend) (?:the |my |our )?(?:property usage|siftmap usage|credits)\b", text):
        grants.append("commit_map")
    return grants


def branch(agent: Agent, tool: skills.Tool, args: dict, ask: str, *, delegated=False, expected="", operator=None) -> dict:
    inputs = scoped_args(tool, args, delegated=delegated)
    grants = []
    if tool.name in _ESTIMATES and not delegated:
        grants = approvals(operator or {}, inputs, tool.name)
    elif tool.name in _DIRECT and not delegated:
        grants = direct_grants(operator or {}, inputs, tool.name)
    # Never replay an estimate, reported write or metered detail after a lost worker.
    safe = tool.name in {"datasift_record_lookup", "doors_to_deal"} or (
        tool.name == "datasift_account" and inputs.get("action") in _READS
        and not inputs.get("commit") and not inputs.get("confirm")
    )
    return dict(
        target_agent=agent.name, task_type="skill_job", retry_key=_args_key(agent.name, tool.name, inputs),
        payload=dict(tool=tool.name, skill=tool.skill, args=inputs, text=ask, expected=expected,
                     safe_retry=safe, delegated=delegated, approvals=grants),
    )


def analysis(agent: str, request: str, inputs: dict, expected: str) -> dict:
    return dict(
        target_agent=agent, task_type="specialist",
        retry_key=_args_key(agent, "analysis", {"request": request, "inputs": inputs}),
        payload=dict(text=request, inputs=inputs, expected=expected, safe_retry=True, delegated=True),
    )


def investigation(agent: str, request: str, inputs: dict, expected: str) -> dict:
    """A private controller, not a transfer, a preselected tool, or a grant of authority."""
    from . import objectives

    objective = objectives.contract(request, expected=expected, private=True)
    if inputs.get("board") and "board" in objective["required_data"]:
        objective["board"] = str(inputs["board"]).strip()
    return dict(
        target_agent=agent, task_type="read_objective",
        retry_key=_args_key(agent, "read_objective", {"request": request, "inputs": inputs, "expected": expected}),
        payload=dict(text=request, inputs=inputs, expected=expected, objective=objective,
                     safe_retry=True, delegated=True, read_only=True),
    )


def neighborhood_pick(child: dict) -> dict | None:
    """Save only a direct, single-name autocomplete. A county-wide total isn't a picker."""
    data = child.get("payload") or {}
    call = data.get("args") or {}
    evidence = (child.get("result") or {}).get("evidence") or {}
    if (data.get("delegated") or data.get("tool") != "datasift_account"
            or not isinstance(call, dict) or call.get("action") != "map-search"
            or not isinstance(evidence, dict) or not evidence.get("ok")):
        return None
    facts = evidence.get("facts")
    result = facts.get("result") if isinstance(facts, dict) else None
    if not isinstance(result, dict) or "total" in result:
        return None
    typed, choices = result.get("typed"), result.get("neighborhoods")
    if (not isinstance(typed, list) or len(typed) != 1 or not isinstance(choices, list)
            or not choices or not all(isinstance(name, str) and name.strip() for name in choices)):
        return None
    # An old or incomplete checkpoint must not fail delivery or drop filters.
    try:
        args = call.get("args")
        if isinstance(args, str):
            args = json.loads(args)
        query = args.get("query") if isinstance(args, dict) else None
        if isinstance(query, str):
            query = json.loads(query)
    except ValueError:
        return None
    if not isinstance(query, dict):
        return None
    # Mirror map_search's optional "ask" wrapper without overwriting any other filters.
    ask = query.get("ask")
    query = {**ask, **query} if isinstance(ask, dict) else query.copy()
    query.pop("ask", None)
    if query.get("filters") is not None and not isinstance(query["filters"], dict):
        return None
    query["filters"] = dict(query.get("filters") or {})
    for part in (query, query["filters"]):
        part.pop("neighborhood", None)
        part.pop("neighborhoods", None)
    return {"choices": choices, "args": {**args, "query": query}}


def _summarize(
    agent: Agent,
    *,
    ask: str,
    label: str,
    raw: str,
    is_error: bool,
) -> tuple[str, dict]:
    """Turn tool JSON into a short business answer for text + voice."""
    from . import llm, spend

    ask = (ask or "").strip() or f"What did we learn from {label}?"
    clipped = raw if len(raw) <= 6000 else raw[:6000] + " …[truncated]"
    system = (
        f"You are {agent.label}, talking to the real-estate operator. "
        "Answer in plain business language. Lead with the answer to their question. "
        "No JSON, no code fences, no skill or tool names (never say datasift account). "
        "2–6 short sentences. If the data is missing or errored, say that plainly. "
        "Dates and counts matter — include them when present."
    )
    user = (
        f"They asked:\n{ask}\n\n"
        f"You looked up: {label}\n"
        f"{'The lookup failed.' if is_error else 'Here is what came back:'}\n{clipped}"
    )
    usage: dict = {}
    try:
        specs = [agent.model_spec]
        response = llm.complete_with_fallback(
            specs,
            system=system,
            messages=[{"role": "user", "content": user}],
            max_tokens=400,
            timeout=45,
        )
        text = "\n".join(
            b.get("text") or "" for b in response.content if b.get("type") == "text"
        ).strip()
        usage = response.usage()
        if response.failed:
            usage["failed_attempts"] = spend.billable(response.failed)
        if text:
            return text, usage
    except Exception as exc:  # noqa: BLE001 — never leave them with raw JSON
        print(f"[jobs] summarize failed: {type(exc).__name__}", flush=True)
        if isinstance(exc, llm.LLMError):
            usage = {"failed_attempts": spend.attempts(exc, agent.name)}
    if is_error:
        return f"I couldn't verify {label}.", usage
    return f"I got {label} back but couldn't summarize it.", usage


def run_skill_job(agent: Agent, payload: dict) -> dict[str, Any]:
    """A result is evidence, never an announcement or an instruction."""
    tool_name = str(payload.get("tool") or "")
    skill = str(payload.get("skill") or "")
    tools = {t.name: t for t in skills.tools_for(agent)}
    tool = tools.get(tool_name)
    if tool is None or skill != tool.skill:
        return {"ok": False, "error": f"{agent.label} no longer has that skill installed and routed."}
    if payload.get("read_only") and tool.name != "datasift_account":
        return {"ok": False, "error": "Private investigations can only use unmetered account reads."}
    delegated = bool(payload.get("delegated") or payload.get("read_only"))
    try:
        args = scoped_args(tool, payload.get("args") or {}, delegated=delegated)
    except ValueError as exc:
        return {"ok": False, "source": tool_name, "error": str(exc)}
    if tool_name in _ESTIMATES:
        # Recheck the saved direct request against the actual job inputs. A delegated
        # instruction, an earlier grant or a changed tool/address cannot authorize a post.
        request = {"operator_id": payload.get("operator_id"), "text": payload.get("text"), "delegated": delegated}
        grants = set(payload.get("approvals") or []) & set(approvals(request, args, tool_name))
        if "post_note" not in grants:
            args.update(post_note=False, commit_note=False)
        if args.get("commit_map") and "commit_map" not in grants:
            return {"ok": False, "source": tool_name, "error": "No direct property usage approval for this address."}
    if tool_name in _DIRECT:
        request = {"operator_id": payload.get("operator_id"), "text": payload.get("text"), "delegated": delegated}
        grants = set(payload.get("approvals") or []) & set(direct_grants(request, args, tool_name))
        args = apply_direct(tool_name, args, grants)
        if tool_name == "underwrite" and "commit_map" not in grants:
            return {"ok": False, "source": tool_name, "error": "Underwrite runs only on the operator's own request naming the address."}
    label = outcome_label(tool, args)
    attachments: list[dict] = []
    out, is_error = skills.run_tool(tool, args, attachments, private=delegated)
    try:
        facts = json.loads(out)
    except ValueError:  # A long result may have been clipped to the prompt budget.
        facts = out
    result = dict(ok=not is_error, source=label, tool=tool_name, skill=skill,
                  facts=privacy.mask_phones(facts), attachments=privacy.mask_phones(attachments))
    if is_error:
        reason = facts.get("error") if isinstance(facts, dict) else None
        result["error"] = str(reason or f"No verified result for {label}.")[:300]
    # Legacy jobs already in the queue have no waiting owner to synthesize their answer.
    if not payload.get("owner"):
        answer, usage = _summarize(agent, ask=payload.get("ask", ""), label=label, raw=out, is_error=is_error)
        result.update(answer=privacy.mask_phones(answer), usage=usage)
    return result
