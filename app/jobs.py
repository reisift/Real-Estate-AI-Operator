"""Written, scoped assignments. Jobs return findings; only the owner can publish."""
from __future__ import annotations

import dataclasses
import hashlib
import json
import re
import time
import uuid
from typing import Any

from clients import address_match

from . import asks, batch, config, intent, privacy, quotes, skills, state, usage
from .registry import Agent, load_agents
from .scope import STATE_CODES

from datasift_account import plan_digest, write_plans  # noqa: E402 — skills puts clients/ on sys.path
from throttle import account_id  # noqa: E402

MAX_BRANCHES = 8

# Tools that must stay on the turn (fast, conversational). Everything with a
# skill folder goes to the background — except fast datasift_account reads.
_INLINE = frozenset({
    "hand_off",
    "delegate",
    "update_brain",
    "propose_lesson",
    "list_lesson_proposals",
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


# A yes to a write is read the way a batch yes is: every word has to belong to it. Anything left over
# ("but make it $150,000", "as a draft", "for the other filter") means they want something else.
_SAVE = r"(?:save|create|make|apply|commit|do|approve|confirm|ship|submit|build|add|set up|go with|go ahead with|proceed with)"
_EVERY_ONE = r"(?P<every>all of (?:it|them|these|those)|all|everything)"
_ALL_OF_IT = (r"(?:the |this |that |these |those |your |my |all the )?(?:(?P<every>changes|updates|plan|whole thing)|change|update)",
              _EVERY_ONE, r"(?:it|this|that|(?P<them>them|these|those))")
# What a preview changes, by the word in its action or else its tool, and what people call it. "Save the tag"
# is only a yes to a tag. A new write tool needs its word here before its own noun counts; "yes" always works.
_FILTER = r"filter preset|preset|filter"
_OBJECTS = (
    ("phone-tag", r"phone tag|tag"), ("tag", r"(?:property )?tag"), ("list", r"(?:custom )?list"),
    ("status", r"(?:property )?status"), ("option", r"option"), ("field", r"(?:custom )?field"), ("group", r"(?:field )?group"),
    ("folder", r"folder"), ("board", r"(?:siftline )?board"), ("column", r"column|phase"), ("card", r"card"),
    ("sequence", r"sequence|automation"), ("preset", r"preset"), ("price", r"price book|price|rate|tier"),
    ("lesson", r"lesson"),
)
_CALLED = {  # The same word means something narrower in these tools.
    ("siftmap_filter_presets", "preset"): rf"(?:siftmap |map )?(?:{_FILTER})",
    ("records_filter_presets", "preset"): rf"(?:records? )?(?:{_FILTER})",
    ("task_presets", "preset"): r"(?:task )?preset", ("task_presets", "group"): r"(?:preset )?group|folder",
}
# What we call it when we ask which one they mean, where its own word isn't enough to tell two tools apart.
_SPOKEN = {
    ("siftmap_filter_presets", "preset"): "SiftMap preset", ("records_filter_presets", "preset"): "Records preset",
    ("task_presets", "preset"): "task preset", ("task_presets", "group"): "preset group", ("custom_fields", "group"): "field group",
}
_PLAIN_YES = (
    r"perfect|lgtm|correct|exactly|good to go|all good|i confirm|make it (?:so|happen)|fine|"
    r"(?:that's|that is|that|it|this|they|these|those)(?: all)? (?:looks?|sounds?|is|are) (?:good|great|right|correct|fine|perfect)(?: to me)?|"
    r"(?:that's|it's|they're) (?:good|great|right|correct|fine|perfect)|(?:looks|sounds) (?:right|correct|perfect|fine)(?: to me)?|"
    r"i'?m (?:good|happy|fine|ok(?:ay)?) with (?:it|this|that|them|those)"
)
_AROUND_YES = (
    r"love it|as[ -]is|as shown|as previewed|just like that|exactly like that|like that|the way it is|"
    r"(?:to|in|on) (?:datasift|siftmap|(?:my|the|our) account)"
)
# Said back only when it's what the preview does. "Yes, remove it" on a new preset is a different request.
_ACTION_VERBS = frozenset({"delete", "remove", "rename", "update", "move", "merge", "edit", "set", "reset", "enable",
                           "disable", "archive", "restore", "assign", "post", "replace", "import"})
# The change each of those asks for. "Save", "do" and "apply" ask for whatever the preview shows; these don't.
_ASKS = {
    **{word: word for word in _ACTION_VERBS},
    "create": "create", "make": "create", "build": "create", "add": "create", "set up": "create",
    "edit": "update", "remove": "delete",
    "enable": "on", "activate": "on", "turn on": "on", "switch on": "on",
    "disable": "off", "deactivate": "off", "turn off": "off", "switch off": "off",
}
_ASKED = re.compile(rf"(?:i |let's )?(?P<verb>{'|'.join(sorted(_ASKS, key=len, reverse=True))})\b")
_COUNTS = {"both": 2, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10}
_N = r"\d{1,4}|two|three|four|five|six|seven|eight|nine|ten"
_THESE = r"(?:all|the|these|those|your|my)"
# How many they think they're approving. A bare "go with 2" could mean the second one, so it isn't a count.
_HOW_MANY = (rf"(?:(?P<both>both)|(?:{_THESE} )+(?P<count>{_N})|(?P<some>{_N})(?= (?:of (?:them|these|those)|changes|updates)\b))"
             rf"(?: of (?:them|these|those))?(?:(?: of)?(?: {_THESE})? (?:changes|updates|ones))?")
_NOT_YES = re.compile(
    r"\?|\b(?:no|nope|nah|not|don't|dont|do not|never|cancel|stop|hold off|hold on|wait|later|tomorrow|tonight"
    r"|next (?:week|month|time)|someday|eventually|if|unless|maybe|perhaps|might|once|whether|in case"
    r"|can we|could we|should we|shall we|would it|is it)\b",
    re.I,
)
_LIVE = ("previewed", "in_flight", "done")
_MAX_PREVIEWS = 30
_KEPT = 19  # recent questions and answers to keep for each conversation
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


def _question_scope(payload: dict) -> str:
    return _preview_scope(payload).replace("write_preview:", "approval_question:", 1)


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
                   revision: str = "") -> str:
    """Keep what a preview showed. Returns its ID, or "" when this wasn't a preview.
    supersede False = a corrected preview of one item; the rest of its plan stays approvable.
    `revision` is the installed skill and assignment the preview ran on (skills.revision)."""
    if not payload.get("operator_id"):
        return ""
    try:
        parsed = json.loads(out)
    except ValueError:
        return ""
    if not _is_preview_result(parsed):
        return ""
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
        "action": str((args or {}).get("action") or ""),
        "size": _size(args, parsed),
        "titles": _titles(args, parsed),
        "price_ask": _price_ask(args, parsed) if tool_name == "rehab_price_book" else "",
        "agent": str(payload.get("owner") or ""),
        "shown": 0,  # when the message that came from this turn was posted
        **_change(tool_name, args),
        "status": "previewed",
        "op": hashlib.sha1(f"{scope}|{tool_name}|{fp}|{turn}|{material['digest']}".encode()).hexdigest()[:20],
        # What the operator saw: resolved targets, before/after bodies and price, frozen at preview.
        "plans": material["plans"],
        "digest": material["digest"],
        "revision": revision,
        "account": account_id(),
        "expires_at": time.time() + APPROVAL_TTL_SECONDS,
    }
    if tool_name == LESSON_TOOL:
        # The exact proposal this question is about. Only the runtime reads it back.
        entry.update(labels={}, does=["create"], old="", new="", spelled={}, lesson=dict(args))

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
        return items, entry["op"]

    return state.update(scope, _add)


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


def awaiting_yes(tx, payload: dict) -> set[str]:
    """Agents whose preview this operator can still approve in this conversation."""
    items = tx.get(_preview_scope(payload))
    waiting = set()
    for item in items if isinstance(items, list) else []:
        if (isinstance(item, dict) and _status(item) == "previewed" and item.get("turn_id")
                and item.get("operator_id") == str(payload.get("operator_id") or "")
                and float(item.get("expires_at") or 0) > time.time()):
            if turn := tx.task(item["turn_id"], lock=False):
                waiting.add(turn["target_agent"])
    return waiting


def _status(item: dict) -> str:
    if item.get("used"):
        return "done"
    return str(item.get("status") or "previewed")


def _labels(args: dict) -> dict[str, list[str]]:
    """Names the operator can use to pick one item out of a plan ('only the Hot tag'), and which input each came from."""
    out: dict[str, list[str]] = {}
    for key, value in (args or {}).items():
        if key in ("commit", "confirm", "action") or not isinstance(value, str):
            continue
        if words := _name(value):
            out.setdefault(words, []).append(key)
    return out


def _name(value: Any) -> str:
    words = " ".join(re.sub(r"[^a-z0-9]+", " ", str(value or "").casefold()).split())
    return words if len(words) >= 2 else ""


def _on(value: Any) -> bool:
    return value.strip().casefold() in ("1", "true", "yes", "on") if isinstance(value, str) else bool(value)


def _change(tool: str, args: dict | None) -> dict:
    """What one call does, as the verbs that describe it, and the names it changes from and to.
    The inputs are the ones the write skills read, in the order they read them."""
    args = {k: v for k, v in (args or {}).items() if v not in (None, "") and k not in ("commit", "confirm")}
    given = dict(args)
    action = str(args.pop("action", "")).casefold()
    words, kind = set(re.split(r"[-_ ]", action)), _object(tool, action)[0]
    fields = args.pop("fields", None) or {}
    if isinstance(fields, str):
        try:
            fields = json.loads(fields)
        except ValueError:
            fields = {}
    fields = fields if isinstance(fields, dict) else {}
    # Each name the way they wrote it, for asking about it. Everything else here is lower case.
    spelled = {_name(v): v.strip() for v in (*given.values(), *fields.values()) if isinstance(v, str) and _name(v) and len(v) <= 200}

    def first(source: dict, *keys: str) -> str:
        return next((key for key in keys if source.get(key)), "")

    if words & {"create", "ensure", "apply", "add"}:
        key = first(args, "option", "label", *(("name", "title") if tool == "siftmap_filter_presets" else ("title", "name")), kind)
        return {"does": ["create"], "old": "", "new": _name(args.get(key)), "spelled": spelled}
    key = first(args, *(("filter_id", "id") if tool == "siftmap_filter_presets" else (kind, "label", "title") if kind == "field" else (kind, "title")))
    old, new = _name(args.pop(key, "")), ""
    does = {_ASKS.get(word, word) for word in words & _ACTION_VERBS}
    if "turn" in words:
        does |= words & {"on", "off"}
    if does & {"rename", "update"}:
        # A sequence takes its new title inside `fields`. Everywhere else it can be an input of its own.
        inputs = ("new_title", "rename") if tool == "sequences" else ("new_title", "rename", "title", "name")
        new = _name(args.get(first(args, *inputs)) or fields.get(first(fields, "title", "label", "name")))
        changed = {**args, **fields}
        rest = set(changed) - {"new_title", "rename", "title", "name", "label"}
        if "rename" in does:
            does.add("update")
            if rest - set(dict(_OBJECTS)):  # It also changes a color or an order, so "rename it" is only part of it.
                does.discard("rename")
        elif new and not rest:
            does.add("rename")
        elif not new and rest == {"is_active"}:
            does.add("on" if _on(changed["is_active"]) else "off")
    return {"does": sorted(does), "old": old, "new": new, "spelled": spelled}


def _size(args: dict, parsed: Any = None) -> int:
    """How many things one call changes."""
    return len(_several(args, parsed)) or 1


def _titles(args: dict, parsed: Any = None) -> list[str]:
    """The names in a call that changes several things, the way they were written. [] when we can't tell."""
    names = [v.get("title") or v.get("name") if isinstance(v, dict) else v for v in _several(args, parsed)]
    return [" ".join(n.split()) for n in names] if all(isinstance(n, str) and n.strip() for n in names) else []


_TIERS = {"lipstick": "lipstick", "medium": "medium", "full_gut": "full gut"}


def _item_label(key: object) -> str:
    return str(key or "").replace("_", " ")


_UNITS = {"per_sqft": "per sqft", "per_lf": "per lf", "per_unit": "per unit", "flat": "flat", "pct": "pct"}


def _unit_label(unit: object) -> str:
    return _UNITS.get(str(unit or ""), str(unit or "").replace("_", " "))


def _qty(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return str(value)
    return str(int(number)) if number == int(number) else str(number)


def _present(value: object) -> bool:
    return value is not None and value != ""


def _labor_label(value: object) -> str:
    return "including labor" if value else "materials only"


def _field_ask(name: str, label: str, old: object, new: object, *, reset: bool, show) -> str:
    """One estimate input: created, changed, or removed. Never prints a missing value as None."""
    joiner = " back to " if reset else " to "
    prefix = f"{name} {label}".strip()
    if not _present(old) and _present(new):
        return f"{prefix} {show(new)}".strip()
    if _present(old) and not _present(new):
        return f"{prefix} {show(old)} removed".strip()
    if _present(old) and _present(new) and old != new:
        return f"{prefix} {show(old)}{joiner}{show(new)}".strip()
    return ""


def _item_ask(name: str, row: dict, *, reset: bool) -> str:
    """Name every estimate input that is created, changed or removed, including quantity and units."""
    unit = row.get("new_unit") if _present(row.get("new_unit")) else row.get("old_unit") or row.get("unit")
    unit_bit = f" {_unit_label(unit)}" if unit and unit != "pct" else ""
    money = unit == "pct"
    show_price = (lambda value: str(value)) if money else _rate
    parts = []
    if row.get("old_price") != row.get("new_price") or not _present(row.get("old_price")):
        price = _field_ask(name, "", row.get("old_price"), row.get("new_price"), reset=reset, show=show_price)
        if price:
            parts.append(price + ("" if money else unit_bit))
    qty = _field_ask(name, "quantity", row.get("old_ref_qty"), row.get("new_ref_qty"), reset=reset, show=_qty)
    if qty:
        parts.append(qty + unit_bit)
    unit_change = _field_ask(name, "unit", row.get("old_unit"), row.get("new_unit"), reset=reset, show=_unit_label)
    if unit_change:
        parts.append(unit_change)
    if "old_includes_labor" in row or "new_includes_labor" in row:
        labor = _field_ask(name, "", row.get("old_includes_labor"), row.get("new_includes_labor"),
                           reset=reset, show=_labor_label)
        if labor:
            parts.append(labor)
    for field, label in (("material", "material"), ("labor", "labor"), ("label", "label"), ("category", "category")):
        shown = _field_ask(name, label, row.get(f"old_{field}"), row.get(f"new_{field}"), reset=reset,
                           show=_rate if field in ("material", "labor") else str)
        if shown:
            parts.append(shown)
    if not parts:
        price = _field_ask(name, "", row.get("old_price"), row.get("new_price"), reset=reset, show=show_price)
        parts.append((price or name) + ("" if money else unit_bit))
    return " and ".join(part for part in parts if part and "None" not in part)


def _tier_ask(name: str, row: dict, *, reset: bool) -> str:
    """The rate and the recipe. An unchanged $/sqft is not the change when the items moved."""
    old_rate = row.get("old_price", row.get("old_per_sqft"))
    new_rate = row.get("new_price", row.get("new_per_sqft"))
    old_items = [str(k) for k in (row.get("old_items") or [])]
    new_items = [str(k) for k in (row.get("new_items") or row.get("items") or [])]
    parts = []
    if old_rate != new_rate:
        joiner = " back to " if reset else " to "
        parts.append(f"{name} {_rate(old_rate)}{joiner}{_rate(new_rate)}")
    if old_items != new_items and (old_items or new_items):
        added = [_item_label(k) for k in new_items if k not in old_items]
        removed = [_item_label(k) for k in old_items if k not in new_items]
        bits = []
        if added:
            bits.append("add " + _listed(added))
        if removed:
            bits.append("remove " + _listed(removed))
        recipe = f"{name} recipe"
        if reset:
            recipe += " back to starter"
        if bits:
            recipe += ": " + ", ".join(bits)
        elif new_items:
            recipe += " to " + _listed([_item_label(k) for k in new_items])
        parts.append(recipe)
    if not parts:
        joiner = " back to " if reset else " to "
        parts.append(f"{name} {_rate(old_rate)}{joiner}{_rate(new_rate)}")
    return " and ".join(parts)


def _rate(value: Any) -> str:
    if value is None:
        return ""
    try:
        number = float(value)
    except (TypeError, ValueError):
        text = str(value)
        return "" if text == "None" else text
    return f"${number:g}" if number == int(number) else f"${number}"


def _price_preview(parsed: Any) -> Any:
    """The change a rehab price-book preview showed, or None when this isn't one."""
    if not isinstance(parsed, dict):
        return None
    body = parsed.get("result") if isinstance(parsed.get("result"), dict) else parsed
    writes = body.get("writes") if isinstance(body, dict) else None
    if not (isinstance(writes, list) and writes and isinstance(writes[0], dict)):
        return None
    if "rehab price book" not in str(writes[0].get("target") or ""):
        return None
    return writes[0].get("change")


def _tier_change(row: dict) -> bool:
    """A tier row carries a recipe. The key name alone does not make a custom item a tier."""
    return row.get("old_items") is not None or row.get("new_items") is not None or row.get("items") is not None


def _price_entries(args: dict, parsed: Any = None) -> list | None:
    """The price-book rows this preview actually changes. None when the call isn't a price-book preview."""
    change = _price_preview(parsed)
    if change is None:
        return None
    action = str((args or {}).get("action") or (parsed.get("action") if isinstance(parsed, dict) else "") or "")
    entries: list[dict] = []
    if action == "set_tiers" and isinstance(change, dict):
        for key in ("lipstick", "medium", "full_gut"):
            row = change.get(key)
            if not isinstance(row, dict):
                continue
            old_items, new_items = row.get("old_items"), row.get("new_items") or row.get("items")
            items_moved = isinstance(old_items, list) and isinstance(new_items, list) and list(old_items) != list(new_items)
            moved = row.get("old_per_sqft") != row.get("new_per_sqft") or items_moved
            if not moved:
                continue
            name = _TIERS.get(key, key.replace("_", " "))
            entries.append({"title": name, "ask": _tier_ask(name, row, reset=False)})
        return entries
    if action == "set" and isinstance(change, list):
        for row in change:
            if not isinstance(row, dict):
                continue
            name = str(row.get("key") or "price").replace("_", " ")
            if _tier_change(row):
                entries.append({"title": name, "ask": _tier_ask(_TIERS.get(row.get("key"), name), row, reset=False)})
            else:
                entries.append({"title": name, "ask": _item_ask(name, row, reset=False)})
        return entries
    if action == "reset":
        rows = change.get("changes") if isinstance(change, dict) else None
        if isinstance(rows, list):
            for row in rows:
                if not isinstance(row, dict):
                    continue
                name = str(row.get("key") or "price").replace("_", " ")
                if row.get("ask"):
                    entries.append({"title": name, "ask": str(row["ask"])})
                elif _tier_change(row):
                    entries.append({"title": name, "ask": _tier_ask(name, row, reset=True)})
                else:
                    entries.append({"title": name, "ask": _item_ask(name, row, reset=True)})
            return entries
        reset = change.get("reset") if isinstance(change, dict) else change
        if reset == "all":
            return [{"title": "all prices", "ask": "every saved price back to the starter book"}]
        if isinstance(reset, list):
            return [{"title": str(key).replace("_", " "), "ask": f"{str(key).replace('_', ' ')} back to the starter price"}
                    for key in reset]
        return []
    if action in ("complete_interview", "skip_interview", "use_starter"):
        labels = {"complete_interview": "interview complete", "skip_interview": "interview skipped",
                  "use_starter": "starter prices on this connection"}
        return [{"title": labels[action], "ask": labels[action]}]
    if isinstance(change, list):
        return [{"title": str(row.get("key") or "price").replace("_", " "), "ask": str(row.get("key") or "price")}
                for row in change if isinstance(row, dict)]
    return []


def _price_ask(args: dict, parsed: Any = None) -> str:
    entries = _price_entries(args, parsed)
    if not entries:
        return ""
    return _listed([str(row.get("ask") or row.get("title") or "") for row in entries])


def _several(args: dict, parsed: Any = None) -> list:
    """What the preview says it would create, else every one it was asked for."""
    priced = _price_entries(args or {}, parsed)
    if priced is not None:
        return priced
    result = parsed.get("result") if isinstance(parsed, dict) else None
    shown = result.get("would_create") if isinstance(result, dict) else None
    if isinstance(shown, list) and shown:
        return shown
    args = args or {}
    keys = ("titles", "names", "presets", "updates")
    if args.get("action") == "ensure":  # The tag and list tools take the titles under any of these.
        keys = ("titles", "tags", "lists", "title")
    value = next((args[key] for key in keys if args.get(key)), None)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except ValueError:
            value = [v for v in re.split(r"[,\n]", value) if v.strip()]
    return list(value) if isinstance(value, (list, tuple)) else []


def _object(tool: str, action: str) -> tuple[str, str]:
    """(word, what people call it) for the thing a preview changes, or ("", "") when we can't tell."""
    for text in (action, tool):
        for word, nouns in _OBJECTS:
            if re.search(rf"(?:^|-){word}(?:e?s)?(?:$|-)", re.sub(r"[_ ]", "-", text.casefold())):
                return word, _CALLED.get((tool, word), nouns)
    return "", ""


@dataclasses.dataclass
class _Described:
    """One description in a reply. "The tag Alpha" is one, and its type and name have to fit the same item.
    "The tag and the list" is two."""
    kind: set[int] | None = None  # the items its type could mean; None when they gave only a name
    names: list[set[int]] = dataclasses.field(default_factory=list)  # the items each name could mean
    count: int | None = None  # how many they said; None when they didn't, which is not the same as 0
    places: list[set[int]] = dataclasses.field(default_factory=list)  # the items in each folder or board they said
    leads: bool = False  # the type came first, so it covers the names after it: "the tags Alpha and Bravo"
    many: bool = False  # "tags", not "tag"
    after: bool = False  # straight after a bare name, so it may describe that name: "Bravo, the tag"
    label: str = ""  # the last name they said for it
    closed: bool = False  # a place came after its names, so the next name starts another one

    def items(self) -> set[int]:
        return set().union(*self.names) if self.names else set(self.kind or ())


@dataclasses.dataclass
class _Unclear:
    """The reply fits the plan, but a name in it still means more than one item and they didn't say they want them all."""
    choices: list[set[int]]


class _Unasked:
    """The reply agrees to something but never says what, and no question we asked fills that in."""


def _described_items(parts: list[_Described], total: Any, placed: set[int]) -> tuple[set[int], list[set[int]], list[set[int]]] | None:
    """Every item the descriptions pick, or None when any one of them doesn't fit a single set of items. Then the
    names that still mean more than one item, and which of those they asked for in the plural ("both Alpha tags")."""
    whole: list[_Described] = []
    for part in parts:
        if part.after and not part.names and whole:  # "Bravo, the tag" is one thing, so Bravo has to be a tag.
            last = whole[-1]
            last.names = [name & (part.kind or set()) for name in last.names]
            last.kind, last.count, last.many, last.places = part.kind, part.count, part.many, last.places + part.places
        else:
            whole.append(part)
    for i, part in enumerate(whole):
        for inside in part.places:
            # The place belongs to what was said last. Anything said before it can't be known to sit somewhere else.
            for before in reversed(whole[:i]):
                if before.places:
                    break
                if before.names:
                    before.names = [name & inside | name - placed for name in before.names]
                elif before.items() & placed - inside:
                    return None
            if part.names:
                part.names = [*(name & inside | name - placed for name in part.names[:-1]), part.names[-1] & inside]
            else:
                part.kind = (part.kind or set()) & inside
    shared: list[set[int]] = []
    plural: list[set[int]] = []
    for part in whole:
        fits = part.count is None or part.count == total(part.items())
        several = [name for name in part.names if len(name) > 1]
        if not part.items() or not all(part.names) or not fits and not several:
            return None
        # "The tag Alpha and the tags" could mean the other tags, or all of them.
        if part.count == 1 and any(part.items() < other.items() for other in whole):
            return None
        shared += several
        if fits and (part.count is not None or part.many and len(part.names) == 1):
            plural += several
    return set().union(*(part.items() for part in whole)), shared, plural


def _whole_yes(heard: str, plan: list[dict], about: set[int] | None = None, *, choosing: bool = False,
               posted: tuple | list = ()) -> set[int] | _Unclear | _Unasked | None:
    """Which items of this plan the reply approves, by position, when the entire reply is a yes to it. Else None,
    _Unclear when all that's missing is which of two items a name means, or _Unasked when it names nothing and
    no question says what it's about. None of those approve anything.

    `about` is what the question they're answering covers. "Yea do that" means exactly those items, and nothing
    without one. `choosing` means the question was which of them, so only an answer that says which, or all, counts.
    `posted` is what we've asked them, so pasting one of those messages isn't a no or a question of their own."""
    def plain(said: str) -> str:
        return " ".join(said.replace("`", " ").replace("’", "'").casefold().split())

    if _NOT_YES.search(batch._HARMLESS.sub(" ", plain(quotes.doubts(heard, posted)))):
        return None
    own = quotes.own_words(heard)
    text = plain(own)
    actions = {w for item in plan for w in re.split(r"[-_ ]", str(item.get("action") or "").casefold())}
    verb = rf"(?:i |let's )?(?:{'|'.join([_SAVE, *sorted(_ASKS, key=len, reverse=True)])}) (?:just |only )?"
    # A preview saved before we kept what it does fits no verb but "save", and no "from" or "to".
    does = [set(item.get("does") or ()) for item in plan]
    old, new = ([str(item.get(key) or "") for item in plan] for key in ("old", "new"))
    created = {n for n, verbs in enumerate(does) if "create" in verbs}
    # A preview saved before we kept its size and action could be three tags or a folder, so no count or noun fits it.
    sizes = [float(item.get("size") or "nan") for item in plan]
    objects = [_object(str(item.get("tool") or ""), str(item["action"])) if "action" in item else ("", "") for item in plan]
    kinds = dict.fromkeys(nouns for _, nouns in objects if nouns)

    # (wording, is it a yes, the items it names, where it says they are, only after another described item, the name)
    rules: list[tuple[str, bool, set[int], set[int], bool, str]] = []

    def rule(wording: str, says: bool = False, names=(), inside=(), joined: bool = False, label: str = "") -> None:
        rules.append((wording, says, set(names), set(inside), joined, label))

    def asked(wording: str, names=(), label: str = "") -> None:
        rule(verb + wording, True, names, label=label)
        rule(rf"(?:let's )?(?:turn|switch) {wording} (?P<state>on|off)", True, names, label=label)

    for wording in (_PLAIN_YES, batch._CONSENT):
        rule(wording, True)
    for wording in (batch._FILLER, _AROUND_YES, rf"(?:to |for )?{_EVERY_ONE}",
                    "@?(?:" + "|".join(re.escape(n.casefold()) for n in load_agents()) + ")"):
        rule(wording)
    things = list(_ALL_OF_IT) + ([r"(?:this|that) one"] if len(plan) == 1 else [])
    things.append(_HOW_MANY)
    for thing in things:
        asked(rf"(?:{thing})")
    rule(rf"(?:to |for )?{_HOW_MANY}")
    if plan and all(item.get("tool") == LESSON_TOOL for item in plan):
        rule(r"(?:i |let's )?(?:remember|keep|accept) (?:it|this|that|(?:the |this |that )?lesson)|"
             r"(?:i )?(?:approve|accept)|approved|accepted", True)
    if "detail" in " ".join(actions):
        for thing in (*things, r"(?:the |those )?(?:details?|records?|properties)"):
            rule(rf"(?:open|pull) (?:up )?(?:{thing})", True)
    if codes := "|".join(re.escape(str(i["confirm_code"]).strip().casefold()) for i in plan if str(i.get("confirm_code") or "").strip()):
        rule(rf"(?:(?:with|use|the|my|here's|confirm|confirmation) )*(?:codes?(?: is)?[ :#]*)?(?P<code>{codes})", True)

    # The kind of thing. "The tag" is one tag, so it can't pick from two, and never stands for a list or a preset.
    for nouns in kinds:
        noun = rf"(?P<made>new )?(?P<noun>(?:{nouns})(?:e?s)?)"
        counted = rf"(?:(?P<both>both)|(?:{_THESE} )*(?P<count>{_N}))(?: of)?(?: {_THESE})? "
        thing = rf"(?:{counted}|(?:the |this |that |these |those |your |my |a |all the |all )?){noun}"
        asked(thing)
        rule(rf"(?:to |for )?{counted}{noun}")
        rule(rf"(?:(?P<also>and|plus|&) )?(?:just |only )?{thing}", joined=True)
        if all(called == nouns for _, called in objects):
            rule(rf"as (?:a |the )?(?:new )?(?:{nouns})(?:e?s)?")

    # The names in it. A folder or board that only says where the item goes is not the item.
    # Neither is a color, a trigger or anything else about it, once we know which input holds its name.
    placed: set[int] = set()
    for label in {label for item in plan for label in item.get("labels") or []} | {*old, *new} - {""}:
        spelled = r"[\"'“‘]?" + r"[\W_]+".join(map(re.escape, label.split())) + r"(?!\w)[\"'”’]?"
        named: set[int] = set()
        places: dict[str, set[int]] = {}
        for n, item in enumerate(plan):
            labels = item.get("labels") or {}
            if label in (old[n], new[n]):
                named.add(n)
            for key in (labels.get(label, []) if isinstance(labels, dict) else [""] if label in labels else []):
                if objects[n][0] and key != objects[n][0] and key in dict(_OBJECTS):
                    places.setdefault(_object(str(item.get("tool") or ""), key)[1], set()).add(n)
                    placed.add(n)
                elif not (old[n] or new[n]):
                    named.add(n)
        lead = r"(?P<lead>(?:(?:just|only|to|as|for|from|called|named|the|(?P<both>both)) )*)"
        for nouns in ("", *kinds) if named else ():
            wording = lead + spelled + (rf" (?P<noun>(?:{nouns})(?:e?s)?)" if nouns else "") + r"(?: only)?"
            asked(wording, named, label)
            rule(wording, False, named, label=label)
        for nouns, those in places.items():
            rule(rf"(?:just |only )?(?:to|in|into|inside|under|for|from|on) (?:the )?{spelled}(?: (?:{nouns}))?", False, (), those)

    def called(noun: str) -> set[int]:  # "The preset" can be a SiftMap one or a Records one, so every item it could mean.
        return {n for n, (_, words) in enumerate(objects) if words and re.fullmatch(rf"(?:{words})(?:e?s)?", noun)}

    # The longest wording wins, so "save this change" never stops at "save this".
    compiled = [(re.compile(rf"(?:{wording})(?!\w)"), *rest) for wording, *rest in rules]
    if "`" in own:  # "Save the `Alpha` tag" is theirs. A yes that's all in backticks is an example.
        outside = plain(quotes.unmarked(own)) + " "
        agrees = (m for wording, says, *_ in compiled if says and (m := wording.search(outside)))
        if not re.search(rf"(?<!\w){verb}", outside) and all(outside[:m.start()][-1:].isalnum() for m in agrees):
            return None
    gap = batch._GAP.match(text)
    at, agreed = gap.end(), False
    parts: list[_Described] = []
    where: list[set[int]] = []  # places said before anything they could belong to
    claims: list[tuple[int, bool]] = []  # how many they said they're approving in all, and whether it was about names
    joined_on = in_place = False  # an "and" since the last description; a place was the last thing said
    ask = ""  # the change their last verb asked for, which covers everything after it until the next one
    asks: list[str] = []  # the changes they asked for of everything: "create both"
    seen = False  # something has been said that a "to Hot Leads" could belong to
    said_codes: set[str] = set()
    every = them = False  # "all of it", "both"; "them"
    while at < len(text):
        listed = joined_on or any(c in gap.group() for c in ",;")
        found = []
        for wording, says, names, inside, joined, label in compiled:
            m = wording.match(text, at)
            if not m or m.end() == at or joined and not (parts and (listed or m.groupdict()["also"])):
                continue
            noun = m.groupdict().get("noun")
            pool = called(noun) if noun else None
            if noun and m.groupdict().get("made"):  # "The new tag" is one being made, not one being renamed.
                pool &= created
                if not pool:
                    continue
            means = (frozenset(names if pool is None else names & pool) if names else None,
                     frozenset(pool) if pool is not None and not names else None, frozenset(inside))
            if not names or means[0]:  # "The Bravo tag" is nothing when Bravo is a list.
                found.append((m.end(), says, m, pool, means, label))
        if not found:
            return None
        at, says, m, pool, (names, _, inside), label = max(found, key=lambda f: f[:2])
        if len(plan) > 1 and len({f[4] for f in found if f[:2] == (at, says)}) > 1:
            return None  # The same words name two different things.
        said = m.groupdict()
        tied = [f[2].groupdict() for f in found if f[:2] == (at, says)]
        every = every or any(t.get("every") for t in tied)
        them = them or any(t.get("them") for t in tied)
        said_codes.update(t["code"] for t in tied if t.get("code"))
        lead = set((said.get("lead") or "").split())
        everything = says and pool is None and not names
        word = _ASKED.match(m.group()) if says else None
        change = said.get("state") or (_ASKS[word["verb"]] if word and not (everything and word["verb"] == "make") else "")
        if everything and change == "on" and all(i.get("tool") == "sequences" for i in plan) and created == set(range(len(plan))):
            says, change = False, ""  # A new one is saved off. Turning it on has its own preview and its own yes.
        elif change and everything:
            asks.append(change)
        asked_before = ask
        if change or says and not everything:
            ask = change
        agreed = agreed or says
        count = said.get("both") or said.get("count") or said.get("some")
        count = None if count is None else _COUNTS[count] if count in _COUNTS else int(count)
        if count == 0:
            return None  # They said none.
        one = pool is not None and any(re.fullmatch(words, said["noun"]) for _, words in objects if words)
        last = parts[-1] if parts else None
        if said.get("also") or m.group() in ("and", "then"):
            joined_on = True
        if count is not None and (pool is None or names or one and said.get("both")):
            claims.append((count, bool(names)))  # "Both the folder and the tag" counts everything they name.
            count = None
        if names:
            names = {n for n in names if not ask or ask in does[n]}
            bare = last is not None and last.leads and not last.names and not joined_on
            again = bool(last and last.names and not joined_on and not says)
            # "Create the tag Charlie and rename Alpha": the second verb starts over, so Alpha needn't be a tag.
            fresh = bool(says and last and last.leads and last.names and (not last.many or ask != asked_before))
            if again and lead & {"to", "as", "called", "named"}:  # "Rename New to Fresh" is one column, that way round.
                names = {n for n in names if (old[n], new[n]) == (last.label, label)}
            elif again and "from" in lead:
                names = {n for n in names if (old[n], new[n]) == (label, last.label)}
            elif "as" in lead or "to" in lead and (seen or says):
                names = {n for n in names if new[n] == label}
            elif "from" in lead or ask == "rename":  # "Rename Hot Leads" isn't a yes to renaming something to it.
                names = {n for n in names if old[n] == label}
            elif ask and ask != "create":
                names = {n for n in names if old[n] in ("", label)}
            if not names:
                return None
            if again and lead & {"to", "as", "for", "from", "called", "named"}:
                last.names[-1] &= names
            elif fresh:
                parts.append(_Described(pool, [names], count=1 if one else None, many=pool is not None and not one))
            elif pool is None and last and (bare or last.names and not last.closed and (last.leads or last.kind is None)):
                last.names.append(names if last.kind is None else names & last.kind)
            elif pool is None and last and last.leads and last.names:  # "the tags Alpha in Marketing and Bravo in Archive"
                parts.append(_Described(last.kind, [names & (last.kind or set())], leads=True, many=last.many))
            elif pool is not None and last and last.leads and names <= (last.kind or set()) and (bare or last.names and last.many and not last.closed):
                last.names.append(names)
            elif pool is not None and last and last.kind is None and not last.closed and not says and not lead:
                last.names = [*(name & pool for name in last.names), names]  # "the Alpha and Bravo tags"
                last.kind = pool
            else:
                parts.append(_Described(pool, [names], count=1 if one else None, many=pool is not None and not one))
            parts[-1].label = label
        elif pool is not None:
            fits = {n for n in pool if not ask or ask in does[n]}
            if fits != pool and len(fits) == 1 and not one and count is None:
                return None  # "Create the tags" when only one of them is being created.
            pool = fits
            after = bool(last and last.names and last.kind is None and not joined_on)
            parts.append(_Described(pool, count=1 if one and count is None else count, leads=True, many=not one, after=after))
        elif inside:
            spots = last.places if last else where
            if in_place and joined_on:
                spots[-1] = spots[-1] | inside
            else:
                spots.append(set(inside))
            if last:
                last.closed = bool(last.names)
        seen = seen or says and re.match(rf"(?:i |let's )?(?:{_SAVE}|turn|switch)\b", m.group()) is not None or bool(word or parts)
        if names or pool is not None or inside:
            joined_on = False
            in_place = bool(inside)
        gap = batch._GAP.match(text, at)
        at = gap.end()
    if not agreed:
        return None

    def total(those: set[int]) -> float:
        return sum(sizes[n] for n in those)

    # A code belongs to one change. Said on its own, it approves that change and nothing else.
    codes_of = [str(item.get("confirm_code") or "").strip().casefold() for item in plan]
    coded = {n for n, code in enumerate(codes_of) if code in said_codes and codes_of.count(code) == 1}
    twice = [those for code in sorted(said_codes) if len(those := {n for n, c in enumerate(codes_of) if c == code}) > 1]
    shared: list[set[int]] = []
    plural: list[set[int]] = []
    if parts:
        for part in parts:
            part.places = where + part.places
        described = _described_items(parts, total, placed)
        if described is None:
            return None
        chosen, shared, plural = described
    elif said_codes and not (claims or every or them):
        if twice:
            return _Unclear(twice)
        chosen = coded.intersection(*where)
    elif about is None or choosing and not ((claims or every) and about == set(range(len(plan)))):
        return _Unasked()
    else:
        chosen = about.intersection(*where)
    if not chosen or any(change not in does[n] for change in asks for n in chosen):
        return None
    if shared:
        counted = bool(claims) and all(count == total(chosen) for count, _ in claims)
        unclear = []
        for those in shared:
            # "Save Bravo" when one becomes Bravo and another stops being Bravo. No number clears that up.
            swapped = len({old[n] for n in those}) > 1 and len({new[n] for n in those}) > 1
            if those & coded:
                chosen -= those - coded
            elif swapped or not counted and those not in plural:
                unclear.append(those)
        if unclear:
            return _Unclear(unclear)
    by_name = set().union(*(part.items() for part in parts if part.names))
    if any(count != total(chosen) and not (named_too and count == total(by_name)) for count, named_too in claims):
        return None  # "Both" with three waiting. We can't tell which two, so nothing is saved.
    if coded - chosen:
        return None  # They named one change and gave the code for another.
    return chosen


# ── the question we post, always built from the exact changes it covers ─────────

def _names(item: dict) -> tuple[str, str]:
    """The name it has now and the one it's getting, the way the operator wrote them."""
    spelled = item.get("spelled") or {}
    old, new = (spelled.get(name, name) for name in (str(item.get("old") or ""), str(item.get("new") or "")))
    return old, new


def _nouns(item: dict) -> list[str]:
    tool = str(item.get("tool") or "")
    word = _object(tool, str(item.get("action") or ""))[0]
    noun = _SPOKEN.get((tool, word), word.replace("-", " ")) or "change"
    return [noun, "property tag"] if word == "tag" else [noun]


def _place(item: dict) -> str:
    labels = item.get("labels")
    own = _object(str(item.get("tool") or ""), str(item.get("action") or ""))[0]
    for name, keys in labels.items() if isinstance(labels, dict) else ():
        for key in keys:
            if key != own and key in dict(_OBJECTS):
                return f" {'on' if key == 'board' else 'in'} the {(item.get('spelled') or {}).get(name, name)} {key}"
    return ""


def _verb(item: dict) -> str:
    does = set(item.get("does") or ())
    if "rename" in does and item.get("new"):
        return "rename"
    verb = next((v for v in ("create", "delete", "on", "off", "update", *sorted(does)) if v in does), "")
    return f"turn {verb}" if verb in ("on", "off") else verb


def _action(item: dict, noun: str) -> str:
    (old, new), verb = _names(item), _verb(item)
    if verb == "rename":
        return f"rename the {noun} {old} to {new}"
    return f"{verb} the {old or new} {noun}" if verb else ""


def _full_reply(words: str, those: set[int], plan: list[dict], asked: set[int] | None = None, *, choosing: bool = False) -> str:
    """The whole message that approves these and nothing else, or "" when this wording doesn't."""
    codes = [code for n in sorted(those) if (code := str(plan[n].get("confirm_code") or "").strip())]
    for said in dict.fromkeys((words, words.removeprefix("save "))):  # "Save the New column" could be the new one or the one called New.
        text = f"Yes, {said}{f', code {" ".join(codes)}' if codes else ''}." if said else f"Yes, code {' '.join(codes)}."
        if _whole_yes(text, plan, asked, choosing=choosing) == those:
            return text
    return ""


def _which_one(unclear: _Unclear, plan: list[dict]) -> tuple[str, bool]:
    """The question to ask, with replies they can send, each a full yes that picks exactly what it says. False when
    no reply can tell them apart, so the words are for the agent and not a question to post."""
    asks: dict[str, bool] = {}
    options = set().union(*unclear.choices)
    for those in unclear.choices:
        ways = [  # The shortest wording that tells them all apart: what it is, where it goes, then what happens to it.
            ("Do you mean", "save ", lambda n, noun: f"the {_names(plan[n])[0] or _names(plan[n])[1]} {noun}"),
            ("Do you mean", "save ", lambda n, noun: f"the {_names(plan[n])[0] or _names(plan[n])[1]} {noun}{_place(plan[n])}"),
            ("Do you want to", "", lambda n, noun: _action(plan[n], noun)),
        ]
        if any(plan[n].get("confirm_code") for n in those):
            ways = ways[2:]  # "Yes, save the Alpha tag" would hide that it's a delete.
        for start, verb, way in ways:
            said = [next(((words, full) for noun in _nouns(plan[n]) if (words := way(n, noun)) and (full := _full_reply(verb + words, {n}, plan))), None)
                    for n in sorted(those)]
            if not all(said):
                continue
            choices, replies = [words for words, _ in said], [f'"{full}"' for _, full in said]
            every = "both" if len(said) == 2 else f"all {len(said)}"
            whole = _full_reply(f"save {every}", those, plan, options, choosing=True)  # Not when other changes are waiting. "Both" could be any two of them.
            if whole:
                choices.append(every)
            comma = "," if len(choices) > 2 else ""
            ask = f"{start} {', '.join(choices[:-1])}{comma} or {choices[-1]}? Reply {' or '.join(replies)}"
            if full := whole or _full_reply(verb + " and ".join(choices), those, plan):
                ask += f' For {every}, reply "{full}"'
            asks.setdefault(ask, True)
            break
        else:
            name = next(filter(None, _names(plan[min(those)])), "that name")
            asks.setdefault(f"{len(those)} of these changes are for {name}. Which one do you want? (No short reply can tell these apart. "
                            "Describe each one, then preview the one they pick on its own.)", False)
    return " ".join(asks), all(asks.values())


def _listed(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def _yes_or_no(those: set[int], plan: list[dict], others: bool) -> str:
    """One question a plain yes can answer: every change it covers, by what happens to it, and nothing else."""
    if len(those) == 1 and plan[min(those)].get("tool") == LESSON_TOOL:
        shown = plan[min(those)]["lesson"]
        return (f"Lesson for {shown['audience_label']}: {shown['lesson']}\n"
                f"Why it matters: {shown['why']}\n"
                f"Evidence: {shown['evidence']}\n"
                "Save this lesson? Reply yes to save it or no to decline it.")
    if those and all(plan[n].get("tool") == "rehab_price_book" for n in those):
        count = sum(int(plan[n].get("size") or 1) for n in those)
        lines = [str(plan[n].get("price_ask") or "the price change shown above") for n in sorted(those)]
        noun = "price change" if count == 1 else "price changes"
        return f"Save {count} {noun}: {_listed(lines)}?"
    said: list[tuple[str, str]] = []
    for n in sorted(those):
        item, noun = plan[n], _nouns(plan[n])[0]
        (old, new), verb, titles = _names(item), _verb(item), item.get("titles") or []
        if verb == "rename":
            said.append((verb, f"the {noun} {old} to {new}{_place(item)}"))
        elif verb and len(titles) > 1:
            said.append((verb, f"the {len(titles)} {noun}{'es' if noun.endswith('s') else 's'} {_listed(titles)}{_place(item)}"))
        elif verb and (old or new or titles):
            said.append((verb, f"the {old or new or titles[0]} {noun}{_place(item)}"))
        else:
            said.append(("save", f"the {noun if noun != 'change' else ''} change shown above".replace("  ", " ")))
    verbs = {verb for verb, _ in said}
    if len(verbs) == 1:
        just = "just " if others else "both " if len(said) == 2 else ""
        ask = f"{verbs.pop()} {just}{_listed([what for _, what in said])}"
    else:
        ask = ("just " if others else "") + _listed([f"{verb} {what}" for verb, what in said])
    ask = f"{ask[0].upper()}{ask[1:]} in DataSift?"
    if any(plan[n].get("confirm_code") for n in those):
        ways = ("",) if len(those) == 1 else ("save both" if len(those) == 2 else f"save all {len(those)}", "save them")
        reply = next(filter(None, (_full_reply(words, those, plan, those) for words in ways)), "")
        ask += f' Reply "{reply}"' if reply else ""
    return ask


def _shown_plan(items: list, op_id: str, turn: str = "") -> list[dict]:
    """Every change they were shown along with what's still waiting, so "both" and "all three" keep counting the same
    things after one is saved or moves. A preview that replaced a stale one stands in for it."""
    mine = [i for i in items if isinstance(i, dict) and i.get("operator_id") == op_id]
    turns = {i.get("turn_id") for i in mine if _status(i) == "previewed"} - {turn or None}
    newest = {(i.get("tool"), i.get("fp")): i for i in mine if i.get("turn_id") in turns and _status(i) in (*_LIVE, "stale", "revoked")}
    return list(newest.values())


def _is_waiting(item: dict) -> bool:
    return _status(item) == "previewed" and float(item.get("expires_at") or 0) > time.time()


def _positions(question: dict | None, plan: list[dict]) -> set[int] | None:
    """Where a question's changes are in the plan, or None once any of them was replaced, canceled or moved."""
    where = {item.get("op"): n for n, item in enumerate(plan) if _status(item) in _LIVE}
    ops = (question or {}).get("ops") or []
    return {where[op] for op in ops} if ops and all(op in where for op in ops) else None


def _question(those: set[int], plan: list[dict], *, choose: bool = False) -> dict | None:
    """The exact changes and the words we post for them. None when there's nothing to ask."""
    if not choose:
        those = {n for n in those if _is_waiting(plan[n])}
    if not those or not any(_is_waiting(plan[n]) for n in those):
        return None
    if (choose or len(those) > 1) and any(plan[n].get("tool") == LESSON_TOOL for n in those):
        return None  # A lesson is asked about on its own.
    if choose:
        text, postable = _which_one(_Unclear([those]), plan)
        if not postable:
            return None
    else:
        text = _yes_or_no(those, plan, any(_is_waiting(i) for n, i in enumerate(plan) if n not in those))
    return {"kind": "choose" if choose else "confirm", "ops": [plan[n]["op"] for n in sorted(those)], "text": text}


def ask_approval(payload: dict, changes: list | None = None, choose: bool = False, *, lesson: bool = False) -> dict:
    """The agent picks what to ask about. We write the question. It means nothing until it's posted and answered.
    Only the runtime asks about a lesson."""
    op_id, turn = str(payload.get("operator_id") or ""), _turn_id(payload)
    items = state.get(_preview_scope(payload))
    plan = _shown_plan(items if isinstance(items, list) else [], op_id)
    waiting = {i["op"]: n for n, i in enumerate(plan) if _is_waiting(i) and i.get("agent", "") in ("", str(payload.get("owner") or ""))
               and (i.get("shown") or i.get("turn_id") == turn) and (i.get("tool") == LESSON_TOOL) == lesson}
    if not waiting:
        return {"ok": False, "error": "No previewed change of yours is waiting. Preview it first, then ask."}
    if isinstance(changes, str):
        changes = [changes]
    wanted = [str(c).strip() for c in changes or waiting]
    if any(c not in waiting for c in wanted):
        return {"ok": False, "error": "Use the approval_id of a waiting preview.",
                "waiting": {op: _action(plan[n], _nouns(plan[n])[0]) or plan[n].get("action") for op, n in waiting.items()}}
    those = {waiting[c] for c in wanted}
    question = _question(those, plan, choose=choose and len(those) > 1)
    if question is None:
        return {"ok": False, "error": "No short reply can tell these apart. Describe each one, then preview the one they pick on its own."}

    def _keep(old):
        saved = dict(old) if isinstance(old, dict) else {}
        saved["drafts"] = {**dict(list((saved.get("drafts") or {}).items())[-_KEPT:]), turn: question}
        return saved, None

    state.update(_question_scope(payload), _keep)
    return {"ok": True, "question": question["text"],
            "note": "This is added to the end of your reply. Don't write it yourself or ask anything else. Nothing saves until they answer it."}


def question_for(payload: dict) -> dict | None:
    """What this turn's reply has to ask: what the agent picked, else what their unclear reply left open."""
    saved = state.get(_question_scope(payload))
    if not payload.get("operator_id") or not isinstance(saved, dict):
        return None
    turn = _turn_id(payload)
    items = state.get(_preview_scope(payload))
    question = (saved.get("drafts") or {}).get(turn)
    if not question:
        answer, heard = (saved.get("answers") or {}).get(turn), str(payload.get("text") or "")
        if not answer and payload.get("answering") and quotes.cited(heard) and isinstance(items, list):
            answer = _answer(payload, heard, items)  # The agent tried nothing, and their yes still needs the right question.
            answer = answer if answer.get("quoted") else None
        question = (answer or {}).get("ask")
    plan = _shown_plan(items if isinstance(items, list) else [], str(payload.get("operator_id")))
    those = _positions(question, plan)
    if those is None or not any(_is_waiting(plan[n]) for n in those):
        return None  # Saved or replaced since. There's nothing left to ask.
    if question["kind"] == "confirm" and not all(_is_waiting(plan[n]) for n in those):
        return _question(those, plan)
    return question


def _row_scope(row: dict) -> dict:
    data = row["payload"]
    return {"conversation_id": row.get("conversation_id"), "channel_id": data.get("channel_id"), "operator_id": data.get("operator_id")}


def previewed(tx, row: dict) -> bool:
    """This answer shows a change they could approve, so it has to be in writing."""
    items = tx.get(_preview_scope(_row_scope(row))) if row.get("conversation_id") else None
    turns = _family(tx, row["id"]) if items else set()
    return any(isinstance(i, dict) and i.get("turn_id") in turns and _status(i) == "previewed" for i in items or [])


def _family(tx, task_id) -> set[str]:
    found = {str(task_id)}
    for child in tx.children(task_id):
        found |= _family(tx, child["id"])
    return found


def close_question(tx, row: dict) -> None:
    """Something else is being posted to them, so the last question isn't the last thing they read."""
    scope = _row_scope(row)
    if scope["operator_id"] and row.get("conversation_id"):
        key = _question_scope(scope)
        saved = tx.get(key, lock=True)
        if isinstance(saved, dict) and saved.get("open"):
            tx.put(key, {**saved, "open": None})


def _room_posts(channel: Any, thread: Any) -> str:
    return f"approval_room:{channel}:{thread or ''}"


def posted(tx, row: dict, message: Any) -> None:
    """Part of a message went up. One nobody asked for, like a scheduled report, belongs to no conversation, so it can't
    close a question itself. Everyone in that room or thread reads it, so keep its place there."""
    if row["payload"].get("operator_id") or row.get("conversation_id") or not row.get("slack_channel"):
        return
    # On Discord a thread is its own channel, and this column is only the message being replied to.
    key = _room_posts(row["slack_channel"], row.get("slack_thread") if config.CHAT_PLATFORM == "slack" else "")
    tx.put(key, [*(tx.get(key, lock=True) or [])[-_KEPT:], str(message)])


def _moved_on(question: dict, messages: list[dict], room: Any) -> bool:
    """Something else was posted to the room between the question and their answer, so a plain yes isn't about the question.
    Replying to it still is, and so is what they add after that reply."""
    last = (question.get("posts") or [""])[-1]
    for message in messages:
        sent = message.get("first_message_id")
        if not message.get("reply_ref") and any(sent_before(last, post) and not sent_before(sent, post) for post in room or ()):
            return True
        last = sent or last
    return False


def delivered(tx, row: dict) -> None:
    """The whole message is posted. Only now were its previews shown, and only now can its question be answered.
    A pending, partial, failed or unconfirmed post never gets here."""
    scope, result = _row_scope(row), row.get("result") or {}
    if not scope["operator_id"] or not row.get("conversation_id"):
        return
    close_question(tx, row)
    if result.get("failed") or result.get("text_only"):
        return
    key = _preview_scope(scope)
    items = tx.get(key, lock=True)
    if not isinstance(items, list):
        return
    posts = result.get("post_ids") or [str(result["last_post"])] if result.get("last_post") else []
    turns, changed = _family(tx, row["id"]), False
    for item in items:
        if isinstance(item, dict) and item.get("turn_id") in turns and not item.get("shown"):
            item["shown"] = changed = time.time()
            item["posts"] = posts
    if changed:
        tx.put(key, items)
    question = result.get("question")
    plan = _shown_plan(items, str(scope["operator_id"]))
    if not question or not result.get("last_post") or _positions(question, plan) is None:
        return  # A newer preview replaced it while it was waiting to post.
    question = {**question, "agent": row["target_agent"], "operator_id": str(scope["operator_id"]),
                "said": str(result.get("text") or question["text"]), "turn": str(row["id"]), "posts": posts, "shown": time.time()}
    key = _question_scope(scope)
    saved = tx.get(key, lock=True)
    saved = dict(saved) if isinstance(saved, dict) else {}
    saved.update(open=question, posted=[*(saved.get("posted") or [])[-_KEPT:], question])
    tx.put(key, saved)


def _order(message: Any) -> tuple[int, ...]:
    """Where a message comes in its channel: a Discord ID or a Slack timestamp. Empty when it isn't either."""
    parts = str(message or "").split(".")
    return tuple(int(part) for part in parts) if len(parts) < 3 and all(part.isdecimal() for part in parts) else ()


def sent_before(message: Any, other: Any) -> bool:
    """The platform's own order. A reconnect can hand us an old message late, so our clock can't say."""
    first, second = _order(message), _order(other)
    return bool(first) and len(first) == len(second) and first < second


def _posted_texts(saved: Any) -> list[str]:
    return [_said(q) for q in saved.get("posted") or []] if isinstance(saved, dict) else []


def _said(question: dict) -> str:
    """The whole message a question was in. One saved before we kept that has only the question."""
    return f"{question.get('said') or ''}\n{question['text']}"


def about_waiting(tx, payload: dict, text: str, question: dict | None) -> bool:
    """A message with a quote in it is about a change that's waiting: they quoted a question we asked, or their own words
    are a yes the way the write will read it. This only picks who answers. The write checks everything again."""
    saved = tx.get(_question_scope(payload))
    asked = saved.get("posted") or [] if isinstance(saved, dict) else []
    if question and any(quotes.repeats(text, q["text"]) for q in (question, *asked)):
        return True
    items = tx.get(_preview_scope(payload))
    plan = _shown_plan(items if isinstance(items, list) else [], str(payload.get("operator_id") or ""))
    return bool(plan) and _whole_yes(text, plan, _positions(question, plan), posted=_posted_texts(saved)) is not None


def _had_seen(message: dict, posted: dict) -> bool:
    """Whether they wrote this after that preview or question was fully posted."""
    shown, posts = posted.get("shown"), posted.get("posts") or [""]
    return bool(shown) and shown <= message.get("arrived", shown) and not sent_before(message.get("first_message_id"), posts[-1])


def _messages(payload: dict) -> list[dict]:
    """The messages this turn is made of. Two sent close together become one turn, and every one of them has to qualify."""
    return [payload, *(payload.get("joined") or [])]


def _question_in(saved: dict, message: str) -> dict | None:
    return next((q for q in reversed(saved.get("posted") or []) if message in q["posts"]), None)


def take_question(tx, payload: dict, message: dict) -> dict | None:
    """The question this message answers, fixed when it arrives. A question gets one answer: whatever they say next
    closes it. Replying to a certain message picks the question in that message, or none. A message that was sent before
    the whole question was posted, or is a reply to something else, leaves it open. So does one that comes after a report
    to the room: it doesn't answer the question, which can only be asked again."""
    key = _question_scope(payload)
    saved = tx.get(key, lock=True)
    if not isinstance(saved, dict):
        return None
    waiting, ref = saved.get("open"), str(message.get("reply_ref") or "")
    question = _question_in(saved, ref) if ref else waiting
    if question and not _had_seen(message, question):
        return None  # They can reply to the first part of a long message before the part with the question is up.
    if question and _moved_on(question, [message], tx.get(_room_posts(message.get("channel_id"), message.get("thread")))):
        return None
    if question and question == waiting:
        tx.put(key, {**saved, "open": None})
    return question if question and question["operator_id"] == str(payload.get("operator_id") or "") else None


def _replied_to(payload: dict, items: list, plan: list[dict], saved: dict) -> set[int] | None:
    """The changes in the message they replied to, by their exact IDs. None when they didn't reply to one. Empty when it
    showed no change, or any change it asked about was replaced, canceled or moved since."""
    op_id = str(payload.get("operator_id") or "")
    where = {item.get("op"): n for n, item in enumerate(plan) if _status(item) in _LIVE}
    found = None
    for ref in filter(None, (str(m.get("reply_ref") or "") for m in _messages(payload))):
        question = _question_in(saved, ref)
        shown = [i["op"] for i in items if isinstance(i, dict) and i.get("operator_id") == op_id and ref in (i.get("posts") or ())]
        about = question["ops"] if question and question["operator_id"] == op_id else shown
        if not about or any(op not in where for op in about):
            return set()
        these = {where[op] for op in (*about, *shown) if op in where}
        found = these if found is None else found & these
    return found


def _replied_early(payload: dict, saved: dict) -> bool:
    """They replied to part of a message before the rest of it, with the question, was posted."""
    asked = ((m, _question_in(saved, str(m["reply_ref"]))) for m in _messages(payload) if m.get("reply_ref"))
    return any(question and not _had_seen(message, question) for message, question in asked)


def _looks_back(payload: dict, items: list) -> bool:
    """This turn could be about something older than what's waiting now."""
    plan = _shown_plan(items, str(payload.get("operator_id") or ""), _turn_id(payload))
    return any(m.get("reply_ref") or any(_is_waiting(i) and not _had_seen(m, i) for i in plan) for m in _messages(payload))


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
        if _looks_back(payload, items) and (why := _answer(payload, heard, items).get("why")):
            return why  # They answered an old message, and the agent tried what that one said.
        return "No matching preview from an earlier turn. Preview first, then commit after the operator approves."
    if match.get("expires_at") is not None and float(match["expires_at"]) < time.time():
        return "That preview expired. Preview it again and ask the operator to approve the new one."
    answer = _answer(payload, heard, items)
    if match.get("op") not in answer.get("ops", ()):
        return answer.get("why") or "The operator approved only part of that plan, and not this item. Nothing was written."
    code = str(match.get("confirm_code") or "").strip()
    if code and str(args.get("confirm") or "").strip() != code:
        return f"They gave the code for this change. Send it again with confirm set to {code}."
    return ""


def _answer(payload: dict, heard: str, items: list) -> dict:
    """What this one message approves, worked out once before the first write. Every tool on the turn gets the same
    answer, so a write can't change what the rest of the message meant."""
    turn = _turn_id(payload)
    said = hashlib.sha1(str(heard or "").encode()).hexdigest()[:20]
    room = state.get(_room_posts(payload.get("channel_id"), payload.get("thread")))

    def _once(old):
        saved = dict(old) if isinstance(old, dict) else {}
        answers = dict(saved.get("answers") or {})
        if turn and (answers.get(turn) or {}).get("said") == said:
            return saved, answers[turn]
        answer = {"said": said, **_read_answer(payload, heard, items, saved, room)}
        if turn:
            answers.pop(turn, None)
            saved["answers"] = {**dict(list(answers.items())[-_KEPT:]), turn: answer}
        return saved, answer

    return state.update(_question_scope(payload), _once)


def _change_key(item: dict | None, op: Any) -> tuple:
    """The change itself, so previewing the same one again doesn't make it a different question."""
    return (item["tool"], item.get("fp"), item.get("digest")) if item else ("", op, "")


def _quoted_another(payload: dict, heard: str, question: dict | None, items: list, plan: list[dict], picked: set[int],
                    saved: dict, *, replied: bool) -> bool:
    """They quoted something that isn't the question this would answer, or is as much an earlier question. The whole
    message it was in counts as the question. Replying to that message settles which of two the same words fit."""
    if not quotes.cited(heard):
        return False
    by_op = {i.get("op"): i for i in items if isinstance(i, dict)}

    def covers(asked: dict | None) -> set[tuple]:
        return {_change_key(by_op.get(op), op) for op in (asked or {}).get("ops") or ()}

    op_id = str(payload.get("operator_id") or "")
    others = [] if replied else [_said(q) for q in saved.get("posted") or [] if q.get("operator_id") == op_id and covers(q) != covers(question)]

    def generic(line: str) -> bool:  # "Create it?" names nothing and fits this, so it can't move a yes to something else.
        line = line.rstrip("?!. ")
        return isinstance(_whole_yes(line, plan), _Unasked) and _whole_yes(line, plan, picked) == picked

    return quotes.mismatch(heard, _said(question) if question else "", others, generic)


def _says_name(item: dict, text: str) -> bool:
    def words(said: str) -> str:
        return " ".join(re.findall(r"[^\W_]+", said.casefold()))

    return any(f" {words(name)} " in f" {words(text)} " for name in (*_names(item), *(item.get("titles") or [])) if words(name))


def _picked_themselves(heard: str, picked: set[int], plan: list[dict], items: list, op_id: str) -> bool:
    """Their own words name these exact changes with no question to lean on, and wouldn't fit an older one they quoted."""
    own, cited = quotes.own_words(heard), "\n".join(quotes.cited(heard))
    if _whole_yes(own, plan) != picked:
        return False
    for n in picked:
        code = str(plan[n].get("confirm_code") or "").strip().casefold()
        if not _says_name(plan[n], own) and not (code and re.search(rf"(?<!\w){re.escape(code)}(?!\w)", own.casefold())):
            return False
    same = {_change_key(plan[n], plan[n]["op"]) for n in picked}
    older = [i for i in items if isinstance(i, dict) and i.get("operator_id") == op_id and i.get("op") not in {plan[n]["op"] for n in picked}
             and _change_key(i, i.get("op")) not in same and _says_name(i, cited)]
    return not any(isinstance(_whole_yes(own, [i]), (set, _Unclear)) for i in older)


def _quoted_part(heard: str, picked: set[int], plan: list[dict]) -> bool:
    """The question covers several changes and they quoted only some of them, so a plain yes may not mean the rest."""
    cited = "\n".join(quotes.cited(heard))
    named = {n for n in picked if _says_name(plan[n], cited)}
    kinds = {n for n in named if any(re.search(rf"\b{re.escape(noun)}", cited.casefold()) for noun in _nouns(plan[n]))}
    return bool(named) and (kinds or named) != picked


def _read_answer(payload: dict, heard: str, items: list, saved: dict, room: Any = None) -> dict:
    """{"ops": the exact changes approved}, or {"why": what to tell the agent, "ask": the question to post}."""
    plan = _shown_plan(items, str(payload.get("operator_id") or ""), _turn_id(payload))
    question = payload.get("answering")
    if question and payload.get("owner") and question.get("agent") != payload["owner"]:
        question = None  # A teammate asked it.
    passed = question if question and _moved_on(question, _messages(payload), room) else None
    if passed:
        question = None  # A report went up in between, and we only heard about it after their message.
    asked = _positions(question, plan)
    question = question if asked is not None else None
    choosing = bool(question) and question.get("kind") == "choose"

    def hold(why: str, ask: dict | None) -> dict:
        if ask and any(not i.get("shown") for i in plan if i["op"] in ask["ops"]):
            return {"why": why + " That preview never reached them. Preview it again, then call ask_approval.", "ask": None}
        added = (" That question is added to the end of your reply for you, so don't repeat it or ask another."
                 if ask else " To ask for a yes, call ask_approval.")
        return {"why": why + added, "ask": ask}

    # What's still open: the choice or the changes we last asked about, else everything that's waiting.
    waiting = saved.get("open") or passed
    if waiting and (waiting["agent"] != payload.get("owner", waiting["agent"]) or _positions(waiting, plan) is None):
        waiting = None
    reask = question if choosing else waiting if asked is None else None
    again = {k: reask[k] for k in ("kind", "ops", "text")} if reask else _question(asked or set(range(len(plan))), plan)
    posted_texts = _posted_texts(saved)
    refused = _NOT_YES.search(batch._HARMLESS.sub(" ", " ".join(quotes.doubts(heard, posted_texts).replace("’", "'").casefold().split())))
    picked = _whole_yes(heard, plan, asked, choosing=choosing, posted=posted_texts) if plan else None
    if _replied_early(payload, saved):  # The changes can be older than the question, so their own dates can't tell.
        return hold("Nothing was written. They replied to that message before all of it was posted, so they hadn't read the question.",
                    None if refused else again)
    about = _replied_to(payload, items, plan, saved)
    if about is not None and not about:
        return hold("Nothing was written. They replied to an older message, and what it asked about was replaced, canceled or isn't a "
                    "change that's waiting. Tell them that in a few words. Don't apply their reply to anything newer.", None if refused else again)
    if about is not None and isinstance(picked, set) and not picked <= about:
        return hold("Nothing was written. They named a change that isn't in the message they replied to.", _question(picked, plan))
    if isinstance(picked, _Unclear):
        text, postable = _which_one(picked, plan)
        ops = [plan[n]["op"] for n in sorted(set().union(*picked.choices))]
        return hold("Nothing was written, and the preview is still waiting. A name in the operator's reply fits more than one change. "
                    f"Ask them: {text} Don't pick for them, and save nothing until a later "
                    "message says yes to it by name. A short answer like \"the tag\" isn't a yes. That message approves only what it "
                    "names, so if this reply also named something else, tell them to name it again.",
                    {"kind": "choose", "ops": ops, "text": text} if postable else None)
    if isinstance(picked, _Unasked):
        return hold("Nothing was written. They agreed, but didn't say which change, and "
                    + ("you had asked which one they want." if choosing else
                       "no question about saving this was the last thing they were sent. Answer whatever they did agree to."), again)
    if picked is None:
        return hold("The operator's reply is not a plain yes to this exact change. Nothing was written. If they changed "
                    "something, preview the new version. If they named a different action, a different kind of thing, a type and a "
                    "name that don't go together, a rename the other way round, a code for something else, or a different number of "
                    "things than the preview changes, ask which they want. If they only named something, like \"the tag\", call "
                    "ask_approval with just that one. Either way, wait for a later message that only says yes to it.",
                    None if refused else again)
    another = _quoted_another(payload, heard, question, items, plan, picked, saved, replied=about is not None)
    if ((another or len(picked) > 1 and _quoted_part(heard, picked, plan))
            and not _picked_themselves(heard, picked, plan, items, str(payload.get("operator_id") or ""))):
        # A quote can show which question they mean. It can't move their yes to a different one.
        return {**hold("Nothing was written. They agreed under a quote that isn't what's waiting for a yes now, or is only part of it. Tell "
                       "them that in a few words, and say what is waiting. Don't apply their yes to anything else.",
                       _question(picked, plan) if asked is None else again), "quoted": True}
    left = {n for n in picked if _status(plan[n]) == "previewed"}
    if any(not _had_seen(message, plan[n]) for message in _messages(payload) for n in left):
        return hold("Nothing was written. They hadn't been sent that preview when they wrote this.", _question(picked, plan))
    if any(not _is_waiting(plan[n]) for n in left):
        return hold("Nothing was written. Part of that preview expired. Preview it again and ask the operator to approve the new one.", None)
    text = quotes.own_words(heard).casefold()  # A code in a quote is our own message pasted back, not them confirming.
    codes = [code for n in sorted(left) if (code := str(plan[n].get("confirm_code") or "").strip())
             and not re.search(rf"(?<!\w){re.escape(code.casefold())}(?!\w)", text)]
    if codes:  # Half of what they said yes to isn't what they said yes to.
        return hold(f"This change requires the operator to reply with confirm code {' and '.join(codes)} on a later turn. Nothing in "
                    "that reply was written, including anything that needs no code.", _question(picked, plan))
    return {"ops": [plan[n]["op"] for n in sorted(picked)]}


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


# ── lessons: one proposal, one delivered question, one answer ───────────────────

LESSON_TOOL = "lesson_review"  # Never offered to a model. The runtime settles it when the answer arrives.
_THAT = r"(?: (?:it|this|that|(?:the |this |that )?(?:lesson|proposal)))?"
_DECLINE = (rf"(?:no|nope|nah|no thanks|no thank you|declined?|rejected?|denied|deny|refused?|discard|scrap|skip|"
            rf"(?:don't|dont|do not) (?:save|remember|keep|approve|add|store|learn)|forget(?: about)?){_THAT}")
_WHOLE_NO = re.compile(rf"(?:(?:please|i) )*{_DECLINE}(?: (?:please|i|{_DECLINE}))*(?: (?:please|thanks|thank you))?")


def _previews(payload: dict) -> list[dict]:
    items = state.get(_preview_scope(payload))
    return [i for i in items if isinstance(i, dict)] if isinstance(items, list) else []


def _mine_waiting(payload: dict) -> list[dict]:
    op_id = str(payload.get("operator_id") or "")
    return [i for i in _previews(payload) if i.get("operator_id") == op_id and _is_waiting(i)]


def lesson_blocked(payload: dict) -> str:
    """Why a lesson can't be asked about now. Asking would replace or mix with another change."""
    if not _turn_id(payload):
        return "A lesson needs a saved conversation turn."
    waiting = _mine_waiting(payload)
    if any(i.get("tool") != LESSON_TOOL for i in waiting):
        return "Another change is waiting for approval here. Finish or cancel it before reviewing a lesson."
    if any(i.get("turn_id") == _turn_id(payload) for i in waiting):
        return "One lesson per reply. This one is already queued for review."
    return ""


def ask_lesson(payload: dict, lesson: dict) -> dict:
    """Put one exact proposal on the delivered-question approval path."""
    if why := lesson_blocked(payload):
        return {"ok": False, "error": why}
    op = record_preview(payload, LESSON_TOOL, lesson, json.dumps({"ok": True, "commit": False, "result": lesson}))
    if not op:
        return {"ok": False, "error": "Only the operator's own conversation can review a lesson."}
    return ask_approval(payload, [op], lesson=True)


def lesson_asked(payload: dict) -> bool:
    return any(i.get("tool") == LESSON_TOOL and i.get("turn_id") == _turn_id(payload) for i in _mine_waiting(payload))


def lesson_in(payload: dict, question: dict | None) -> dict | None:
    """The lesson a question covers, or None when it covers anything else."""
    ops = (question or {}).get("ops") or []
    if not ops:
        return None
    return next((dict(i.get("lesson") or {}) for i in _previews(payload)
                 if i.get("op") in ops and i.get("tool") == LESSON_TOOL), None)


def drop_lesson(payload: dict, reason: str) -> None:
    """Take this turn's lesson question back. The proposal itself stays pending."""
    for item in _mine_waiting(payload):
        if item.get("tool") == LESSON_TOOL and item.get("turn_id") == _turn_id(payload):
            retire_write(payload, LESSON_TOOL, item["lesson"], "superseded", reason)


def _whole_no(heard: str) -> bool:
    """The entire reply declines. A quote, a question, a doubt or another request in it doesn't count."""
    text = str(heard or "").strip()
    if not text or "?" in text or quotes.cited(text) or quotes.marked(text) or quotes.own_words(text) != text:
        return False
    from . import registry

    plain = " ".join(re.sub(r"[,.!;:]+", " ", text.replace("’", "'").casefold()).split())
    plain = re.sub(rf"^@?(?:{registry.pattern()}) ", "", plain)
    return bool(_WHOLE_NO.fullmatch(plain))


def lesson_answer(payload: dict, heard: str) -> tuple[str, dict] | None:
    """("approve" | "refuse", the exact proposal shown) when this message answers a delivered lesson question."""
    question = payload.get("answering")
    if not isinstance(question, dict) or len(question.get("ops") or []) != 1 or payload.get("voice"):
        return None
    op_id = str(payload.get("operator_id") or "")
    if not op_id or question.get("operator_id") != op_id or question.get("agent") != payload.get("owner"):
        return None
    if any(payload.get(k) for k in ("internal", "delegated", "handed_off_by", "rerun", "correction",
                                    "practice_id", "read_only")):
        return None
    item = next((i for i in _previews(payload) if i.get("op") == question["ops"][0]), None)
    if not item or item.get("tool") != LESSON_TOOL or item.get("operator_id") != op_id:
        return None
    lesson = dict(item.get("lesson") or {})
    if _status(item) == "done":
        # The same turn ran again after it was settled. Report what happened; nothing else is decided.
        return (item.get("decision") or "", lesson) if item.get("task_id") == str(payload.get("task_id") or "") else None
    if not _is_waiting(item) or item.get("turn_id") == _turn_id(payload):
        return None
    if not all(_had_seen(m, item) and _had_seen(m, question) for m in _messages(payload)):
        return None
    if _moved_on(question, _messages(payload), state.get(_room_posts(payload.get("channel_id"), payload.get("thread")))):
        return None
    if batch.answered(heard, payload):
        return None
    if _whole_no(heard):
        return "refuse", lesson
    if check_write_approval(payload, heard, LESSON_TOOL, {**lesson, "commit": True}):
        return None
    return "approve", lesson


def settle_lesson(payload: dict, lesson: dict, decision: str, decide) -> dict:
    """Run the decision once for this question. `decide` is itself atomic and safe to repeat."""
    claim = reserve_write(payload, LESSON_TOOL, lesson)
    if claim["status"] == "done":
        return json.loads(claim["out"])
    if claim["status"] != "reserved":
        return {"ok": False, "error": "That lesson question is no longer open."}
    try:
        out = decide()
    except Exception:
        finish_write(payload, LESSON_TOOL, lesson, "", True, status="previewed")
        raise

    def _mark(old):
        items = list(old) if isinstance(old, list) else []
        for item in items:
            if isinstance(item, dict) and item.get("op") == claim["op"]:
                item["decision"] = decision
        return items, None

    state.update(_preview_scope(payload), _mark)
    finish_write(payload, LESSON_TOOL, lesson, json.dumps(out), not out.get("ok"))
    return out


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


from . import delegable as delegable_reads, lookups  # noqa: E402

_REVIEWED = {
    "doors_to_deal", "lead_management_kpi_qa", "lm_hygiene_audit", "acq_hygiene_audit",
    "datasift_record_lookup", "kpi_engine",
    "market_weather", "property_counts", "value_band", "buy_box", "leads_overlay",
    "unique_buyers", "demand_score", "farm_rank", "closed_deal_overlay",
}
# Shipped account-setup skills. Delegated, they only read or preview, with commit forced off.
_PREVIEWS = {
    "records_filter_presets", "siftmap_filter_presets", "account_tags", "account_lists",
    "task_presets", "siftline", "custom_fields", "account_statuses", "sequences",
}
DELEGATED_NO_SPEND = {"refused": True, "cap": 0, "reason": "delegated work can't approve paid property usage"}
DELEGATED_READ_ONLY = "delegated work only reads and reports"


def _built_in(tool_name: str, skill: str) -> bool:
    """A shipped skill with its own rule below. Another skill reusing the tool's name doesn't inherit it."""
    known = tool_name in _REVIEWED | _PREVIEWS | set(_ESTIMATES) | set(_DIRECT) | {"datasift_account"}
    return known and (not skill or skill == tool_name.replace("_", "-"))


def needs_entry(tool: skills.Tool) -> bool:
    """True for a skill that can only be delegated through a reviewed entry in app/delegable.py."""
    return not _built_in(tool.name, tool.skill)


def delegable(agent: Agent, skill: str, tool_name: str) -> bool:
    return _built_in(tool_name, skill) or delegable_reads.entry(skill, agent.skills_dir) is not None


def skill_of(tool_name: str) -> str:
    """The skill behind a tool name, even when a custom adapter names its tool differently."""
    guess = tool_name.replace("_", "-")
    if guess in skills._ADAPTERS or tool_name in ("", "analysis", "read_objective"):
        return guess
    return skills.skill_for_tool(tool_name) or guess


def scoped_args(tool: skills.Tool, args: dict, *, delegated: bool, agent: Agent | None = None) -> dict:
    """Enforce at both dispatch and execution. A model cannot grant its own approval."""
    args = dict(args)
    if delegated and needs_entry(tool):
        if any(args.get(k) for k in ("commit", "confirm", "commit_map")):
            raise ValueError("That needs the operator's direct approval; no action taken.")
        return delegable_reads.inputs(tool.skill, args, agent.skills_dir if agent is not None else None)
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
    elif tool.name not in _REVIEWED:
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
# Opening paid property detail through the account skill.
DETAIL_ASK = re.compile(
    r"\b(?:open|show|pull)\b.{0,90}\b(?:details?|price history|those|them)\b"
    r"|\b(?:read|get)\b.{0,60}\b(?:details?|price history)\b"
    r"|\bprice history\b"
    r"|\bopen (?:up )?(?:all|every|those|them|\d+)\b"
    r"|\bread those\b"
    r"|\b(?:allowed to|should be able to) read\b",
    re.I,
)
# The other skills that can open paid detail. Their own request is enough, unless a rule says to ask first.
_PAID_READS = {
    "farm_rank": re.compile(r"\bfarm rank\w*|\brank (?:the |our |my )?farm\b"),
    "unique_buyers": re.compile(r"\bunique (?:buyers?|investors?)\b"),
    "demand_score": re.compile(r"\bdemand scores?\b"),
    "closed_deal_overlay": re.compile(r"\bclosed[- ]deals?\b|\boverlay.{0,20}(?:deals?|closings?)\b"),
}
_WORK = {**_DIRECT, **_ESTIMATES, **_PAID_READS}
_NO_WRITE = re.compile(
    r"\b(?:don't|dont|do not|no|without|never|skip)\b[^.!?;]{0,30}\b(?:post|tag|upload|pdf|board|record|writ\w*|save)\b"
    r"|\b(?:preview|dry run|just show|only show|show me first)\b"
)


_POST_REPORT = re.compile(
    r"\b(?:post|put|write|save) (?:it |that |the |this |a |my |your |comps? |rehab |"
    r"report |summary |estimate |results? |on |to |record |message )*(?:board|note)\b"
)
_USE_USAGE = re.compile(
    r"\b(?:i (?:approve|authorize)|use|spend) (?:the |my |our )?(?:property usage|siftmap usage|credits)\b"
)
_PERMITS = (_POST_REPORT, _USE_USAGE)
_STOP_AFTER_ADDRESS = re.compile(
    r"\b(?:but|without|and|or|please|pls|for|with|using|then|also|today|now|asap|thanks?|"
    r"don t|dont|do not|no|never|skip|quick|full|mode|arv|buyers?)\b"
)

# The next thing they said, not more of the address, unless it could still be telling us where.
_NEXT_AFTER_ADDRESS = re.compile(
    r"\b(?:use|ask|send|let|before|after|once|when|until|if|it|its|i|you|get|check|make|give|only|as|my|wait|hold|nothing|this|that|go|first|pending|keep|leave|show|stay|run|must|has|needs|nobody|just|chat|internal)\b")
_MAYBE_WHERE = re.compile(
    r"\d|\b(?:in|near|around)\b(?! (?:datasift|crm|chat|here|discord|slack|th(?:e|is) (?:record|crm|board|account|chat|channel|thread|room)|an? |my |your |it\b))|\b(?:"
    + "|".join(re.escape(name) for name in STATE_CODES) + r")\b")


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
    after = _NEXT_AFTER_ADDRESS.search(tail)
    if after and not _MAYBE_WHERE.search(text[hit.end():].strip()[after.start():]):
        tail = tail[:after.start()].strip()
    said = f"{street}, {tail}" if tail else street
    return address_match.compare(said, raw_addr) == "match"


def _place_words(text: str) -> set[str]:
    text = str(text or "")
    words, _ = address_match.locality(text)
    unit = address_match.unit_of(text)
    return (words | set(re.findall(r"\b\d{5}\b", text)) | ({f"unit {unit}"} if unit else set())) - {"county"}


def stray_place(text: str, args: dict, tool_name: str) -> str:
    """The place this would run on, when only a quote or something they turned down named it. One from the conversation
    is fine."""
    pattern = _DIRECT.get(tool_name) or _ESTIMATES[tool_name]
    elsewhere = _place_words(asks.aside(text, pattern, _PERMITS))
    if not elsewhere:
        return ""
    own = _place_words("\n".join(asks.subjects(text, pattern, _PERMITS)))
    named = False
    for field in ("address", "zip", "county", "city", "neighborhood", "state"):
        place = _place_words(args.get(field) or "")
        if field == "state" and named:
            continue  # They named the county or address. Its state can come from what they quoted.
        if place & elsewhere - own:
            return str(args[field]).strip()
        named = named or bool(place and place <= own)
    return ""


_AGAIN = {
    "underwrite": "Go ahead and underwrite {address} with credits, and post it",
    "market_analysis": "Go ahead and run the market analysis for {county} {state} with credits",
    "siftmap_buyer_finder": "Go ahead and find buyers for {place} with credits",
    "real_estate_comping": "Go ahead and run comps for {address}",
    "rehab_estimator": "Go ahead and run rehab for {address}",
}


def _their_words(payload: dict) -> list[str]:
    """What the operator typed about this work. A teammate's note or a model's instructions never count."""
    # Every queued job runs as internal. One that isn't delegated was saved with the operator's own message (branch).
    theirs = not any(payload.get(k) for k in ("delegated", "handed_off_by")) and (not payload.get("internal") or bool(payload.get("tool")))
    said = [payload.get("original") if theirs and payload.get("correction") else "", payload.get("text") if theirs else "",
            payload.get("asked"), *(payload.get("additions") or [])]
    return [str(part) for part in said if part]


def held_back(payload: dict, args: dict | None = None, tool_name: str = "") -> list[str]:
    """The one decision about an "ask me first" rule: which of start, spend and post still wait for the operator on this
    job. Everything that queues, runs, spends or posts asks here, so a yes covers the job it was given for and no other.
    Without a tool it's the whole turn: what no job in it has a yes for."""
    standing, held = set(payload.get("standing") or []), set(payload.get("held") or [])
    if not standing | held:
        return []
    args = args if isinstance(args, dict) else {}
    works = _WORK
    if tool_name == "datasift_account" and args.get("action") == "map-detail":
        works, tool_name = {**_WORK, "map-detail": DETAIL_ASK}, "map-detail"

    def given(words: str) -> set[str]:
        if tool_name:
            return asks.permits(words, tool_name, works, args)
        everything = {**_WORK, "map-detail": DETAIL_ASK}
        return set().union(asks.permits(words, "", _WORK), *(asks.permits(words, name, everything) for name in everything))

    left = (standing - given("\n".join(_their_words(payload)))) | (held - given(str(payload.get("since") or "")))
    return [name for name in asks.NAMES if name in left]


def on_hold(payload: dict, args: dict, tool_name: str) -> str:
    """Why this waits for the operator, or "". Asking us to check with them first isn't a yes, whoever is holding the work."""
    if not payload.get("operator_id"):
        return ""
    # A free estimate can run on any account. Its post and its paid opens can't.
    if usage.moved(payload) and (tool_name in _DIRECT or payload.get("approvals") or approvals(payload, args, tool_name)):
        return (f"Nothing ran: {usage.MOVED}, so their yes was for the other one. Say so and ask one question: run it on the "
                f"account that's connected now? Their yes has to name the request, like \"{_again(args, tool_name)}\"")
    waiting = set(held_back(payload, args, tool_name)).union(
        *(asks.awaiting(part, str(args.get("address") or "")) for part in _their_words(payload)))
    if not waiting & ({"start", "spend"} if tool_name in _DIRECT else {"start"}):
        return ""
    again, address = _again(args, tool_name), str(args.get("address") or "")
    if tool_name == "underwrite" and any(
            asks.posting(part, address) == "no" and "post" not in asks.awaiting(part, address) | asks.permits(part, tool_name, _WORK, args)
            for part in _their_words(payload)):
        again = again.replace("and post it", "but don't post it")  # They already said it stays here.
    what = "before this starts" if "start" in waiting else "before any property usage is spent"
    return (f"They want a go-ahead {what}: theirs, or from whoever they said has to approve it. Nothing ran. "
            "Say what it would do and ask one question: go ahead? "
            f"Their yes has to name the request, like \"{again}\"")


def _again(args: dict, tool_name: str) -> str:
    place = next((str(args[k]) for k in ("address", "zip", "neighborhood", "city", "county") if args.get(k)), "that place")
    words = _AGAIN[tool_name].format(address=place, place=place, county=args.get("county") or place, state=args.get("state") or "")
    return " ".join(words.split())


def direct_grants(payload: dict, args: dict, tool_name: str) -> list[str]:
    """Underwrite, buyer finder and market analysis: the operator asking for it in their own words is the approval.

    Underwrite gets usage and the record write (note, tags, PDF) unless they hold one back or it isn't clear.
    The other two get paid opens. A teammate's request, a rerun, something they said not to do, or a request or place
    that is only in a quote grants nothing. app/asks.py does the reading.
    """
    pattern = _DIRECT.get(tool_name)
    if pattern is None or not payload.get("operator_id") or any(payload.get(k) for k in (
        "internal", "delegated", "handed_off_by", "rerun", "correction", "practice_id",
    )):
        return []
    said = str(payload.get("text") or "")
    hedged = " ".join(quotes.doubts(said).replace("’", "'").casefold().split())
    if (not asks.wants(said, pattern) or "start" in asks.awaiting(said, str(args.get("address") or "")) or stray_place(said, args, tool_name)
            or re.search(r"\b(?:how (?:do|does|would|could)|what happens|explain|(?<!where )should (?:we|i))\b", hedged)):
        return []
    if intent.about(said) or not intent.orders(said, pattern):
        return []
    noun = {"market_analysis": r"market\s+(?:analysis|research)",
            "underwrite": r"underwrit\w*|offer package|quick screen",
            "siftmap_buyer_finder": r"buyers?"}.get(tool_name, "")
    if noun and intent.declined(said, noun):
        return []
    grants = [] if asks.spending(said) else ["commit_map"]
    if intent.place_mismatch(said, args):
        grants = [g for g in grants if g != "commit_map"]
    if tool_name == "underwrite":
        address = str(args.get("address") or "")
        own = asks.subjects(said, pattern, _PERMITS)
        if not all(any(_address_matches_operator(part, address) for part in parts) for parts in (own, ["\n".join(own)])):
            return []
        if "commit_map" not in grants:
            return []
        if not asks.posting(said, address):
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
    if re.search(r"\b(?:should|would|if|maybe|might|preview|example|explain|how to|how do|how can|what happens|"
                 r"what does|could we|unless|except)\b", " ".join(quotes.doubts(said).casefold().split())):
        return []
    # Don't infer which report to publish or expand a partial address to a different city.
    named = [name for name, pattern in _ESTIMATES.items() if asks.wants(said, pattern)]
    address = " ".join(re.findall(r"\w+", str(args.get("address") or "").casefold()))
    requests = [" ".join(re.findall(r"\w+", part.casefold())) for part in asks.subjects(said, _ESTIMATES[tool_name], _PERMITS)]
    if (named != [tool_name] or "start" in asks.awaiting(said, str(args.get("address") or "")) or not re.match(r"\d+\w* \w", address)
            or not any(f" {address} " in f" {request} " for request in requests)):
        return []
    grants = []
    if asks.covers(said, _POST_REPORT, tool_name, _WORK, args) and not asks.posting(said, str(args.get("address") or "")):
        grants.append("post_note")
    if asks.covers(said, _USE_USAGE, tool_name, _WORK, args) and not asks.spending(said):
        grants.append("commit_map")
    return grants


def branch(agent: Agent, tool: skills.Tool, args: dict, ask: str, *, delegated=False, expected="", operator=None) -> dict:
    inputs = scoped_args(tool, args, delegated=delegated, agent=agent)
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
                                 **{k: operator[k] for k in ("asked", "additions") if (operator or {}).get(k)},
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


def _run_entry(agent: Agent, tool: skills.Tool, args: dict, attachments: list[dict]) -> tuple[str, bool]:
    reviewed = skills.Tool(tool.name, tool.skill, {}, lambda given: delegable_reads.run(agent, tool.skill, given))
    with usage.scope({"usage": DELEGATED_NO_SPEND}), usage.Account.read_only(DELEGATED_READ_ONLY):
        return skills.run_tool(reviewed, args, attachments, private=True)


_GRANTS = ("commit", "confirm", "commit_map", "commit_note", "post_note", "post", "spend_usage", "approvals",
           "detail_opens_per_pull")


def scoped_refusal(scope: dict, tool_name: str, skill: str = "", args: dict | None = None) -> str:
    """Why a request narrowed by "don't query <one thing>" can't run this call, or "". Only free reads of what
    they did name get through."""
    if not scope:
        return ""
    args = args if isinstance(args, dict) else {}
    if lookups.allows(tool_name, skill, args):
        return ""
    if tool_name == "delegate":
        inner = str(args.get("tool") or "analysis")
        return scoped_refusal(scope, inner, skill_of(inner), args.get("inputs"))
    if any(args.get(k) for k in _GRANTS):
        return lookups.SCOPED
    if tool_name == "datasift_account":
        action = str(args.get("action") or "").strip()
        if action not in _READS:
            return lookups.SCOPED
        if action == "help":
            return ""
        names, given = [action, _OUTCOME.get(action, "")], args.get("args")
    elif tool_name == "read_dataset":
        source = str(args.get("source") or "")
        names, given = [source, _OUTCOME.get(source, "")], args.get("args")
    elif skill and tool_name != "underwrite" and (
            _built_in(tool_name, skill) and tool_name not in _PREVIEWS or delegable_reads.entry(skill) is not None):
        names, given = [tool_name, skill, _OUTCOME.get(tool_name, "")], args
    else:
        return lookups.SCOPED
    given = given if isinstance(given, dict) else {"args": given}
    return "" if lookups.permits(scope, names, given) else lookups.SCOPED


def late_limit(payload: dict) -> str:
    """A limit or hold the operator added after this job started: "off", "hold", "scoped" or ""."""
    task_id = payload.get("task_id")
    if not task_id or not payload.get("conversation_id"):
        return ""
    from . import bus

    try:
        uuid.UUID(str(task_id))
    except ValueError:
        return ""
    with bus.transaction() as tx:
        row, depth = tx.task(task_id, lock=False), 0
        state = ""
        while row and depth < 20:
            data = row["payload"]
            if data.get(lookups.FIELD) or lookups.expired(data):
                return "off"
            if lookups.holding(data):
                state = "hold"
            elif depth == 0 and data.get(lookups.SCOPE) and not payload.get(lookups.SCOPE) and payload.get("tool"):
                state = "scoped"  # Narrowed after it started. It starts over under the narrower scope.
            row = tx.task(row["parent_task_id"], lock=False) if row.get("parent_task_id") else None
            depth += 1
    return state


def run_skill_job(agent: Agent, payload: dict) -> dict[str, Any]:
    """A result is evidence, never an announcement or an instruction."""
    tool_name = str(payload.get("tool") or "")
    skill = str(payload.get("skill") or "")
    if lookups.off(payload):
        return {"ok": False, "source": tool_name, "error": lookups.REFUSED}
    scope = lookups.scope(payload)
    if scope and (why := scoped_refusal(scope, tool_name, skill, payload.get("args"))):
        return {"ok": False, "source": tool_name, "error": why}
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
    # A narrowed request runs every read the way delegated work runs: no writes and nothing to spend.
    delegated = bool(payload.get("delegated") or payload.get("read_only") or scope)
    try:
        args = scoped_args(tool, payload.get("args") or {}, delegated=delegated, agent=agent)
    except ValueError as exc:
        return {"ok": False, "source": tool_name, "error": str(exc)}
    if tool_name in _DIRECT or tool_name in _ESTIMATES:
        if held := on_hold({**payload, "delegated": delegated}, args, tool_name):
            return {"ok": False, "source": tool_name, "error": held}
    # The rules saved with the job count here too, whatever the request text it was queued with says.
    text = "\n".join(part for part in (asks.reminder(held_back({**payload, "delegated": delegated}, args, tool_name)), payload.get("text")) if part)
    if tool_name in _ESTIMATES:
        # Recheck the saved direct request against the actual job inputs. A delegated
        # instruction, an earlier grant or a changed tool/address cannot authorize a post.
        request = {"operator_id": payload.get("operator_id"), "text": text, "delegated": delegated}
        grants = set(payload.get("approvals") or []) & set(approvals(request, args, tool_name))
        if "post_note" not in grants:
            args.update(post_note=False, commit_note=False)
        if args.get("commit_map") and "commit_map" not in grants:
            return {"ok": False, "source": tool_name, "error": "No direct property usage approval for this address."}
    if tool_name in _DIRECT:
        request = {"operator_id": payload.get("operator_id"), "text": text, "delegated": delegated}
        grants = set(payload.get("approvals") or []) & set(direct_grants(request, args, tool_name))
        args = apply_direct(tool_name, args, grants)
        if tool_name == "underwrite" and "commit_map" not in grants:
            return {"ok": False, "source": tool_name, "error": "Underwrite runs only on the operator's own request naming the address."}
    label = outcome_label(tool, args)
    attachments: list[dict] = []
    if late := late_limit(payload):
        if late in ("hold", "scoped"):
            return {"ok": False, "source": tool_name, "error": lookups.REFUSED, "held_back": True}
        return {"ok": False, "source": tool_name, "error": lookups.REFUSED}
    if delegated and needs_entry(tool):
        out, is_error = _run_entry(agent, tool, args, attachments)
    else:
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
