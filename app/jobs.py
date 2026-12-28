"""Written, scoped assignments. Jobs return findings; only the owner can publish."""
from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

from clients import address_match

from . import privacy, quotes, skills, state, usage
from .registry import Agent

from datasift_account import plan_digest, write_plans  # noqa: E402 — skills puts clients/ on sys.path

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
_NOT_YES = re.compile(
    r"\?|\b(?:no|nope|nah|not|don't|dont|do not|never|cancel|stop|hold off|hold on|wait|later|tomorrow|tonight"
    r"|next (?:week|month|time)|someday|eventually|if|unless|maybe|perhaps|might|once|whether|in case"
    r"|can we|could we|should we|shall we|would it|is it)\b",
    re.I,
)
_LIVE = ("previewed", "in_flight", "done")
_MAX_PREVIEWS = 30
APPROVAL_TTL_SECONDS = 6 * 3600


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


def record_preview(payload: dict, tool_name: str, args: dict, out: str, *, supersede: bool = True,
                   revision: str = "") -> None:
    """supersede False = a corrected preview of one item; the rest of its plan stays approvable.
    `revision` is the installed skill and assignment the preview ran on (skills.revision)."""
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
    op_id = str(payload.get("operator_id") or "")
    material = preview_material(parsed)
    entry = {
        "tool": tool_name,
        "fp": fp,
        "turn_id": turn,
        "operator_id": op_id,
        "conversation_id": str(payload.get("conversation_id") or ""),
        "confirm_code": _extract_confirm_code(parsed),
        "labels": _labels(args),
        "status": "previewed",
        "op": hashlib.sha1(f"{scope}|{tool_name}|{fp}|{turn}".encode()).hexdigest()[:20],
        # What the operator saw: resolved targets, before/after bodies and price, frozen at preview.
        "plans": material["plans"],
        "digest": material["digest"],
        "revision": revision,
        "expires_at": time.time() + APPROVAL_TTL_SECONDS,
    }

    def _add(old):
        items = [i for i in (old if isinstance(old, list) else []) if isinstance(i, dict)]
        for item in items:
            # A newer plan replaces every unapproved item the operator saw before it.
            if (supersede and item.get("operator_id") == op_id and _status(item) == "previewed"
                    and item.get("turn_id") != turn):
                item["status"] = "superseded"
        items = [i for i in items if not (i.get("tool") == tool_name and i.get("fp") == fp and _status(i) == "previewed")]
        items.append(entry)
        while len(items) > _MAX_PREVIEWS:
            drop = next((i for i in items if _status(i) != "in_flight"), items[0])
            items.remove(drop)
        return items, entry

    state.update(scope, _add)


def preview_material(parsed: Any) -> dict:
    """The parts of a preview an approval covers. Write plans when the skill shows them,
    otherwise the whole result (counts, before and after values) minus its instructions."""
    plans = write_plans(parsed)
    if plans:
        digests = [plan_digest(p) for p in plans]
        return {"plans": digests, "digest": hashlib.sha256("|".join(sorted(digests)).encode()).hexdigest()[:24]}
    body = parsed.get("result", parsed) if isinstance(parsed, dict) else parsed

    def strip(node: Any) -> Any:
        if isinstance(node, dict):
            return {k: strip(v) for k, v in node.items() if k not in ("next", "note", "hint")}
        if isinstance(node, list):
            return [strip(v) for v in node]
        return node

    raw = json.dumps(strip(body), sort_keys=True, default=str)
    return {"plans": [], "digest": hashlib.sha256(raw.encode()).hexdigest()[:24]}


def approved_entry(payload: dict, tool_name: str, args: dict) -> dict | None:
    items = state.get(_preview_scope(payload))
    items = items if isinstance(items, list) else []
    return _entry(items, tool_name, write_fingerprint(tool_name, args), str(payload.get("operator_id") or ""))


def retire_write(payload: dict, tool_name: str, args: dict, status: str, reason: str) -> None:
    """Take an approved-but-unsent item out of play (stale, revoked). It needs a new preview."""
    fp = write_fingerprint(tool_name, args)
    op_id = str(payload.get("operator_id") or "")

    def _retire(old):
        items = list(old) if isinstance(old, list) else []
        entry = _entry(items, tool_name, fp, op_id)
        if entry is not None and _status(entry) == "previewed":
            entry.update(status=status, reason=reason)
        return items, None

    state.update(_preview_scope(payload), _retire)


def withdraw_previews(payload: dict, reason: str = "canceled", *, tx=None) -> int:
    """Cancel or stop: every unsent approval this operator has in the conversation is withdrawn.
    Pass the caller's bus transaction to do it inside the same locked step."""
    op_id = str(payload.get("operator_id") or "")

    def _withdraw(old):
        items = list(old) if isinstance(old, list) else []
        n = 0
        for item in items:
            if isinstance(item, dict) and item.get("operator_id") == op_id and _status(item) == "previewed":
                item.update(status="canceled", reason=reason)
                n += 1
        return items, n

    key = _preview_scope(payload)
    if tx is None:
        return state.update(key, _withdraw) or 0
    items, n = _withdraw(tx.get(key, lock=True))
    if n:
        tx.put(key, items)
    return n


def _status(item: dict) -> str:
    if item.get("used"):
        return "done"
    return str(item.get("status") or "previewed")


def _labels(args: dict) -> list[str]:
    """Names the operator can use to pick one item out of a plan ('only the Hot tag')."""
    out = []
    for key, value in (args or {}).items():
        if key in ("commit", "confirm", "action") or not isinstance(value, str):
            continue
        words = " ".join(re.sub(r"[^a-z0-9]+", " ", value.casefold()).split())
        if len(words) >= 2:
            out.append(words)
    return out


def _named(item: dict, text: str) -> bool:
    plain = " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())
    return any(re.search(rf"\b{re.escape(label)}\b", plain) for label in item.get("labels") or [])


def _entry(items: list, tool_name: str, fp: str, op_id: str) -> dict | None:
    return next((i for i in reversed(items)
                 if isinstance(i, dict) and i.get("tool") == tool_name and i.get("fp") == fp
                 and i.get("operator_id") == op_id and _status(i) in _LIVE), None)


def check_write_approval(payload: dict, heard: str, tool_name: str, args: dict, *, managed: bool = False) -> str:
    if not (args.get("commit") or args.get("confirm")):
        return ""
    if managed or not payload.get("operator_id") or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id", "read_only",
    )):
        return "That needs the operator's direct approval; no action taken."
    items = state.get(_preview_scope(payload))
    items = items if isinstance(items, list) else []
    op_id = str(payload.get("operator_id") or "")
    match = _entry(items, tool_name, write_fingerprint(tool_name, args), op_id)
    if match and _status(match) in ("in_flight", "done"):
        return ""  # reserve_write reports the earlier attempt; nothing runs twice.
    text = " ".join(str(heard or "").replace("’", "'").casefold().split())
    if _NO_WRITE.search(text):
        return "The operator asked not to save or write. Preview only."
    turn = _turn_id(payload)
    if not match or (turn and match.get("turn_id") == turn):
        return "No matching preview from an earlier turn. Preview first, then commit after the operator approves."
    if match.get("expires_at") is not None and float(match["expires_at"]) < time.time():
        return "That preview expired. Preview it again and ask the operator to approve the new one."
    if _NOT_YES.search(text):
        return "The operator's reply is not a clear yes to this change. Nothing was written."
    code = str(match.get("confirm_code") or "").strip()
    if code:
        if code.casefold() not in text or str(args.get("confirm") or "").strip() != code:
            return f"This change requires the operator to reply with confirm code {code} on a later turn."
    elif not _WRITE_APPROVAL.search(text):
        return "The operator has not approved committing this previewed change yet."
    plan = [i for i in items if i.get("turn_id") == match.get("turn_id") and i.get("operator_id") == op_id
            and _status(i) == "previewed"]
    named = [i for i in plan if _named(i, text)]
    if len(plan) > 1 and named and match not in named:
        return "The operator approved only part of that plan, and not this item. Nothing was written."
    return ""


def reserve_write(payload: dict, tool_name: str, args: dict) -> dict:
    """Mark the approved preview in flight before the CRM call, in one locked step.

    Keyed by the preview, not the task, so a new task, a retry or a second worker sees the
    first attempt. An attempt that never finished stays blocked until someone checks DataSift
    and previews it again."""
    fp = write_fingerprint(tool_name, args)
    op_id = str(payload.get("operator_id") or "")
    task_id = str(payload.get("task_id") or "")

    def _claim(old):
        items = list(old) if isinstance(old, list) else []
        entry = _entry(items, tool_name, fp, op_id)
        if entry is None:
            return items, {"status": "missing"}
        status = _status(entry)
        if status == "done":
            return items, {"status": "done", "out": entry.get("out") or json.dumps({"ok": True}),
                           "is_error": bool(entry.get("is_error")), "op": entry.get("op")}
        if status == "in_flight":
            return items, {"status": "in_flight", "op": entry.get("op")}
        entry.update(status="in_flight", task_id=task_id)
        return items, {"status": "reserved", "op": entry.get("op")}

    return state.update(_preview_scope(payload), _claim)


def finish_write(payload: dict, tool_name: str, args: dict, out: str, is_error: bool, *, status: str = "done") -> None:
    """status "stale" = the client refused the send because the target moved: nothing went out."""
    fp = write_fingerprint(tool_name, args)
    op_id = str(payload.get("operator_id") or "")

    def _done(old):
        items = list(old) if isinstance(old, list) else []
        entry = _entry(items, tool_name, fp, op_id)
        if entry is not None and _status(entry) == "in_flight":
            entry.update(status=status, out=out, is_error=bool(is_error))
        return items, None

    state.update(_preview_scope(payload), _done)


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


_POST_REPORT = re.compile(
    r"\b(?:post|put|write|save) (?:it |that |the |this |a |my |your |comps? |rehab |"
    r"report |summary |estimate |results? |on |to |record |message )*(?:board|note)\b"
)
_USE_USAGE = re.compile(
    r"\b(?:i (?:approve|authorize)|use|spend) (?:the |my |our )?(?:property usage|siftmap usage|credits)\b"
)
_STOP_AFTER_ADDRESS = re.compile(
    r"\b(?:but|without|and|or|please|pls|for|with|using|then|also|today|now|asap|thanks?|"
    r"don t|dont|do not|no|never|skip|quick|full|mode|arv|buyers?)\b"
)


def _address_matches_operator(operator_text: str, tool_address: str) -> bool:
    """The tool's address must carry every unit, city, state and ZIP the operator typed, and nothing else."""
    raw_addr = str(tool_address or "").strip()
    street = address_match.parse(raw_addr)["street"]
    if not re.match(r"^\d+\w*\s+[a-z0-9]+", street):
        return False
    text = address_match.canonical(operator_text)
    hit = re.search(rf"\b{re.escape(street)}\b", text)
    if not hit:
        return False
    tail = text[hit.end():].strip()
    stop = _STOP_AFTER_ADDRESS.search(tail)
    if stop:
        tail = tail[:stop.start()].strip()
    said = f"{street}, {tail}" if tail else street
    return address_match.compare(said, raw_addr) == "match"


def _fold(text: str) -> str:
    return " ".join(str(text or "").replace("’", "'").casefold().split())


def _asked(text: str, request: re.Pattern) -> bool:
    """They asked for it themselves, in one unbroken piece. A quote or a written-out example isn't asking."""
    return any(request.search(_fold(quotes.without_examples(piece, request))) for piece in quotes.pieces(text))


def _place_words(text: str) -> set[str]:
    text = str(text or "")
    words, _ = address_match.locality(text)
    unit = address_match.unit_of(text)
    return (words | set(re.findall(r"\b\d{5}\b", text)) | ({f"unit {unit}"} if unit else set())) - {"county"}


def quoted_place(text: str, args: dict) -> str:
    """The place this would run on, when only a quote named it. A place from the conversation is fine."""
    cited = _place_words("\n".join(quotes.cited(text)))
    if not cited:
        return ""
    own = _place_words(quotes.own_words(text))
    named = False
    for field in ("address", "zip", "county", "city", "neighborhood", "state"):
        place = _place_words(args.get(field) or "")
        if field == "state" and named:
            continue  # They named the county or address. Its state can come from what they quoted.
        if place & cited - own:
            return str(args[field]).strip()
        named = named or bool(place and place <= own)
    return ""


def direct_grants(payload: dict, args: dict, tool_name: str) -> list[str]:
    """Underwrite, buyer finder and market analysis: the operator asking for it in their own words is the approval.

    Underwrite gets usage and the record write (note, tags, PDF) unless they hold one back.
    The other two get paid opens. A teammate's request, a rerun, or a request or place that is only in a quote
    grants nothing. Anything that holds spending or posting back counts wherever it is in the message.
    """
    pattern = _DIRECT.get(tool_name)
    if pattern is None or not payload.get("operator_id") or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id",
    )):
        return []
    said = str(payload.get("text") or "")
    text = _fold(said)
    if (not _asked(said, pattern) or quoted_place(said, args)
            or re.search(r"\b(?:how (?:do|does|would|could)|what happens|explain|(?<!where )should we)\b", _fold(quotes.doubts(said)))):
        return []
    grants = [] if _NO_SPEND.search(text) else ["commit_map"]
    if tool_name == "underwrite":
        address = str(args.get("address") or "")
        if not all(any(_address_matches_operator(part, address) for part in parts)
                   for parts in (quotes.pieces(said), [quotes.own_words(said)])):
            return []
        if "commit_map" not in grants:
            return []
        if not _NO_WRITE.search(text):
            grants.append("post")
    return grants


def turn_grants(tool_name: str) -> list[str]:
    """What an operator's own request can grant this tool beyond its input flags (skill manifests)."""
    if tool_name in _DIRECT:
        return ["commit_map", "post"] if tool_name == "underwrite" else ["commit_map"]
    if tool_name in _ESTIMATES:
        return ["post_note", "commit_map"]
    return []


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
    said = str(payload.get("text") or "")
    if (re.search(r"\b(?:no|not|never|don't|dont|without|unless|avoid|except)\b", _fold(said))
            or re.search(r"\b(?:should|would|if|maybe|might|preview|example|explain|how to|how do|how can|what happens|"
                         r"what does|could we)\b", _fold(quotes.doubts(said)))):
        return []
    # Don't infer which report to publish or expand a partial address to a different city.
    named = [name for name, pattern in _ESTIMATES.items() if _asked(said, pattern)]
    address = " ".join(re.findall(r"\w+", str(args.get("address") or "").casefold()))
    requests = [" ".join(re.findall(r"\w+", _fold(piece))) for piece in quotes.pieces(said)]
    if (named != [tool_name] or not re.match(r"\d+\w* \w", address)
            or not any(f" {address} " in f" {request} " for request in requests)):
        return []
    grants = []
    if _asked(said, _POST_REPORT):
        grants.append("post_note")
    if _asked(said, _USE_USAGE):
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
    if usage.refuses((operator or {}).get("text") or "") and (operator or {}).get("operator_id"):
        grants = [g for g in grants if g != "commit_map"]
    return dict(
        target_agent=agent.name, task_type="skill_job", retry_key=_args_key(agent.name, tool.name, inputs),
        payload=usage.stamp(dict(tool=tool.name, skill=tool.skill, args=inputs, text=ask, expected=expected,
                                 safe_retry=safe, delegated=delegated, approvals=grants,
                                 skill_revision=skills.revision(agent, tool.skill) if tool.skill else "")),
    )


def analysis(agent: str, request: str, inputs: dict, expected: str) -> dict:
    return dict(
        target_agent=agent, task_type="specialist",
        retry_key=_args_key(agent, "analysis", {"request": request, "inputs": inputs}),
        payload=usage.stamp(dict(text=request, inputs=inputs, expected=expected, safe_retry=True, delegated=True)),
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
        payload=usage.stamp(dict(text=request, inputs=inputs, expected=expected, objective=objective,
                                 safe_retry=True, delegated=True, read_only=True)),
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
    queued = payload.get("skill_revision")
    if queued and skill and queued != skills.revision(agent, skill):
        # Never run a replacement version the operator didn't ask for. Jobs queued before this check carry none.
        return {"ok": False, "paused": True, "error": (
            f"{agent.label}'s {skill} skill or its settings changed after this was queued. Nothing ran. Ask again "
            "to run it on the current version.")}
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
