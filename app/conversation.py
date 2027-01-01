"""Durable intake and context. The same operator can use linked voice and text.

Only high-confidence paraphrases collapse. No embeddings, age window or
substring test: changing one input must not quietly discard the new request.
"""
from __future__ import annotations

import re
import json
import time
import uuid
from dataclasses import replace

from . import asks, batch, bus, datasets, jobs, late_limits, lesson_access, lookups, objectives, origin, privacy, quotes, rate_queue, registry, rooms
from . import intent as reading
from .channels import named_members
from .scope import neighborhood_search
from .talk import conversation_mode

from throttle import account_id  # noqa: E402 (skills puts clients/ on sys.path)

RECENT_LIMITS = 4  # messages that "Don't start yet" and other one-off limits last

_ACTION = re.compile(
    r"\b(?:run|look ?up|search|pull|execute|analy[sz]e|check|open|post|assign|delegate|"
    r"ask|compare|audit|show me|find|build|estimate|calculate|send|update|create|rank|retrieve|"
    r"list (?:all|every|the)|give me|group|break down|count|export|"
    r"get me|transfer|hand (?:it |this |me )?(?:off|to)|pass (?:it|this|me) to|talk to|speak to|take over|"
    r"how many|how much|what(?:'s| is) (?:on|in)|our account|record count|"
    r"siftmap|sold properties|message board|activity log|arv|comps?|rehab|kpi)\b", re.I
)
_DISCUSS = re.compile(r"\b(?:brainstorm|discuss|opinions?|thoughts|what do (?:you|y'all|we) think|what if)\b", re.I)
_QUESTION = re.compile(
    r"^(?:wait |so |and |but )*(?:how|when|what|who|which|why|where|is|are|did|does|do|was|were|has|have you)\b"
)
_WINDOW = re.compile(
    r"(?:how far back (?:are|did|do|will) (?:you|we) (?:look(?:ing)?|go(?:ing)?|pull(?:ing)?|search(?:ing)?)|"
    r"(?:which|what)(?: s| is| was)? (?:the |your )?(?:date range|time (?:frame|period|window|range)|timeframe|lookback)"
    r"(?: (?:are|did|do|were|will) (?:you|we) (?:us(?:e|ing)|search(?:ing)?|look(?:ing)? at|pull(?:ing)?))?)"
    r"(?: (?:for|in|on) (.+))?"
)
_AGAIN = re.compile(r"^(?:please )?(?:run|pull|do|check|execute) (?:that|it|this) (?:again|once more)$|^rerun(?: it| that)?$")
_CANCEL_TASK = re.compile(
    r"\b(?:stop|cancel|kill|drop|clear|abort|end|forget)\s+"
    r"(?:(?:that|this|the|my|any|all|your|current|old)\s+)*"
    r"(?:tasks?|jobs?|runs?|pulls?|assignments?|work)\b"
)
_REPLAY = re.compile(r"^(?:please )?(?:say (?:that|it) again|repeat(?: that| it| your answer)?|what did you (?:just )?say)$")
_ADD = r"^(?:(?:and|also|please|then|can you|could you) )*(?:have|ask|get|let|consult|check with|delegate to) "
_CORRECT = re.compile(r"^(?:(?:no|wait) )?(?:actually|i meant|use|make (?:it|that)|change (?:that|it) to|instead|not)\b")
_FEEDBACK = re.compile(
    r"\b(?:feedback|i prefer|i d prefer|pronounce|pronunciation|say (?:the |those )?(?:zips?|numbers?)|"
    r"digit by digit|one digit at a time|each digit|individual digits|you re (?:repeating|going in circles)|"
    r"you already (?:said|told)|you keep saying)\b"
)
_PROGRESS = re.compile(
    r"^(?:so |wait |and |but |actually )*(?:how s (?:that|it) going|any (?:progress|update)|"
    r"what (?:did|has) \w+ (?:say|said|report|reported)|"
    r"(?:what|which) (?:are|were) you (?:checking|doing|looking at|using)|"
    r"(?:explain )?how (?:are|did|will) you (?:get|getting|find|finding|read|reading|pull|pulling|check|checking)|"
    r"(?:are|were|did|have) (?:you|\w+) (?:still |already )?(?:checking|using|working|looking|"
    r"checked|finished|asked|started|gotten|found|heard back)|"
    r"(?:what|which|how many) .* (?:have|did|are) (?:you|\w+) (?:check|read|use|cover|pull|finish)|"
    r"why (?:are|did|were) you (?:using|use|pull|checking|check))\b"
)
_STATUS = re.compile(
    r"^(?:(?:so|and|wait) )*(?:are you (?:still )?(?:working on|running|pulling|looking (?:at|up)|checking) "
    r"(?:it|that|this)(?: .*)?|what (?:are|were) you (?:pulling|checking|using|looking at)|"
    r"(?:which|what) (?:county|state|filters?|market|neighborhood|zip(?: code)?|address|dates?) "
    r"(?:are|did|do|were) (?:you|we) (?:in|use|using|checking|searching|pulling|looking at))$"
)
_NEEDS_RESULT = re.compile(
    r"^(?:so |and )?(?:what (?:did|have) (?:you|they|it|\w+) (?:find|found|get|return|come back with)|"
    r"how many (?:did (?:you|it|they) (?:get|find|return|pull)|were there|came back)|"
    r"what(?: s| is| was) (?:the |that |our )?(?:result|total|answer|arv|count|rehab estimate)|"
    r"what (?:are|were) (?:the |those )?(?:results|numbers|comps))$"
)


# "Yes", "looks good, save it", "go for it": a reply to a preview, whoever showed it.
_APPROVES = re.compile(
    r"^\W*(?:yes|yep|yeah|yup|ok(?:ay)?|sure|go ahead|go for it|do it|approved?|confirm\w*|proceed|perfect|lgtm|"
    r"(?:that |it |this )?(?:looks|sounds) (?:good|right|great)|that works|ship it|"
    r"(?:save|create|make|apply|build|commit|run|send) (?:it|that|this|them|those|both|all))\b", re.I,
)
_CARRY_CHARS = 16_000
_CARRY_ITEMS = 3
_VERIFIED_CHARS = 24_000  # One structured skill result may travel whole; bulk dumps still get fitted.
_NOTE_CHARS = 130  # the longest _left_out note


def _guests(rows, room):
    """A teammate handed into a channel stays reachable there while a preview could still be open."""
    since = time.time() - jobs.APPROVAL_TTL_SECONDS
    return tuple(dict.fromkeys(
        r["target_agent"] for r in rows
        if (r["payload"].get("handed_off_by") or r["payload"].get("guest_of"))
        and r["target_agent"] not in room.members and bus.timestamp(r["created_at"]) > since
    ))


def _size(value) -> int:
    return len(json.dumps(value, default=str))


def _left_out(value) -> str:
    kind = f"{len(value):,} items" if isinstance(value, (list, dict)) else "text"
    return f"[LEFT OUT, too long to pass on: {kind}, {_size(value):,} characters. Look it up before using it.]"


def _bulk_dump(value) -> bool:
    """A long row list, huge string or huge key set. Fitting it must not look like the whole result."""
    if isinstance(value, str):
        return len(value) > 4_000
    if isinstance(value, list):
        return len(value) > 50 or _size(value) > 8_000 or any(_bulk_dump(v) for v in value[:20])
    if isinstance(value, dict):
        return len(value) > 100 or any(_bulk_dump(v) for v in value.values())
    return False


def _fit(value, room: int):
    """The value in at most `room` characters of JSON. A part is whole or replaced by a note saying it was
    left out, never trimmed: half a list, filter or address looks like a complete one."""
    if _size(value) <= room:
        return value
    if not isinstance(value, dict):
        return _left_out(value)
    left = room - 2 - sum(_size(str(key)) + 4 for key in value)
    if left < len(value) * _NOTE_CHARS:
        return _left_out(value)
    fitted = {}
    for n, key in enumerate(sorted(value, key=lambda k: _size(value[k]))):  # Small parts first; big ones share the rest.
        fitted[key] = _fit(value[key], left // (len(value) - n))
        left -= _size(fitted[key])
    return {key: fitted[key] for key in value}


def carry(tx, row, *, drew_on=None, lessons=None) -> list[dict]:
    """The saved results behind a handoff, newest first. The teammate works from the data itself
    (exact ZIPs, filters, IDs), not from what the first agent remembered to repeat.
    `drew_on` collects the owner of any protected result passed on."""
    earlier = [r for r in tx.conversation(row["conversation_id"]) if r["status"] == "done"
               and r["target_agent"] == row["target_agent"] and str(r["id"]) != str(row["id"])
               and not r["payload"].get("practice_id")] if row.get("conversation_id") else []
    found, seen, left = [], set(), _CARRY_CHARS

    def add(item, owner="", *sources):
        nonlocal left
        item = privacy.mask_phones(item)  # Before measuring: a masked number can be longer.
        key = json.dumps([item["tool"], item["inputs"]], sort_keys=True, default=str)
        if key in seen or len(found) >= _CARRY_ITEMS:
            return
        seen.add(key)
        size = _size(item) + 2
        if size > left:
            if left < 2000:
                return
            # Bulk dumps stay inside the carry budget and never look complete. A structured verified
            # result travels whole: a truncated buy box or filter looks finished and is not.
            if _bulk_dump(item) or size > _VERIFIED_CHARS:
                item = _fit({**item, "cut_short": True}, left - 2)
            else:
                item = {**item, "cut_short": False}
        left -= min(_size(item) + 2, left)
        found.append(item)
        if lessons is not None:
            lesson_access.merge(lessons, *sources)
        if owner and drew_on is not None and not drew_on:
            drew_on.append(owner)

    for task in [row, *earlier[:10]]:
        for child in reversed(tx.children(task["id"])):
            data, proof = child["payload"], (child.get("result") or {}).get("evidence") or {}
            action = (data.get("args") or {}).get("action") if data.get("tool") == "datasift_account" else ""
            if (child["status"] != "done" or not proof.get("ok") or not proof.get("facts")
                    or child["task_type"] not in ("skill_job", "read_objective") or action in objectives.DISCOVERY
                    or origin.elsewhere(child, row["payload"]) or origin.elsewhere(task, row["payload"])):
                continue
            facts = proof["facts"]
            if isinstance(facts, dict):  # Those tell the first agent how to word its own reply.
                facts = {k: v for k, v in facts.items() if k not in ("note", "hint", "next", "steps", "proofs",
                                                                      "refused", "choices")}
            add({"from": child["target_agent"], "tool": data.get("tool") or child["task_type"],
                 "inputs": data.get("args") or data.get("inputs"), "as_of": str(child.get("finished_at") or ""),
                 "facts": facts}, origin.drawn(child) or origin.drawn(task), data, task["payload"])
        if task is row:
            for item in row["payload"].get("carried") or []:
                add(item, origin.drawn(row), row["payload"])
    return found


def words(text: str, target: str = "") -> str:
    line = " ".join(re.findall(r"[^\W_]+", text.casefold()))
    line = re.sub(r"^(?:(?:please|hey|okay|ok|uh|um) )+", "", line)
    if target:
        called = max((n for n in map(registry.spoken, registry.aliases(target)) if n and line.startswith(f"{n} ")),
                     key=len, default="")
        if called:
            line = line[len(called) + 1:]
    return re.sub(r"^(?:(?:can|could|would) you )?(?:please |tell me |remind me )*", "", line).removesuffix(" please")


def _adds_helper(line: str) -> bool:
    """'Also have <teammate> ...' adds a branch to the work in progress."""
    lead = re.match(_ADD, line)
    if not lead:
        return False
    rest = line[lead.end():] + " "
    return any(rest.startswith(f"{name} ") for name in {registry.spoken(n) for n in registry.team()} - {""})


def _folded(line: str) -> str:
    """The line with each multi-word agent name as one word, for patterns that expect one."""
    return " ".join(w.replace("-", "").replace("_", "") for w in registry.fold(line.split(), lambda n: registry.spoken(n).split()))


def intent(text: str, target: str = "") -> str:
    line = words(text, target)
    match = _WINDOW.fullmatch(line)
    if match and not re.search(r"[\d<>+=$#%/]", text):
        return "window:" + (match[1] or "")
    # Preserve amounts, dates, negations and all filter values, including punctuation.
    normalized = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text.casefold().strip())
    if target:
        normalized = re.sub(rf"^(?:(?:hey|hi|please)[,\s]+)*@?{registry.pattern([target])}(?![\w-])[,\s:]*", "", normalized)
    normalized = re.sub(r"^(?:(?:can|could|would) you )?(?:please |tell me |remind me )*", "", normalized)
    exact = bool(re.search(r"[\d<>+=$#%/-]", normalized))
    if exact:
        line = " ".join(normalized.split()).strip(" ?.!")
    line = re.sub(r"^(?:look up|lookup|pull up|find) (?:the )?record (?:for |at )?", "record ", line)
    line = re.sub(r"^(?:how many|what s the count of|what is the count of) ", "count ", line)
    return ("exact:" if exact else "ask:") + line


def scope_id(source: str, channel: str, thread: str | None, operator: str) -> str:
    platform = "discord" if source in ("discord", "voice") else source
    return f"{platform}:{channel}:{thread or '-'}:{operator}"


def _cancel(tx, row):
    for child in tx.children(row["id"]):
        if child["status"] in bus.OPEN:
            _cancel(tx, child)
    row["payload"].pop("checkpoint", None)
    row.update(status="superseded", claimed_by=None, claimed_at=None, finished_at=bus._now())
    tx.save(row)
    tx.event(row["id"], row["target_agent"], "superseded", {})


def _unsafe(tx, row):
    return (row["task_type"] == "skill_job" and not row["payload"].get("safe_retry")) or any(
        _unsafe(tx, child) for child in tx.children(row["id"])
    )


def _request(data):
    """Retain context across successive corrections, an added branch and an intentional rerun."""
    parts = [data["text"]]
    for extra in data.get("additions", []):
        if extra not in data["text"].splitlines():
            parts.append(extra)
    return quotes.joined(parts[0], *parts[1:]) if len(parts) > 1 else parts[0]


def operator_words(data) -> str:
    """Everything the operator said about this work. A teammate's note is never the operator's word."""
    if data.get("asked"):
        return data["asked"]
    if "relayed" in data:
        return data["relayed"]
    return quotes.joined(data.get("original"), _request({"text": "", **data}), *data.get("feedback", []))


def relayed(data):
    """Whether this request's own wording may hold what an agent read or wrote."""
    return bool(data.get("handed_off_by")) or "relayed" in data


def own_words(data):
    """The part of a request that is safe to show under any connection."""
    if relayed(data):
        return data.get("relayed", data.get("asked")) or ""
    return "\n".join([data.get("original", ""), _request(data)]).strip()


def _take_up(payload, previous, said=""):
    """Tie a new request that copies protected wording to its owner. False when that owner changed."""
    if origin.elsewhere(previous, payload) or origin.stopped(previous) and relayed(previous["payload"]):
        return False
    owner = origin.drawn(previous)
    lesson_access.keep(payload, previous["payload"])
    if owner:
        payload["drew_on"] = owner
    if owner or lesson_access.of(previous["payload"]):
        payload["relayed"] = "\n".join(p for p in (own_words(previous["payload"]), said) if p)
    return True


def _rules(tx, scope, text, rows, *, practice):
    """The limits they've set for good ("Ask me before you spend anything"), kept until they lift them. Saved per operator
    and place, so they outlast the recent messages and a restart. A limit follows the person. Lifting one only counts for
    the DataSift account it was lifted on. Returns what's in force for a message, given its words."""
    account, requests = account_id() or "none", (jobs._DIRECT | jobs._ESTIMATES).values()
    earlier = ["\n".join([r["payload"].get("text") or "", *r["payload"].get("additions", [])])
               for r in sorted(rows, key=lambda r: bus.timestamp(r["created_at"]))
               if r["task_type"] in ("operator_message", "team_chat") and not r["payload"].get("rerun")]
    key = f"standing:{scope}"
    saved = tx.get(key)
    held = saved or {"rules": [], "lifted": {}}
    if not practice:
        # The first message after this shipped picks up a rule that's still in the recent messages.
        for said in [*(earlier if saved is None else []), text]:
            sets, lifts = asks.changes(said, requests)
            lifted = {who: sorted(set(names) - sets) for who, names in held["lifted"].items()}
            rules = set(held["rules"]) | sets
            lifted[account] = sorted((set(lifted.get(account, [])) | lifts) & rules - sets)
            held = {"rules": sorted(rules), "lifted": {who: names for who, names in lifted.items() if names}}
        if held != (saved or {"rules": [], "lifted": {}}):
            tx.put(key, held)
    kept = set(held["rules"]) - set(held["lifted"].get(account, []))
    return lambda words: asks.standing(earlier[-RECENT_LIMITS:], words, requests, kept)


def _hold_unstarted(tx, opened, names):
    """A limit they add seconds later reaches work that's still waiting to start. Nothing has been spent or posted yet.
    It came after whatever that work was asked with, so only a yes they give from here on (`since`) settles it."""
    for row in opened if names else ():
        for job in (row, *tx.children(row["id"])):
            if job["status"] == "pending" and not job["payload"].get("resume"):
                job["payload"].update(held=[n for n in asks.NAMES if n in names or n in job["payload"].get("held", [])], since="")
                tx.save(job)


def _resolve(candidates, line, ref):
    """An explicit reply wins; otherwise require one matching address or county."""
    if ref:
        for row in candidates:
            if row["payload"].get("first_message_id") == ref:
                return row
    tokens = set(line.split())
    matches = []
    for row in candidates:
        data = row["payload"]
        request = words(data.get("original", "") + " " + data["text"])
        if tokens.intersection(re.findall(r"\b(?:\d{2,}|[a-z]+(?= county\b))", request)):
            matches.append(row)
    return matches[0] if len(matches) == 1 else None


def _unanswered(tx, scope, voice, opened, history, practice):
    """A delivered text may be queued for speech even beyond the current history window."""
    yield from opened
    awaiting = rooms.awaiting_speech(tx, scope, voice)
    for row in history:
        if str(row["id"]) in awaiting:
            awaiting.remove(str(row["id"]))
            yield row
    for task_id in awaiting:
        older = tx.task(task_id, lock=False)
        if older and older["conversation_id"] == scope and older["payload"].get("practice_id") == practice:
            yield older


def _pending_picker(history, target):
    """A question about the filters doesn't close a picker. A new subject or owner does."""
    for row in history:
        if row["target_agent"] != target or row["thread_id"] != history[0]["thread_id"]:
            return None
        if not row["payload"].get("status_only"):
            return row if (row.get("result") or {}).get("neighborhood_pick") else None
    return None


def _pick_search(previous, line):
    """Only an exact offered name can continue a saved, free SiftMap search."""
    picker = previous["result"]["neighborhood_pick"]
    name = line.removeprefix("use ").removesuffix(" instead")
    matches = [choice for choice in picker["choices"] if words(choice) == name]
    if len(matches) == 1:
        args = picker["args"]
        return {**args, "query": {**args["query"], "neighborhood": matches[0]}}
    return None


def _link_replies(data, payload):
    """A typed and spoken request can share one job but still need both replies."""
    if data.get(lesson_access.COMPANY) != payload.get(lesson_access.COMPANY):
        data[lesson_access.COMPANY] = ""  # Words taken in for two companies authorize no learning.
    if payload.get("voice") and not data.get("voice"):
        data["voice"] = payload["voice"]
    elif data.get("voice") and not payload.get("voice"):
        data["also_typed"] = True


def _join(data, payload):
    """Another message becomes part of this turn. Keep when it was sent and what it replied to."""
    data["text"] = quotes.sealed(quotes.closed(data["text"])) + "\n" + payload["text"]
    if data.get(lesson_access.COMPANY) != payload.get(lesson_access.COMPANY):
        data[lesson_access.COMPANY] = ""  # Words taken in for two companies authorize no learning.
    if "standing" in payload:  # One turn now, under the rules as they are after the last message.
        data["standing"] = payload["standing"]
    if data.get("held"):
        data["since"] = f"{data.get('since') or ''}\n{payload['text']}".strip()
    data.setdefault("joined", []).append({k: payload.get(k) for k in ("first_message_id", "reply_ref", "arrived")})


def _reusable(child, keep):
    """Only complete, scope-independent datasets or their read-only controllers."""
    info = child["payload"]
    if child["task_type"] == "dataset_read":
        sources = {info["args"]["source"]}
    elif child["task_type"] == "read_objective":
        sources = set((info.get("objective") or {}).get("required_data", [])) & set(datasets.SOURCES)
    else:
        return False
    if not sources or not sources <= keep:
        return False
    proof = (child.get("result") or {}).get("evidence") or {}
    return child["status"] in bus.OPEN or child["status"] == "done" and proof.get("ok")


def dependencies(tx, row):
    """A clarification gets a fresh delivery ID while retaining compatible evidence, never approvals."""
    children = [c for c in tx.children(row["id"]) if c["status"] != "superseded"]
    data = row["payload"]
    if not data.get("clarification_of") or not data.get("carry_sources"):
        return children
    previous = tx.task(data["clarification_of"], lock=False)
    if (not previous or previous["status"] != "done" or previous["parent_task_id"]
            or previous["target_agent"] != row["target_agent"]
            or previous["conversation_id"] != row["conversation_id"]
            or str(previous["thread_id"]) != str(row["thread_id"])
            or previous["payload"].get("operator_id") != data.get("operator_id")
            or not (previous["payload"].get("objective") or {}).get("awaiting")):
        return children
    keep = set(data["carry_sources"])
    keys = {bus.dependency_key(c) for c in children}
    if previous["payload"]["objective"]["awaiting"] == "record":
        # Choosing a record changes only the work that asked. Everything else that finished stands.
        redo = data.get("redo")
        earlier = [c for c in dependencies(tx, previous) if (c["payload"].get("bound") or {}).get("outcome") != redo]
        return children + [c for c in earlier if c["status"] == "done" and bus.dependency_key(c) not in keys
                           and (c["task_type"] == "dataset_read" or c["payload"].get("bound")
                                or _reusable(c, keep))]
    return children + [c for c in tx.children(previous["id"])
                       if c["status"] == "done" and bus.dependency_key(c) not in keys and _reusable(c, keep)]


def _revise(tx, row, payload, fingerprint):
    """A scope change fences the old controller, not independent verified work."""
    data = row["payload"]
    correction = payload["text"]
    original = quotes.joined(data.get("original", ""), _request(data)).strip()
    previous = data["objective"]
    goal = objectives.contract(quotes.sealed(original) + "\nCorrection: " + correction)
    if not goal["required_data"]:
        goal.update(required_data=previous["required_data"], operations=previous.get("operations", []))
    # Full board data has no market/date filter. A time or county correction
    # cannot invalidate it, just as changing a board cannot change county sales.
    market = re.search(r"\b(?:months?|dates?|year|county|market|sold properties|timeframe)\b", correction, re.I)
    pipeline = re.search(r"\b(?:board|preset|list)\b", correction, re.I)
    keep = {"board"} if market and not pipeline else datasets.ZIP_SETS if pipeline and not market else set()
    if re.search(r"\b(?:order|sort|rank by|group by|phase|column)\b", correction, re.I) and not (market or pipeline):
        keep = set(datasets.SOURCES)
    if data.get("carry_sources"):
        data["carry_sources"] = sorted(keep.intersection(data["carry_sources"]))
    if "board" in keep and previous.get("board"):
        goal.setdefault("board", previous["board"])
    for child in tx.children(row["id"]):
        if child["status"] == "superseded" or _reusable(child, keep):
            continue
        _cancel(tx, child)
    _link_replies(data, payload)
    if "relayed" in data:
        data["relayed"] = "\n".join(p for p in (data["relayed"], correction) if p)
    data.update(text=correction, original=original, correction=True, objective=goal,
                scope_version=data.get("scope_version", 0) + 1, revision=data.get("revision", 0) + 1,
                intents=[fingerprint], resume=True, asked_at=time.time())
    for field in ("checkpoint", "progress", "receipt", "additions"):
        data.pop(field, None)
    row["result"] = {k: v for k, v in (row.get("result") or {}).items() if k in ("calls", "turns")}
    if row["status"] not in ("claimed", "running"):
        row.update(status="waiting", available_at=bus._now())
    tx.save(row)
    tx.event(row["id"], row["target_agent"], "corrected", {"version": data["scope_version"]})
    bus.wake(tx, row["id"])


def _extend(tx, row, payload, fingerprint, *, question):
    """Adding an independent branch must not wait for, or restart, existing pulls."""
    data = row["payload"]
    data.setdefault("intents", []).append(fingerprint)
    data.setdefault("questions" if question else "additions", []).append(payload["text"])
    data["revision"] = data.get("revision", 0) + 1
    _link_replies(data, payload)
    if question:
        data.pop("receipt", None)
        data["asked_at"] = time.time()
        row["priority"] = bus.LIVE
        if row["status"] == "ready":
            data["resume"] = True
            row.update(status="pending", priority=bus.LIVE, available_at=bus._now(), attempts=0)
    elif row["status"] == "pending" and not data.get("resume"):
        _join(data, payload)
        data["objective"] = objectives.contract(data["text"])
    else:
        bus.insert_child(tx, row, {
            "target_agent": row["target_agent"], "task_type": "assignment_add",
            "retry_key": str(uuid.uuid5(uuid.NAMESPACE_URL, fingerprint)),
            "payload": {"text": payload["text"], "asked": payload["text"], "held": [], "account": payload.get("account"),
                        "original": quotes.joined(data.get("original", ""), data["text"]).strip(),
                        "safe_retry": True, "delegated": True, "standing": payload.get("standing", []),
                        **(origin.seal(data) if origin.held(data) or (data.get("objective") or {}).get("outcomes")
                           else origin.derive(data))},
        })
        if row["status"] in ("pending", "ready"):
            row.update(status="waiting", claimed_at=None, claimed_by=None, available_at=bus._now())
    tx.save(row)
    tx.event(row["id"], row["target_agent"], "question" if question else "extended", {})


def register(room, payload, *, called, source, message_id, reply_to, delay=0, task_type="operator_message"):
    """Reserve a whole turn atomically, including retries and the debounce period."""
    text = payload["text"] = privacy.mask_text(payload["text"])
    channel = payload["channel_id"]
    operator = payload["operator_id"]
    scope = scope_id(source, channel, payload.get("thread"), operator)
    source_id = f"{scope}:{source}:{message_id}" if message_id else ""
    with bus.transaction(scope) as tx:
        if tx.received(source_id):
            return None
        batch.heard(tx, payload)
        voice = payload.get("voice")
        if voice:
            if not rooms.valid(tx, voice, operator, channel):
                return None
            voice = payload["voice"] = {k: v for k, v in voice.items() if k != "listener"}
        payload["arrived"] = time.time()
        payload[lesson_access.COMPANY] = lesson_access.company()
        asked = jobs.take_question(tx, {"conversation_id": scope, "operator_id": operator}, payload)
        if asked and not voice:  # Account changes take a typed yes. We can't tell how much of a call was heard.
            payload["answering"] = asked
        key = f"practice:{voice['session']}:{operator}" if voice else f"practice:text:{scope}"
        current = tx.get(key)
        training, mode = conversation_mode(text, bool(current), operator_place=True)
        if training or current:
            task_type = "practice"
            speaker = called[0] if called else payload.get("speaker") or room.lead
            practice = current or {"id": str(uuid.uuid4()), "agent": speaker}
            called = [practice["agent"]]
            payload.pop("chain_full", None)
            payload.update(practice_id=practice["id"], called=called)
            if mode != "training":
                tx.put(key, practice if training else None)
                payload["direct_reply"] = "Training mode is on." if training else "Training mode is off."
        rows = [r for r in tx.conversation(scope) if r["payload"].get("practice_id") == payload.get("practice_id")]
        home = room.members
        if task_type == "operator_message" and not voice and (guests := _guests(rows, room)):
            room = replace(room, members=home + guests)
            called = payload["called"] = named_members(room, quotes.own_words(text) or text)
        in_force = _rules(tx, scope, text, rows, practice=bool(payload.get("practice_id")))
        payload.update(standing=in_force(text), account=account_id())
        opened = [r for r in rows if r["status"] in bus.OPEN]
        _hold_unstarted(tx, opened, asks.holds_back(text, (jobs._DIRECT | jobs._ESTIMATES).values()))
        history = [r for r in rows if r["status"] == "done"]
        relevant = [r for r in rows if r["task_type"] == "operator_message" and r["target_agent"] in room.members]
        recent = max(relevant, key=lambda r: bus.timestamp(r["created_at"]), default=None)
        target = called[0] if called else payload.get("speaker") or room.lead
        # What the message asks for. When a quote only shows which question they mean, their own words say the rest:
        # "Create the Alpha tag?" quoted above a yes isn't a new request to create one.
        said = quotes.own_words(text)
        if (said == text.strip() or voice or task_type != "operator_message"
                or not jobs.about_waiting(tx, {"conversation_id": scope, "operator_id": operator}, text, asked)):
            said = text
        line = words(said, target)
        active = [r for r in opened if r["payload"].get("assignment") and r["target_agent"] in room.members
                  and r["status"] != "sending" and not (r.get("result") or {}).get("sent")]
        ref = str(payload.get("reply_ref") or "")
        settled = None
        if task_type == "operator_message" and (settled := late_limits.answer(tx, scope, opened, room.members, text, ref)):
            reply, fresh = settled
            if fresh:
                text = said = payload["text"] = fresh
                line = words(text, target)
                payload[lookups.FIELD] = True
            else:
                payload["direct_reply"] = reply
        if (not settled and recent and recent["status"] == "done" and recent["payload"].get("clarify")
                and (not (called or voice) or target == recent["target_agent"]) and "?" not in text
                and not _ACTION.search(text) and not _CORRECT.search(line)):
            choices = [r for r in active if str(r["id"]) in recent["payload"]["clarify"]]
            chosen = _resolve(choices, line, ref)
            if chosen:
                # "Wake County" answers our own clarification. Apply the held request only there.
                ref = chosen["payload"]["first_message_id"]
                target = chosen["target_agent"]
                text = said = payload["text"] = recent["payload"]["text"]
                line = words(text, target)
                payload["standing"] = in_force(text)
        mine = objectives.own_words(said)
        add = _adds_helper(line if mine == said else words(mine, target))
        feedback = bool(active and _FEEDBACK.search(line) and not re.search(r"\b(?:search|pull|run|rank|retrieve)\b", line)
                        and not objectives.consulted(said, target))
        replay, rerun = bool(_REPLAY.fullmatch(line)), bool(_AGAIN.fullmatch(line))
        status = not replay and bool(_WINDOW.fullmatch(line) or _STATUS.fullmatch(line)
                                     or active and _PROGRESS.search(_folded(line)))
        own = line if mine == said else words(mine, target)
        correction = not (feedback or status) and bool(_CORRECT.search(own) or own.endswith(" instead"))
        question = bool(_QUESTION.search(line) or said.endswith("?") or status)
        goal = objectives.contract(said)
        action = (bool(_ACTION.search(said)) or neighborhood_search(said) or bool(goal["required_data"])) and not (
            _DISCUSS.search(said) or status or feedback or objectives.held(said)
        )
        # Telling one agent to consult teammates is work for that agent, however the question is worded.
        consults = len(called) < 2 and not (status or feedback) and bool(objectives.consulted(said, target))
        action = action or consults
        # A guest keeps the thread they were handed. New work in the channel is still its owner's.
        visiting = bool(recent and recent["target_agent"] not in home)
        if not called and not payload.get("speaker") and recent and (
                not action or correction or not visiting and (add or question)):
            target = recent["target_agent"]
        if (task_type == "operator_message" and not called and not payload.get("speaker") and recent
                and recent["target_agent"] != target and _APPROVES.search(said) and len(line.split()) <= 15
                and recent["target_agent"] in jobs.awaiting_yes(
                    tx, {"conversation_id": scope, "operator_id": operator})):
            target = recent["target_agent"]
        if (task_type == "operator_message" and asked and not called and not payload.get("speaker")
                and asked["agent"] in room.members and _APPROVES.search(said) and len(line.split()) <= 15):
            target = asked["agent"]  # A yes goes to whoever asked, even when they reply to an older message.
        if (replay or rerun) and not called and not payload.get("speaker"):
            last = next((r for r in history if r["target_agent"] in room.members
                         and (replay or r["payload"].get("assignment"))), None)
            if last:
                target = last["target_agent"]
        if not called and (add or status or feedback or _NEEDS_RESULT.fullmatch(line)) and len(active) == 1 and not voice:
            target = active[0]["target_agent"]
        picker = _pending_picker(history, target) if task_type == "operator_message" else None
        if picker and origin.elsewhere(picker, payload):
            picker = None
        selection = _pick_search(picker, line) if picker else None
        if selection:
            payload.update(map_selection=selection, original=picker["payload"]["text"])
            lookups.stamp(payload, picker["payload"])
            _take_up(payload, picker, text)
            action, correction = True, False
        possible = [r for r in active if r["target_agent"] == target]
        assignment = possible[0] if len(possible) == 1 else _resolve(possible, line, ref)
        needs_result = not status and bool(_NEEDS_RESULT.fullmatch(_folded(line)))
        fingerprint = intent(text, target)

        def record(row):
            if source_id:
                tx.event(row["id"], row["target_agent"], "received", {"source_id": source_id})
            return row

        if task_type != "operator_message":
            assignment = None
            possible = []
            replay = rerun = correction = add = needs_result = status = False
        limited = task_type == "operator_message" and not settled and lookups.limits(text)
        if not rerun and not replay and not settled:
            for row in _unanswered(tx, scope, voice, opened, history, payload.get("practice_id")):
                if row["target_agent"] != target or fingerprint not in row["payload"].get("intents", []):
                    continue
                if payload.get("answering"):
                    continue  # The same words, but this time they answer a question we've posted.
                if limited and row["payload"].get("direct_reply") and any(
                        r["payload"].get("assignment") and not lookups.off(r["payload"]) for r in active):
                    continue  # The same limit, for work asked for since.
                if (assignment and (row["payload"].get("assignment_ref") or add or needs_result)
                        and str(row["thread_id"]) != str(assignment["thread_id"])):
                    continue
                if batch.newly_answers(tx, payload, row["payload"]):
                    continue
                if row["status"] in bus.OPEN and bool(voice) != bool(row["payload"].get("voice")):
                    _link_replies(row["payload"], payload)
                    tx.save(row)
                tx.event(row["id"], target, "repeat", {})
                record(row)
                return None
        if voice:
            rooms.interrupt(tx, voice, scope)

        # The answer to a missing input is often just "Florida" or a board title.
        # Only the immediately preceding, addressed question can bind a bare answer.
        continuation = None
        if (task_type == "operator_message" and history
                and reading.reuses_saved(said, history[0]["payload"].get("text") or "")
                and history[0]["target_agent"] == target and not origin.elsewhere(history[0], payload)
                and not origin.elsewhere(history[0], {"operator_id": operator})):
            previous = history[0]
            continuation = previous["thread_id"]
            payload.update(reuse_saved=True, resume=True, reuse_from=str(previous["id"]),
                           original=previous["payload"].get("text") or "")
            lesson_access.keep(payload, previous["payload"])
            action = True
        if (task_type == "operator_message" and history and not (possible or question or action or add or replay or rerun)
                and history[0]["target_agent"] == target and (not ref or ref in {
                    history[0]["payload"].get("first_message_id"), (history[0]["result"] or {}).get("last_post")
                })):
            previous = history[0]
            prior_goal = previous["payload"].get("objective") or {}
            resumed = objectives.answer_input(prior_goal, text)
            if origin.elsewhere(previous, payload):
                resumed = None  # An offer made under another connection can't be taken up.
            if resumed and not _unsafe(tx, previous):
                continuation = previous["thread_id"]
                goal, action = resumed, True
                keep = datasets.ZIP_SETS if prior_goal["awaiting"] == "board" else {"board"}
                if prior_goal["awaiting"] == "record":
                    keep, correction = set(datasets.SOURCES), False
                    payload["redo"] = prior_goal["offer"]["outcome"]
                payload.update(clarification_of=str(previous["id"]), original=prior_goal["objective"],
                               correction=True, resume=True, carry_sources=sorted(keep))
                _take_up(payload, previous, text)
                if previous["payload"].get("feedback"):
                    payload["feedback"] = list(previous["payload"]["feedback"])
                lookups.stamp(payload, previous["payload"])

        # A consultation in progress takes a plain "never mind", and a change of who's asked.
        earlier = operator_words(assignment["payload"]) if assignment else ""
        advising = bool(assignment and (objectives.advice_only(earlier) or lookups.off(assignment["payload"])
                                        and objectives.consulted(earlier)))
        called_off = advising and not consults and objectives.calls_off(said)
        if advising and not called_off and not (status or feedback or replay or rerun) and objectives.repicks(said):
            correction, add = True, False
        elif (assignment and not called_off and not (status or feedback or replay or rerun)
              and objectives.consulted(earlier) and objectives.repicks(said) and not _unsafe(tx, assignment)):
            correction, add = True, False
        cancels = bool(_CANCEL_TASK.search(own) or called_off)
        answered = settled[0] if settled and not settled[1] else ""
        if limited:
            follows = assignment if (correction or add or needs_result or feedback or rerun) else None
            late = late_limits.intake(tx, scope, opened, history, room.members, text, ref=ref, called=called,
                                      follows=follows, cancels=cancels and not add)
            if late and late["reply"]:
                answered = late["reply"]
                if len(late["rows"]) == 1 and not called and not voice and late["rows"][0]["target_agent"] in room.members:
                    target = late["rows"][0]["target_agent"]
            elif late and late.get("attached"):
                # "Actually, make it March and no lookups" still corrects the work it limited, when that's safe.
                if not (late["more"] and correction and len(own.split()) >= 2 and not _unsafe(tx, assignment)):
                    answered = late["done"]
        if answered:
            correction = add = action = rerun = replay = feedback = status = needs_result = cancels = False
            payload["direct_reply"] = answered
            possible, assignment = [], None
        if task_type == "operator_message" and cancels and not action and not add:
            for row in possible:
                _cancel(tx, row)
            long_jobs = batch.cancel(tx, agent=target, channel=channel)
            # Waits on the queue lock, so a drain that was moving an item to the bus has finished.
            deferred = rate_queue.cancel(tx, conversation_id=scope, agent=target)
            stopped = {str(r["id"]) for r in possible}
            retries = [r for r in tx.conversation(scope)
                       if r.get("source") == "rate_queue" and r["status"] in bus.OPEN and r["status"] != "sending"
                       and not (r.get("result") or {}).get("sent") and r["target_agent"] == target
                       and r["payload"].get("practice_id") == payload.get("practice_id") and str(r["id"]) not in stopped]
            for row in retries:
                _cancel(tx, row)
            withdrawn = jobs.withdraw_previews({"conversation_id": scope, "operator_id": operator,
                                                "channel_id": channel}, tx=tx)
            payload["direct_reply"] = (
                "Stopped and cleared. Ready for the next thing."
                if possible or long_jobs or deferred or retries or withdrawn
                else "Nothing is running or queued. Ready for the next thing."
            )
            possible = []
            assignment = None
        if not assignment and len(possible) > 1 and (needs_result or correction or add or status):
            payload["direct_reply"] = "Which assignment do you mean? Give me the address or market."
            payload["clarify"] = [str(r["id"]) for r in possible]
        elif assignment and feedback:
            payload["feedback_only"] = True
            assignment["payload"].setdefault("feedback", []).append(text)
            tx.save(assignment)
        elif assignment and correction:
            if _unsafe(tx, assignment) or len(line.split()) < 2:
                payload["direct_reply"] = "Which input should I change? I won't repeat a charge or a write."
            elif (assignment["payload"].get("objective") or {}).get("required_data"):
                _revise(tx, assignment, payload, fingerprint)
                return record(assignment)
            elif relayed(assignment["payload"]) and not _take_up(payload, assignment, text):
                _cancel(tx, assignment)
                payload["direct_reply"] = origin.withheld()["error"]
            else:
                _cancel(tx, assignment)
                previous = assignment["payload"]
                lookups.stamp(payload, previous)
                payload["original"] = quotes.joined(previous.get("original", ""), _request(previous)).strip()
                payload["correction"] = True
                action = True
        elif assignment and (add or needs_result or reading.continues(said, assignment["payload"].get("text") or "")):
            _extend(tx, assignment, payload, fingerprint, question=needs_result)
            return record(assignment)
        elif status and (assignment or picker):
            # A question about a pull uses its inputs. It is never a second pull.
            payload["status_only"] = True
        elif replay:
            last = next((r for r in history if r["target_agent"] == target and r.get("result")), None)
            result = (last or {}).get("result") or {}
            payload["direct_reply"] = result.get("reply") or result.get("text") or "Which answer should I repeat?"
            if last and origin.elsewhere(last, payload):
                payload["direct_reply"] = origin.withheld()["error"]
            else:
                if last and (owner := origin.inherited([last])):
                    payload["seal"] = owner  # A repeat keeps the owner of what it repeats.
                if last:
                    lesson_access.keep(payload, last["payload"])
            if last and last["payload"].get("feedback"):
                payload["feedback"] = list(last["payload"]["feedback"])
        elif rerun:
            prior = next((r for r in history if r["target_agent"] == target and r["payload"].get("assignment")), assignment)
            if prior and not _unsafe(tx, prior) and (relayed(prior["payload"]) or prior["payload"].get("map_selection")) \
                    and not _take_up(payload, prior):
                payload["direct_reply"] = origin.withheld()["error"]
            elif prior and not _unsafe(tx, prior):
                previous = prior["payload"]
                payload["text"] = _request(previous)
                if previous.get("correction"):
                    payload.update(original=previous["original"], correction=True)
                if previous.get("map_selection"):
                    payload.update(original=previous["original"], map_selection=previous["map_selection"])
                payload["rerun"] = True
                lookups.stamp(payload, previous)
                action = True
            else:
                payload["direct_reply"] = "What should I run again? I need a fresh approval for any charge or write."
        elif (room.kind == "team" and len(called) != 1 and not payload.get("voice") and task_type == "operator_message"
              and not answered):
            if not action and not add and (not recent or _DISCUSS.search(text) or len(called) > 1):
                task_type = "team_chat"
                payload["present"] = called or list(room.members)

        if task_type != "operator_message":
            target = payload.get("chain_full", [target])[0]
        owner_work = task_type == "operator_message" and (action or add) and not payload.get("direct_reply")
        if not question and not owner_work and not feedback and not replay and not rerun and delay and not called and opened:
            last = opened[0]
            if (last["status"] == "pending" and last["target_agent"] == target
                    and last["task_type"] == task_type == "operator_message" and not last["payload"].get("resume")
                    and not bus.is_available(last["available_at"]) and not payload.get("direct_reply")
                    and not last["payload"].get(lookups.HOLD) and not settled
                    and not payload.get("answering")  # An answer is its own turn, and so is a message that isn't part of it.
                    and not (last["payload"].get("answering") and (
                        ref or jobs.sent_before(message_id, last["payload"].get("first_message_id"))))):
                _join(last["payload"], payload)
                lookups.stamp(last["payload"], payload)
                if last["payload"].get("assignment"):
                    last["payload"]["objective"] = objectives.contract(last["payload"]["text"])
                last["payload"]["intents"].append(fingerprint)
                _link_replies(last["payload"], payload)
                last["available_at"] = bus._now(delay)
                tx.save(last)
                return record(last)

        payload.update(intents=[fingerprint], assignment=bool(owner_work), owner=target,
                       safe_retry=task_type == "operator_message", origin=source)
        if target not in home:
            payload["guest_of"] = home[0]
        if task_type == "operator_message":
            lookups.stamp(payload)
        if owner_work:
            if not continuation and (payload.get("original") or payload["text"] != text):
                goal = objectives.contract(quotes.joined(payload.get("original", ""), payload["text"]).strip())
            payload["objective"] = goal
        if question and not correction and not add and not rerun:
            payload["question"] = True
        thread_id = assignment["thread_id"] if assignment and not rerun and (not owner_work or correction) else continuation
        if picker and (selection or (status and not possible)):
            thread_id = picker["thread_id"]
        if thread_id:
            payload["assignment_ref"] = str(thread_id)
        task = tx.insert(
            target, task_type, payload, source,
            conversation_id=scope, thread_id=thread_id, slack_channel=channel, slack_thread=reply_to,
            priority=bus.LIVE if task_type != "team_chat" else bus.WORK, delay=delay,
        )
        return record(task)


def _progress(tx, row):
    for child in dependencies(tx, row):
        data = child["payload"]
        item = {"agent": child["target_agent"], "request": data.get("text"), "status": child["status"],
                "tool": data.get("tool") or child["task_type"], "inputs": data.get("args") or data.get("inputs")}
        result = child.get("result") or {}
        proof = result.get("evidence") or {}
        if origin.elsewhere(child, row["payload"]):
            yield {"agent": child["target_agent"], "status": child["status"], "gap": origin.withheld()["error"]}
            continue
        if child["status"] == "done" and proof.get("ok"):
            item["verified"] = objectives.compact(proof.get("facts"))
        elif child.get("error") or proof.get("error"):
            item["gap"] = child.get("error") or proof["error"]
        elif child["task_type"] == "read_objective":
            item["work"] = list(_progress(tx, child))
        yield item


def behind(tx, row):
    """The owner of protected work in progress, including what its branches found."""
    if owner := origin.drawn(row) or (row["payload"].get("checkpoint") or {}).get("seal"):
        return owner
    for child in dependencies(tx, row):
        if origin.elsewhere(child, row["payload"]):
            continue
        if owner := origin.drawn(child) or (behind(tx, child) if child["task_type"] == "read_objective" else ""):
            return owner
    return ""


def context(tx, row, *, verified=None, drew_on=None, lessons=None):
    """Only this operator's turns, across the explicitly linked text and voice room.
    `drew_on` collects the owner of any protected information supplied."""
    scope = row.get("conversation_id")
    if not scope or row.get("parent_task_id"):
        return [], []
    history, active = [], []

    def note(owner):
        if owner and drew_on is not None and not drew_on:
            drew_on.append(owner)

    practice = row["task_type"] == "practice"
    kinds = ("practice",) if practice else ("operator_message", "team_chat")
    for other in reversed(tx.conversation(scope)):
        if str(other["id"]) == str(row["id"]) or other["task_type"] not in kinds:
            continue
        data = other["payload"]
        if practice and data.get("practice_id") != row["payload"].get("practice_id"):
            continue
        if other["status"] == "done":
            result = other.get("result") or {}
            if origin.elsewhere(other, row["payload"]) or origin.stopped(other) and relayed(data):
                # Only the operator's own words survive. A handed-off request can quote what was read.
                request = own_words(data)
                if request:
                    history.append({"role": "user", "content": "Operator: " + request})
                continue
            owner = origin.drawn(other) if drew_on is not None else ""
            if lessons is not None:
                lesson_access.merge(lessons, data)
            if verified is not None and not practice and other["target_agent"] == row["target_agent"]:
                same = (not row["payload"].get("assignment_ref")
                        or str(row["thread_id"]) == str(other["thread_id"])
                        or row["payload"].get("reuse_saved")
                        or reading.recalls(row["payload"].get("text")))
                recall = bool(row["payload"].get("reuse_saved") or reading.recalls(row["payload"].get("text")))
                if same and result.get("evidence"):
                    verified.append(objectives.snapshot(other))
                    note(owner)
                # A skill result can sit on the child even when the parent reply has no evidence envelope.
                if same and (recall or result.get("evidence")):
                    for child in tx.children(other["id"]):
                        proof = (child.get("result") or {}).get("evidence") or {}
                        if (child["status"] == "done" and proof.get("ok") and proof.get("facts")
                                and child["task_type"] == "skill_job"
                                and not origin.elsewhere(child, row["payload"])):
                            verified.append({"tool": child["payload"].get("tool"), "facts": proof["facts"],
                                             "as_of": str(child.get("finished_at") or "")})
                            note(origin.drawn(child) or owner)
                            if lessons is not None:
                                lesson_access.merge(lessons, child["payload"])
                    del verified[:-6]
            if (row["payload"].get("status_only") and result.get("neighborhood_pick")
                    and other["thread_id"] == row["thread_id"]):
                active.append({"owner": other["target_agent"], "pending_neighborhood": result["neighborhood_pick"]})
                note(owner)
            if relayed(data):
                note(owner)
            request = "\n".join([data.get("original", ""), _request(data), *data.get("questions", [])]).strip()
            history.append({"role": "user", "content": "Operator: " + request})
            if result.get("posts"):
                note(owner)
                for name, text in result["posts"]:
                    mine = name == row["target_agent"]
                    history.append({"role": "assistant" if mine else "user",
                                    "content": text[:2200] if mine else f"{name} (teammate): {text[:2200]}"})
                continue
            spoken = result.get("spoken")
            body = result.get("reply") or result.get("text", "")
            if spoken is not None and result.get("unfinished"):
                body = f"Delivered aloud: {spoken}\nInterrupted before: {result['unfinished']}"
            if body:
                note(owner)
                mine = other["target_agent"] == row["target_agent"]
                history.append({"role": "assistant" if mine else "user",
                                "content": body[:2200] if mine else f"{other['target_agent']} (teammate): {body[:2200]}"})
        elif other["status"] in bus.OPEN and data.get("assignment") and (
            not row["payload"].get("assignment_ref") or str(other["thread_id"]) == row["payload"]["assignment_ref"]
        ):
            if origin.elsewhere(other, row["payload"]):
                continue
            running = list(_progress(tx, other))
            if lessons is not None:
                lesson_access.merge(lessons, data, *(c["payload"] for c in dependencies(tx, other)
                                                     if not origin.elsewhere(c, row["payload"])))
            if drew_on is not None and not drew_on:
                note(behind(tx, other))
            active.append({"owner": other["target_agent"], "request": data["text"], "work": running,
                           "objective": data.get("objective"),
                           "original": data.get("original"),
                           "additional_requests": data.get("additions", [])})
    return history, active
