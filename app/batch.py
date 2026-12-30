"""Long work in short, resumable steps, for any agent and any activity.

  plan_batch   counts the items for free, then quotes steps, usage and time. Nothing runs.
  start_batch  after the operator approves in a later message, queues the first step.
  batch_chunk  one background task per step: does its slice, saves it, queues the next.
  finish       the last step posts one file with every row, and what failed or stopped.

An Activity says how to count its items, list one slice of them, and do one item. The engine
sizes each step from the shared timing ledger and the activity's rate capacity, so no step comes
near the worker time limit and no model context ever holds the whole job.

The app writes the question that asks for a yes, from the saved plan. Only that question, posted whole,
can be answered. A plain yes has to be the next thing the operator says after it. The approval covers the
exact ids the plan listed, whatever its size, and one message approves one plan. Each id is claimed before
it runs, so a step that is replayed or delivered twice never does an item a second time.
"""
from __future__ import annotations

import contextlib
import contextvars
import csv
import hashlib
import io
import json
import math
import os
import re
import sys
import time
import uuid
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import bus, quotes, state, timings

# Each step aims to finish in this many seconds, far under the 15-minute worker limit.
CHUNK_SECONDS = max(30, int(os.environ.get("BATCH_CHUNK_SECONDS", "240")))
# Items worked at once inside one step.
WORKERS = min(8, max(1, int(os.environ.get("BATCH_WORKERS", "2"))))
MAX_ITEMS = max(1, int(os.environ.get("BATCH_MAX_ITEMS", "20000")))
# Every plan saves the exact ids it covers. Above this size they're saved in blocks, and each step
# also rechecks that the source still lists the same items before it runs.
FREEZE_ITEMS = max(0, int(os.environ.get("BATCH_FREEZE_ITEMS", "1000")))
BLOCK = 1000
# Listing the ids happens while the operator waits. A plan covers what fits in this many seconds.
LIST_SECONDS = max(10, int(os.environ.get("BATCH_LIST_SECONDS", "90")))
LIST_PAGE = 100
# How long one worker holds a step without claiming another item before a second may take it over.
LEASE_SECONDS = 300
FLUSH_ITEMS = 10
HEAD = 25
PLAN_TTL = 6 * 3600
MILESTONES = (0.25, 0.5, 0.75)
INDEX = "batch:index"
PLANS = "batch:plans"  # large plans still waiting for an answer, so their saved lists get cleaned up
KEEP = 50
CELL = 300
SCOPE_CHARS = 300
TOOL_NAMES = frozenset({"plan_batch", "start_batch", "batch_status"})

# An approval is read as a list of parts, and every word of the message has to belong to one. Anything
# left over ("yes, just the first ten", "run it by the team") means it isn't consent to this plan.
_VERB = r"(?:approve|confirm|run|start|do|launch|begin|kick off|go ahead with|proceed with|go with)"
_WHOLE = (r"(?:(?:the|this|that|your|my)(?: (?:whole|entire|full))? (?:plan|job|batch|thing)|"
          r"(?:the )?whole thing|all of (?:it|them|those)|it|this|that)")
# In each list the longer wording comes first: the first one that fits is taken.
_CONSENT = (
    rf"(?:i |let's )?{_VERB} {_WHOLE}|i approve you (?:doing|running|starting) (?:it|this|that)|"
    rf"i approve(?: of {_WHOLE})?|"
    r"yes|yep|yup|yeah|yea|sure(?: thing)?|absolutely|definitely|of course|ok(?:ay)?|alright|all right|"
    r"(?:it's |that's |you're |plan |all )?approved|confirmed?|approve|proceed|start|"
    r"go ahead|go for it|send it|let's (?:go|do (?:it|this|that))|"
    r"(?:sounds|looks) (?:good|great)(?: to me)?|(?:that )?works for me|that works|(?:fine|good) (?:by|with) me|"
    r"you have my (?:ok|approval|go ahead)"
)
_FINE = r"(?:is|are|looks?|sounds?) (?:fine|good|great|ok(?:ay)?)(?: (?:by|with|to) me)?"
_FILLER = (
    r"please|thanks(?: a lot| so much)?|thank you(?: so much)?|great|perfect|cool|awesome|nice|uh+|um+|er+|ah+|oh|well|hey|hi|"
    r"right|(?:right )?now|right away|today|for me|to me|then|and|so|just|you can|you may|feel free to|"
    r"no problem|no worries|not a problem|no changes|"
    rf"(?:the |that )?(?:cost|price|usage|time|timing|count)(?: and (?:the )?(?:cost|price|usage|time|timing|count))? {_FINE}|"
    rf"(?:about )?\d+(?:\.\d+)? ?(?:min(?:ute)?s?|h(?:ou)?rs?|sec(?:ond)?s?) {_FINE}|"
    r"(?:ping|tell|message|text|notify) me (?:here )?(?:when|once) (?:it's|it is|you're|that's) (?:all )?(?:done|finished|ready)|"
    r"let me know (?:when|once) (?:it's|it is|you're|that's) (?:all )?(?:done|finished|ready)"
)
# Punctuation and a plain thumbs-up between the parts. A quote mark, "/" or "👎" is none of these.
_GAP = re.compile("[\\s.,!;:*_()\u2026\u2013\u2014\ufe0f\U0001f3fb-\U0001f3ff👍👌✅🙏🙂🚀💯🎉-]*")
# Any of these wins over a yes or a matching code: a no, a stop, a change, a condition or a doubt.
_REFUSE = re.compile(
    r"\b(?:no|nope|nah|not|none|never|nothing|zero|\w+n't|dont|cant|cannot|wont|shouldnt|cancel\w*|abort\w*|stop\w*|halt|"
    r"hold|wait|pause|quit|scrap|forget|skip|drop|undo|reject\w*|declin\w+|refus\w+|"
    r"chang\w+|change|different|instead|rather|smaller|bigger|larger|fewer|less|reduce|lower|half|only|"
    r"but|except|unless|if|until|later|tomorrow|tonight|maybe|perhaps|unsure|hmm+|"
    r"let me|by me|past me|what|how|why|which|explain)\b|\?")
_CANCEL = re.compile(r"\b(?:cancel|abort|scrap|forget|reject|decline|never mind|nevermind)\b")
# Reads like a no but isn't one.
_HARMLESS = re.compile(r"\b(?:no (?:problem|worries|changes)|not a problem|feel free|"
                       r"let me know (?:when|once) (?:it's|it is|you're|that's) (?:all )?(?:done|finished|ready))\b")
_QUOTED = re.compile(r"\"[^\"]*\"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']+'(?!\w)")
_DURATION = re.compile(r"\b\d+(?:\.\d+)? ?(?:min(?:ute)?s?|h(?:ou)?rs?|sec(?:ond)?s?)\b")


class StopBatch(RuntimeError):
    """The activity cannot go on (out of usage, access refused). Finished items are kept."""


class Pause(RuntimeError):
    """A shared limit is full. The step picks up again after `seconds`."""

    def __init__(self, seconds: float, reason: str):
        super().__init__(reason)
        self.seconds = max(5.0, float(seconds))


@dataclass(frozen=True)
class Activity:
    name: str                                   # ledger name, e.g. "datasift:map-detail"
    label: str                                  # operator words, e.g. "property details"
    skill: str                                  # the installed skill that grants it
    help: str                                   # args the agent passes, for the tool description
    count: Callable[[dict], int]                # free: how many items the args select
    collect: Callable[[dict, int, int], list]   # free: item ids in [offset, offset + limit)
    run_item: Callable[[Any], dict]             # one item's row; may raise StopBatch or Pause
    collect_name: str = ""                      # ledger name of one collect call
    page_size: int = 0                          # items per collect call
    usage_per_item: int = 0                     # metered units per item, at most
    usage_unit: str = ""
    # (items per minute, items left this hour, items per hour) for background work
    capacity: Callable[[], tuple[float, int, int]] | None = None
    context: Callable[[], Any] | None = None    # wraps each item, e.g. the background rate share
    note: Callable[[int], str] | None = None    # what the operator should know before approving
    # free: (metered units left on the account or None if unknown, auto-use on)
    allowance: Callable[[], tuple[int | None, bool]] | None = None


ACTIVITIES: dict[str, Activity] = {}


def register(activity: Activity) -> Activity:
    ACTIVITIES[activity.name] = activity
    return activity


def available(skills: set[str]) -> list[Activity]:
    return [a for a in ACTIVITIES.values() if a.skill in skills]


def _log(msg: str) -> None:
    print(f"[batch] {msg}", file=sys.stderr, flush=True)


def _key(batch_id: str) -> str:
    return f"batch:{batch_id}"


def _turn(payload: dict) -> str:
    return str(payload.get("first_message_id") or payload.get("asked_at") or "")


# ── sizing ────────────────────────────────────────────────────────────────────

def plan(activity: Activity, total: int) -> dict:
    """Steps, workers, usage and time for `total` items, from measured speed and capacity."""
    total = max(0, int(total))
    per_minute, room, per_hour = activity.capacity() if activity.capacity else (math.inf, total, 0)
    rate = min(WORKERS * 60 / max(0.01, timings.per_item(activity.name)), per_minute)
    observed = timings.measured(f"batch:{activity.name}")
    if observed:
        rate = min(60 / max(0.01, float(observed["per_item"])), per_minute)
    rate = max(rate, 0.01)
    seconds = total * 60 / rate
    if activity.page_size:
        pages = math.ceil(total / activity.page_size)
        seconds += pages * timings.per_item(activity.collect_name or f"collect:{activity.name}")
    if per_hour and total > max(0, room):
        # What fits this hour runs now; the rest waits for the rolling hour to free up.
        seconds = max(seconds, (total - max(0, room)) / per_hour * 3600 + max(0, room) * 60 / rate)
    size = max(1, min(total or 1, int(CHUNK_SECONDS * rate / 60)))
    return {
        "activity": activity.name, "label": activity.label, "total": total,
        "chunk_size": size, "chunks": max(1, math.ceil(total / size)), "workers": WORKERS,
        "usage": total * activity.usage_per_item, "usage_unit": activity.usage_unit,
        "seconds": round(seconds), "eta": timings.describe(seconds),
        "per_minute": round(rate, 1),
    }


def _code(plan_id: str, activity: str, args: dict, total: int) -> str:
    raw = f"{plan_id}|{activity}|{json.dumps(args, sort_keys=True, default=str)}|{total}"
    return f"{int(hashlib.sha256(raw.encode()).hexdigest(), 16) % 1_000_000:06d}"


def _clock() -> float:
    return time.monotonic()


def _digest(ids: list) -> str:
    return hashlib.sha256(json.dumps([str(i) for i in ids]).encode()).hexdigest()[:20]


def _signature(activity: Activity, args: dict, found: int, head: int) -> str:
    """Free check that the source still selects the same items: the count and the first `head` ids.

    `head` is saved with the plan, so every check reads the same slice the plan was made from."""
    return f"{found}:{_digest(_list(activity, args, head))}"


def _list(activity: Activity, args: dict, total: int) -> list[str]:
    """The first `total` ids in list order, or as many as LIST_SECONDS allows. May hold repeats."""
    ids: list[str] = []
    started = _clock()
    while len(ids) < total:
        size = min(max(activity.page_size, LIST_PAGE), total - len(ids))
        page = [str(i) for i in activity.collect(args, len(ids), size)]
        ids.extend(page)
        if len(page) < size or _clock() - started > LIST_SECONDS:
            break
    return ids


def _block_key(plan_id: str, n: int) -> str:
    return f"batch:plan:{plan_id}:ids:{n}"


def _save_blocks(plan_id: str, ids: list[str]) -> list[str]:
    """The approved ids, in order, in pieces small enough to read one step at a time."""
    blocks = [ids[i:i + BLOCK] for i in range(0, len(ids), BLOCK)]
    for n, block in enumerate(blocks):
        state.put(_block_key(plan_id, n), block)
    return [_digest(block) for block in blocks]


def _drop_blocks(plan_id: str, count: int) -> None:
    for n in range(count):
        state.put(_block_key(plan_id, n), None)


def _sweep_plans(keep: str = "", count: int = 0) -> None:
    """Forget the saved lists of large plans nobody started in time."""
    now = time.time()
    dead: list = []

    def decide(old):
        rows = [r for r in old or [] if isinstance(r, list) and len(r) == 3]
        dead.extend(r for r in rows if now - r[1] > PLAN_TTL)
        live = [r for r in rows if now - r[1] <= PLAN_TTL]
        return live + ([[keep, now, count]] if keep else []), None

    state.update(PLANS, decide)
    for plan_id, _, blocks in dead:
        if (state.get(_key(plan_id)) or {}).get("status") != "running":
            _drop_blocks(plan_id, blocks)


def _approved_ids(record: dict, offset: int, size: int) -> list[str] | None:
    """One step's ids from the approved list. None when the saved list is missing or altered."""
    if record.get("selection") is not None:
        return list(record["selection"][offset:offset + size])
    blocks, out = record.get("blocks") or [], []
    for n in range(offset // BLOCK, math.ceil((offset + size) / BLOCK)):
        block = state.get(_block_key(record["id"], n))
        if n >= len(blocks) or not isinstance(block, list) or _digest(block) != blocks[n]:
            return None
        out.extend(block[max(0, offset - n * BLOCK):max(0, offset + size - n * BLOCK)])
    return out if len(out) == size else None


def _origin(payload: dict) -> dict:
    return {"channel": str(payload.get("channel_id") or ""), "thread": payload.get("thread"),
            "operator_id": payload.get("operator_id"), "conversation_id": str(payload.get("conversation_id") or "")}


def _plan_key(plan_id: str) -> str:
    return f"batch:plan:{plan_id}"


def _place_key(payload: dict) -> str:
    """One operator in one room or thread. Every employee's plans there wait on the same person's answer."""
    here = _origin(payload)
    return "batch:place:" + json.dumps([here["operator_id"], here["channel"], here["thread"] or None], default=str)


def _place(old: Any) -> dict:
    """The place's plans waiting for an answer, which plan each message already started or has to be asked about
    again, what was posted to ask about each plan, and the latest messages there as [id, whether that's only the latest one we knew of]."""
    old, now = old if isinstance(old, dict) else {}, time.time()
    recent = {name: {turn: r for turn, r in (old.get(name) or {}).items() if now - r[1] <= 2 * PLAN_TTL}
              for name in ("replies", "asks")}
    return {"plans": [p for p in old.get("plans") or [] if now - p[1] <= PLAN_TTL][-KEEP:], **recent,
            "said": [s for s in old.get("said") or [] if now - s["at"] <= 2 * PLAN_TTL][-KEEP:],
            "seen": (old.get("seen") or [])[-KEEP:]}


def _room_key(channel: Any) -> str:
    return f"batch:room:{channel}"


def _here_now(payload: dict, read: Callable[[str], Any]) -> dict:
    """The place, with what was posted to its whole room for nobody in particular, like a scheduled report."""
    place, here = _place(read(_place_key(payload))), _origin(payload)
    room = [] if here["thread"] else read(_room_key(here["channel"])) or []
    return {**place, "seen": [*place["seen"], *([message, False] for message in room)]}


def _open_plans(payload: dict, read: Callable[[str], Any]) -> list[dict]:
    """Every plan this operator could still approve here."""
    plans = [read(_plan_key(plan_id)) for plan_id, _ in _place(read(_place_key(payload)))["plans"]]
    return [p for p in plans if isinstance(p, dict) and p["status"] == "proposed" and p.get("confirm")
            and time.time() - p["created"] <= PLAN_TTL and not _origin_problem(p, payload)]


def _find(plan_id: str, payload: dict) -> str:
    """A plan's id, from its id or its code. On a later turn the code is the only one of the two in the chat."""
    return next((p["id"] for p in _open_plans(payload, state.get) if p["code"] == str(plan_id)), str(plan_id))


# ── the question ─────────────────────────────────────────────────────────────

def _scope(args: dict) -> str:
    """The search in plain words: "county: Citrus, absentee owner: yes"."""
    query = args.get("query", args)
    if isinstance(query, str):
        with contextlib.suppress(ValueError):
            query = json.loads(query)
    parts = []
    for name, value in flatten(query, "").items() if isinstance(query, dict) else [("search", query)]:
        name = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name.removeprefix("filters.")).replace(".", " ").replace("_", " ").lower()
        if value not in (None, ""):
            parts.append(f"{name}: {'yes' if value is True else 'no' if value is False else value}")
    kept = parts[:]
    while len(kept) > 1 and len(", ".join(kept)) > SCOPE_CHARS:
        kept.pop()
    return ", ".join(kept) + (f", and {len(parts) - len(kept)} more filters" if len(kept) < len(parts) else "")


def _question(saved: dict) -> str:
    """The one question a yes can answer. The agent ends its reply with it, word for word."""
    usage = saved["usage"]
    cost = f" for up to {usage:,} unit{'' if usage == 1 else 's'} of usage" if usage else ""
    return f"Run {saved['total']:,} {saved['label']}{cost}?"


def _confirmation(saved: dict, several: bool = False) -> str:
    """The question as it's posted: what runs, where, how many, the usage, the time, and what to type.
    With several plans waiting only a code picks one, so that's all it offers."""
    total, found, where = saved["total"], saved["found"], _scope(saved["args"])
    which = f"the first {total:,} of {found:,} matches" if total < found else f"all {total:,} matches" if total > 1 else "the only match"
    how = (f"Another job is waiting too, so a yes alone won't pick one. To start this one ({total:,} {saved['label']}), "
           f"send \"yes, code {saved['code']}\"." if several else f"To start it, type \"yes\" here or send code {saved['code']}.")
    return f"{_question(saved)}\nThat's {which}{f' ({where})' if where else ''}. It takes {saved['eta']}. {how}"


def _asks(text: str, saved: dict) -> str:
    """The plan's confirmation this message ends with, whichever way it says to answer. Empty when it has none."""
    return next((c for c in (saved["confirm"], _confirmation(saved), _confirmation(saved, True)) if text.rstrip().endswith(c)), "")


def settle(tx, row: dict) -> None:
    """Just before an answer is posted, make its confirmation say what will work now. Another plan can be made, started
    or canceled while this one is being written."""
    result, here = row.get("result") or {}, _here(row)
    if result.get("sent") or not here.get("operator_id"):
        return
    plans = _open_plans(here, lambda key: _read(tx, key, lock=False))
    for saved in plans:
        def fix(text, saved=saved):
            old = _asks(text or "", saved)
            return text.rstrip().removesuffix(old) + _confirmation(saved, len(plans) > 1) if old else text

        result.update({k: fix(result[k]) for k in ("text", "reply") if k in result})
        if result.get("posts"):
            result["posts"] = [[name, fix(text)] for name, text in result["posts"]]


def _before(text: str, saved: dict, ending: str) -> str | None:
    """What comes before this ending, when the message asks this and nothing else. None when it doesn't: another
    question, or an offer of a different amount, makes a yes mean something else."""
    text = text.rstrip()
    if not text.endswith(ending):
        return None
    rest = text[:-len(ending)]
    offered = re.findall(rf"(?<![\d.,])(\d[\d,]*) (?:{re.escape(saved['label'])}|units?)\b", rest, re.I)
    if "?" in rest or not {int(n.replace(",", "")) for n in offered} <= {saved["total"], saved["found"], saved["usage"]}:
        return None
    return rest


def ask(payload: dict, text: str) -> str:
    """The agent's reply, with the app's own confirmation when it asks about a plan. An agent asks by ending on the
    plan's question, or by trying to start a plan on a yes that wasn't about it. Any other reply is left as it is,
    so a yes to it starts nothing."""
    if not text or not payload.get("operator_id"):
        return text
    plans = _open_plans(payload, state.get)
    plain = text.rstrip().rstrip("*_`")
    asked = [(p, rest) for p in plans if (rest := _before(plain, p, _question(p))) is not None]
    if len(asked) > 1:  # Two plans with the same count read the same. The one made in this answer is the one it means.
        asked = [(p, rest) for p, rest in asked if p["turn"] == _turn(payload)]
    if len(asked) == 1:
        saved, rest = asked[0]
        return f"{rest.rstrip().rstrip('*_`').rstrip()}\n\n{saved['confirm']}".strip()
    place = _here_now(payload, state.get)
    again = place["asks"].get(_turn(payload))
    # They quoted a question about a long job. The agent didn't try to start one, and their yes still needs the right question.
    if not again and any(not quotes.mismatch(f"> {line}", s["text"]) for line in quotes.cited(payload.get("text")) for s in place["said"]):
        held = [p for p in plans if p["agent"] == payload.get("owner", p["agent"]) and p["turn"] != _turn(payload) and _other_quote(p, payload, place)
                and _decision(payload["text"], p, [s["text"] for s in place["said"]]) == "yes"]
        again = [held[0]["id"]] if len(held) == 1 else None
    saved = next((p for p in plans if again and p["id"] == again[0]), None)
    if saved and _before(f"{plain}\n\n{saved['confirm']}", saved, saved["confirm"]) is not None:
        return f"{text.rstrip()}\n\n{saved['confirm']}"
    return text


def quoting(tx, row: dict) -> bool:
    """This answer is about a plan they could approve, so it has to be posted in writing, even in a call."""
    if not row["payload"].get("operator_id"):
        return False
    text = str((row.get("result") or {}).get("text") or "")
    return any(p.get("task") == str(row["id"]) or _asks(text, p)
               for p in _open_plans(_here(row), lambda key: _read(tx, key, lock=False)))


def _here(row: dict) -> dict:
    return {**row["payload"], "conversation_id": row.get("conversation_id") or ""}


def _note(tx, payload: dict, message: Any) -> None:
    """Keep the order of what's said here while a plan is waiting, so a plain yes only answers the last thing asked."""
    key = _place_key(payload)
    place = _place(_read(tx, key))
    if not payload.get("operator_id") or not place["plans"]:
        return
    known = _order(message)
    if not known and not place["seen"]:
        return  # Nothing has been asked yet.
    # Something said in a call has no place in the channel's order. It came after everything we know of.
    entry = [str(message), False] if known else [max(place["seen"], key=lambda s: _order(s[0]))[0], True]
    tx.put(key, {**place, "seen": [*place["seen"], entry][-KEEP:]})


def heard(tx, payload: dict) -> None:
    """The operator said something here. A plain yes after it isn't about an earlier question."""
    _note(tx, payload, payload.get("first_message_id"))


def posted(tx, row: dict, message: Any) -> None:
    """An answer, or part of one, went up. A job's own progress isn't part of the conversation."""
    if row["task_type"] == "batch_chunk" or not _order(message):
        return
    if row["payload"].get("operator_id"):
        _note(tx, _here(row), message)
    elif row.get("slack_channel") and not row.get("slack_thread"):
        key = _room_key(row["slack_channel"])
        tx.put(key, [*(_read(tx, key) or []), str(message)][-KEEP:])


def delivered(tx, row: dict) -> None:
    """The whole answer is posted. Only now has the operator been asked what it ends with.
    A pending, partial or failed post never gets here."""
    result, here = row.get("result") or {}, _here(row)
    posts = result.get("post_ids")
    if not posts or not here.get("operator_id") or result.get("failed") or result.get("text_only"):
        return
    text = "\n".join(part for _, part in result.get("posts") or [("", result.get("text") or "")])
    place = _place(_read(tx, _place_key(here)))  # Every change to a plan here takes this lock first.
    for saved in _open_plans(here, lambda key: _read(tx, key)):
        asked = _asks(text, saved)
        if asked and saved["agent"] == row["target_agent"] and _before(text, saved, asked) is not None:
            tx.put(_plan_key(saved["id"]), {**saved, "quotes": [*(saved.get("quotes") or []), posts][-KEEP:]})
            place["said"].append({"plan": saved["id"], "total": saved["total"], "text": text, "at": time.time()})
            tx.put(_place_key(here), place)


def _order(message: Any) -> tuple[int, ...]:
    """Where a message comes in its channel: a Discord ID or a Slack timestamp. Empty when it isn't either."""
    parts = str(message or "").split(".")
    return tuple(int(part) for part in parts) if len(parts) < 3 and all(part.isdecimal() for part in parts) else ()


def _sent_after(message: Any, post: Any) -> bool | None:
    """The platform's own order. A reconnect can hand us an old message late, so our clock can't say.
    None when the two can't be compared, like something said in a call."""
    first, second = _order(post), _order(message)
    return first < second if first and len(first) == len(second) else None


def _moved_on(posts: list, message: Any, place: dict, turn: set[str]) -> bool:
    """Something else was said here between this question and their message."""
    asked, answer = _order(posts[-1]), _order(message)
    return any(asked < (at := _order(other)) < answer or late and asked == at < answer
               for other, late in place["seen"] if late or other not in turn)


def _other_quote(saved: dict, payload: dict, place: dict) -> bool:
    """They pasted something above their yes, and it isn't this plan's question, or it reads the same as another plan's.
    Typing this plan's code picks it anyway. So does typing its amount, unless that's the pasted plan's amount too."""
    text = payload.get("text")
    if not quotes.cited(text) or _coded(payload, saved):
        return False
    asked = "\n".join([*(s["text"] for s in place["said"] if s["plan"] == saved["id"]), saved["confirm"], _confirmation(saved)])
    others = [s for s in place["said"] if s["plan"] != saved["id"]]
    # Replying to the question itself settles which of two plans the same words were about.
    replied = any(m.get("reply_ref") for m in [payload, *(payload.get("joined") or [])])

    def generic(line: str) -> bool:
        return not re.search(r"\d", line) and _consents(f"approve {line}", saved)

    if not quotes.mismatch(text, asked, () if replied else [s["text"] for s in others], generic):
        return False
    numbers = {n.replace(",", "") for n in re.findall(r"\d[\d,]*", quotes.own_words(text))}
    pasted = {s["total"] for s in others if not quotes.mismatch(text, s["text"])}
    return str(saved["total"]) not in numbers or saved["total"] in pasted


def _quote_problem(saved: dict, payload: dict, place: dict) -> str:
    """Every message in this turn answers this exact plan's question, sent after all of it was posted. A plain yes answers
    only the last thing said. The plan's code, or a reply to its question, picks it however long ago it was asked."""
    if not saved.get("confirm"):
        return "That plan is from an older version. Size it again with plan_batch. Nothing started."
    posted = saved.get("quotes") or []
    again = "Say so in a line and ask nothing else. The app adds this plan's question to the end of your reply."
    if not posted:
        return f"Not approved: the operator was never asked about this plan. Nothing started. {again}"
    messages = [payload, *(payload.get("joined") or [])]
    turn = {str(m.get("first_message_id") or "") for m in messages}
    coded = _coded(payload, saved)
    for message in messages:
        ref, sent = str(message.get("reply_ref") or ""), message.get("first_message_id")
        about = [posts for posts in posted if ref in posts] if ref else posted
        if not about:
            return f"Not approved: they replied to a different message, not to this plan's question. Nothing started. {again}"
        after = [_sent_after(sent, posts[-1]) for posts in about]
        if not any(after):
            return (f"Not approved: they sent that before this plan's question was fully posted. Nothing started. {again}" if False in after else
                    f"Not approved: there's no telling if that came after the question. Nothing started. They need to type it here. {again}")
        if not ref and not coded and all(_moved_on(posts, sent, place, turn) for posts, ok in zip(about, after, strict=True) if ok):
            return ("Not approved: other messages came after this plan's question, so that yes was about something else. Nothing "
                    f"started. Answer what they said. If they do want this plan: {again[0].lower()}{again[1:]}")
    if _other_quote(saved, payload, place):
        return (f"Not approved: what they quoted isn't this plan's question, or fits another plan too, so that yes can't be moved to "
                f"this one. Nothing started. What's waiting now is {saved['total']:,} {saved['label']}. Tell them that in a line, "
                "without repeating the other amount, and ask nothing else. The app adds this plan's question to the end of your reply.")
    return ""


def _which_problem(saved: dict, payload: dict, read: Callable[[str], Any]) -> str:
    """With several plans waiting from earlier messages, only this one's code picks it."""
    others = [p for p in _open_plans(payload, read) if p["id"] != saved["id"] and p["turn"] != _turn(payload)]
    if not others or _coded(payload, saved):
        return ""
    listed = "; ".join(f"{p['total']:,} {p['label']}, code {p['code']}" for p in [saved, *others])
    return (f"Not approved yet: {len(others) + 1} plans are waiting and that yes could mean any of them. Nothing "
            f"started. Ask which one and wait for its code: {listed}.")


def answered(said: str, payload: dict) -> bool:
    """This message is a yes to a long job, so it can't also approve a change to the account."""
    place = _here_now(payload, state.get)
    return _turn(payload) in place["replies"] or any(
        _decision(said, p, [s["text"] for s in place["said"]]) == "yes" and not _quote_problem(p, payload, place) for p in _open_plans(payload, state.get))


def newly_answers(tx, message: dict, earlier: dict) -> bool:
    """The same words came too early to answer a quote that's waiting, and now they do answer it."""
    def read(key):
        return _read(tx, key, lock=False)

    place = _here_now(message, read)
    return any(p.get("quotes") and not _quote_problem(p, message, place) and _quote_problem(p, earlier, place)
               for p in _open_plans(message, read))


def _withdraw(plan_id: str, agent: str, payload: dict) -> bool:
    """Take back this employee's own unanswered plan because the operator wants a different one."""
    dropped: list[int] = []

    def decide(old):
        if (not isinstance(old, dict) or old.get("status") != "proposed" or old.get("agent") != agent
                or _origin_problem(old, payload)):
            return old, False
        dropped.append(len(old.get("blocks") or []))
        return {**old, "status": "replaced"}, True

    plan_id = _find(plan_id, payload)
    done = state.update(_plan_key(plan_id), decide)
    if done:
        _drop_blocks(plan_id, dropped[-1])
    return done


def propose(agent: str, activity_name: str, args: dict, *, limit: int | None, payload: dict,
            replaces: str = "") -> dict:
    """Count for free and save a plan. Nothing runs or spends here."""
    activity = ACTIVITIES.get(activity_name)
    if activity is None:
        raise ValueError(f"Unknown activity. Pick one of: {sorted(ACTIVITIES)}")
    if not isinstance(args, dict):
        raise ValueError("args must be an object.")
    from . import usage

    # Sizing is free and the plan asks for their yes, so a standing "ask me first" is already being followed.
    here = usage.current()
    if activity.usage_per_item and here["reason"] == usage.MOVED:
        return {"ok": False, "error": f"Not planned: {usage.MOVED}. Ask whether they want it sized on the account that's connected now."}
    if activity.usage_per_item and (here["refused"] and here["reason"] != usage.ASK_FIRST or usage.refuses(payload.get("text") or "")):
        return {"ok": False, "error": "You said not to spend property usage, so no paid job was planned."}
    found = int(activity.count(args))
    wanted = found if not limit else min(found, int(limit))
    total = min(wanted, MAX_ITEMS)
    if total <= 0:
        return {"ok": False, "error": "Nothing matches that. No plan saved."}
    plan_id = uuid.uuid4().hex[:10]
    # The approval covers these exact items, not "whatever the search returns later".
    listed = _list(activity, args, total)
    ids = list(dict.fromkeys(listed))
    if not ids:
        return {"ok": False, "error": "Nothing matches that. No plan saved."}
    cut_short = len(listed) < total and len(listed) >= max(activity.page_size, LIST_PAGE)
    total = len(ids)
    sized = plan(activity, total)
    large = total > FREEZE_ITEMS
    blocks = _save_blocks(plan_id, ids) if large else []
    _sweep_plans(plan_id if large else "", len(blocks))
    code = _code(plan_id, activity.name, {**args, "selection": _digest(ids)}, total)
    # A plan saved whole is compared whole at the start. A large one is compared step by step as it runs.
    head = min(HEAD, len(listed)) if large else len(listed)
    saved = {
        "account": _clients()[1].account_id(), **sized, "id": plan_id, "agent": agent, "args": args, "found": found, "code": code,
        "status": "proposed", "created": time.time(), "turn": _turn(payload), **_origin(payload),
        "task": str(payload.get("task_id") or ""), "quotes": [],  # the posts that asked about it, filled in once they're up
        "selection": None if large else ids, "blocks": blocks,
        # With repeats in the listing, a step's place in the list isn't its place in the source.
        "in_order": len(ids) == len(listed), "head": head,
        "signature": f"{found}:{_digest(listed[:head])}",
        "usage_cap": sized["usage"], "revision": _revision(agent, activity.skill),
    }
    saved["confirm"] = _confirmation(saved)
    state.put(_plan_key(plan_id), saved)

    def add(old):
        place = _place(old)
        return {**place, "plans": [*place["plans"], [plan_id, saved["created"]]][-KEEP:]}, None

    state.update(_place_key(payload), add)
    replaced = bool(replaces) and _withdraw(replaces, agent, payload)
    out = {
        "ok": True, "plan_id": plan_id, "items": total, "matching": found,
        "steps": sized["chunks"], "per_step": sized["chunk_size"], "at_a_time": sized["workers"],
        "time": sized["eta"], "confirm_code": code,
        "question": _question(saved),
        "note": ("Nothing ran or was charged. To ask for their OK, end your reply with exactly this question and nothing "
                 "after it. Ask nothing else, and don't offer another amount. The app adds the search, the time and the "
                 "code under it. Then wait for their answer in a new message."),
    }
    if replaced:
        out["replaced"] = replaces
    if cut_short or wanted > MAX_ITEMS:
        out["capped"] = (f"This plan covers exactly the first {total:,}. That's as many as one plan can list. "
                         "Plan the rest separately with a narrower search, like one ZIP or property type.")
    if sized["usage"]:
        out["usage"] = f"up to {sized['usage']:,} {activity.usage_unit}".strip()
    if activity.note:
        with contextlib.suppress(Exception):
            if extra := activity.note(total):
                out["account"] = extra
    return out


# ── approval and start ───────────────────────────────────────────────────────

def approval_problem(heard: str, plan_id: str, payload: dict) -> str:
    """Empty when the operator's own words in this turn approve this saved plan."""
    plan_id = _find(plan_id, payload)
    saved = state.get(_plan_key(plan_id)) if plan_id else None
    if not isinstance(saved, dict):
        return "No saved plan with that id. Size it with plan_batch first."
    if saved["status"] != "proposed":
        return "That plan already started or was replaced."
    if time.time() - saved["created"] > PLAN_TTL:
        return "That plan is old. Size it again with plan_batch so the count and time are current."
    if problem := _origin_problem(saved, payload):
        return problem
    if saved["turn"] and saved["turn"] == _turn(payload):
        return "The operator has to see the plan before approving it. Show it and wait for their next message."
    place = _here_now(payload, state.get)
    if problem := _reply_problem(place, plan_id, payload):
        return problem
    said = _decision(heard, saved, [s["text"] for s in place["said"]])
    if said == "yes":
        if problem := _quote_problem(saved, payload, place):
            def ask_again(old):
                now = _place(old)
                return {**now, "asks": {**now["asks"], _turn(payload): [plan_id, time.time()]}}, None

            state.update(_place_key(payload), ask_again)
            return problem
        return _which_problem(saved, payload, state.get)
    if said == "cancel":
        state.update(_plan_key(plan_id), lambda p: (
            {**p, "status": "cancelled"} if isinstance(p, dict) and p.get("status") == "proposed" else p, None))
        _drop_blocks(plan_id, len(saved.get("blocks") or []))
        return "Not approved: the operator cancelled this plan. Nothing started."
    if said == "no":
        return ("Not approved: the operator refused, asked something or wants a change. Nothing started. Answer them; "
                "for a different job, size a new plan with plan_batch and pass this plan's id as replaces.")
    return ("Not approved yet: that message isn't a clear yes to the whole plan. Nothing started. Answer what they said. "
            "If they want a different amount, size a new plan with plan_batch and pass this plan's id as replaces. "
            "Either way, wait for their next message: a plain yes, go ahead, or the code.")


def _plain(text: str) -> str:
    return " ".join(text.replace("`", " ").casefold().split()).replace("’", "'")


def _coded(payload: dict, saved: dict) -> bool:
    """They typed this plan's code themselves. One inside a quote picks nothing."""
    typed = _plain(quotes.own_words(payload.get("text")))
    return bool(re.search(rf"(?<!\d){saved['code']}(?!\d)", _QUOTED.sub(" ", typed)))


def _decision(heard: str, saved: dict, posted: tuple | list = ()) -> str:
    """What the operator's message says about this plan: "yes", "no", "cancel" or "" for neither.

    A refusal, change, condition or question wins over any yes or code beside it. After that, the whole
    message has to be consent (_consents), in words they typed (quotes.own_words). A pasted line from one of the
    questions we `posted` isn't a no. Whether it's this plan's question is for _quote_problem."""
    from . import usage

    own, whole = quotes.own_words(heard), _plain(quotes.doubts(heard, posted))
    typed = _plain(own)
    text = " ".join(_QUOTED.sub(" ", whole).split())
    code, plan_id = str(saved["code"]), str(saved.get("id") or "\0").casefold()
    numbers = re.findall(r"\d[\d,.\-]*\d|\d", _DURATION.sub(" ", text.replace(plan_id, " ")))
    # Another amount, another plan's code, or a longer number that happens to hold this one.
    other = any(n.replace(",", "") not in (code, str(saved.get("total"))) for n in numbers)
    if _CANCEL.search(text):
        return "no" if other else "cancel"
    if other or _REFUSE.search(_HARMLESS.sub(" ", whole)) or saved.get("usage") and usage.refuses(whole):
        return "no"
    if "`" in own and code not in typed and not _consents(_plain(quotes.unmarked(own)), saved):
        return ""  # A yes that's all in backticks is an example. The code can be written that way.
    return "yes" if _consents(typed, saved) else ""


def _consents(text: str, saved: dict) -> bool:
    """True when every part of the message is consent, the plan's code or total, or small talk around it."""
    ids = "|".join(re.escape(str(v).casefold()) for v in (saved["code"], saved.get("id")) if v)
    total = int(saved.get("total") or 0)
    count = rf"(?:all )?(?:the )?(?:{total}|{total:,})(?: of (?:them|those))?"
    things = "|".join(["items", "records", "properties", "rows", re.escape(str(saved.get("label") or "items").casefold())])
    named = (rf"(?:(?:here's|here is|it's|heres) )?(?:(?:for|with|on|use) )?(?:(?:the|my|your|this) )?"
             rf"(?:confirmation )?(?:(?:code|plan|job|batch)(?: is)?[ :#]*)?(?:{ids})")
    consent = re.compile(rf"(?:(?:i )?{_VERB} (?:{count}(?: (?:{things}))?|{named})|{_CONSENT})(?!\w)")
    # Longest wins, so "the cost is fine" is never read as something shorter with words left over.
    filler = re.compile(rf"(?:{_FILLER}|@?{re.escape(str(saved.get('agent') or 'agent').casefold())}|"
                        rf"(?:for )?{count}(?: (?:{things}))?)(?!\w)")
    code = re.compile(rf"{named}(?!\w)")
    at, agreed, text = _GAP.match(text).end(), False, text.rstrip()
    while at < len(text):
        found = [(m.end(), says) for m, says in ((consent.match(text, at), True), (code.match(text, at), True),
                                                 (filler.match(text, at), False)) if m]
        if not found:
            return False
        at, says = max(found)
        agreed = agreed or says
        at = _GAP.match(text, at).end()
    return agreed


def _reply_problem(place: dict, plan_id: str, payload: dict) -> str:
    """One message approves one plan, however many times it's delivered or how many workers have it."""
    turn = _turn(payload)
    if not turn:
        return "Can't tell which message approved this. Ask the operator to approve it again."
    used = place["replies"].get(turn)
    if used and used[0] == plan_id:
        return "That plan already started from this message. Don't start it again."
    if used:
        return "That message already started another plan. This one needs its own approval in a new message."
    return ""


def _origin_problem(saved: dict, payload: dict) -> str:
    """The plan belongs to the operator, room, thread and conversation that asked for it."""
    from . import usage

    here = _origin(payload)
    if usage.moved(saved) or usage.moved(payload):
        return "The DataSift account changed since that plan was made or approved. Nothing started. Size it again on this account."
    if saved.get("operator_id") != here["operator_id"]:
        return "Only the operator who asked for this plan can approve it."
    if saved.get("channel") and saved["channel"] != here["channel"]:
        return "That plan was made in another room. Approve it there, or size it again here."
    if (saved.get("thread") or None) != (here["thread"] or None):
        return "That plan was made in another thread. Approve it there, or size it again here."
    if saved.get("conversation_id") and here["conversation_id"] and saved["conversation_id"] != here["conversation_id"]:
        return "That plan belongs to another conversation. Size it again here."
    return ""


def start(agent: str, plan_id: str, payload: dict) -> dict:
    """Mark the plan started and queue the first step. Exactly once per plan, and one plan per message."""
    plan_id = _find(plan_id, payload)
    saved = state.get(_plan_key(plan_id)) if plan_id else None
    if not isinstance(saved, dict):
        return {"ok": False, "error": "That plan can't start from here. Size it again with plan_batch."}
    if saved.get("status") != "proposed":
        return {"ok": False, "error": "That plan already started or was replaced. Nothing new started."}
    activity = ACTIVITIES.get(saved.get("activity", ""))
    if activity is None:
        return {"ok": False, "error": "That job's activity is no longer available."}
    # Free recheck outside the lock; the claim below compares it with what was approved.
    try:
        fresh = _signature(activity, saved["args"], int(activity.count(saved["args"])), saved.get("head", HEAD))
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"Couldn't recheck the items ({type(exc).__name__}). Nothing started."}
    revision = _revision(agent, activity.skill)

    def claim(current, place, now) -> tuple[str, str]:
        """(problem, the plan's new status). Read under the lock, so nothing here goes to the network."""
        if not isinstance(current, dict) or current.get("status") != "proposed" or current.get("agent") != agent:
            return "That plan already started, or can't start from here. Nothing new started.", ""
        if time.time() - current["created"] > PLAN_TTL:
            return "That plan is old. Size it again with plan_batch.", "expired"
        if problem := _origin_problem(current, payload):
            return problem, ""
        if current.get("turn") and current["turn"] == _turn(payload):
            return "The operator has to see the plan before approving it. Wait for their next message.", ""
        if problem := (_reply_problem(place, plan_id, payload) or _quote_problem(current, payload, now)
                       or _which_problem(current, payload, lambda key: _read(tx, key, lock=False))):
            return problem, ""
        if current.get("signature") and current["signature"] != fresh:
            return ("The items changed since you approved this plan. Nothing started. Size it again "
                    "with plan_batch and approve the new plan."), "stale"
        if current.get("revision") and current["revision"] != revision:
            return ("The skill or its settings changed since you approved this plan. Nothing started. "
                    "Size it again with plan_batch."), "stale"
        return "", "started"

    # The message, the plan, the job and its first step are saved together or not at all: a worker lost
    # here leaves the plan waiting, and a second worker finds the message already used.
    where, plan_key = _place_key(payload), _plan_key(plan_id)
    with bus.transaction(f"kv:{where}") as tx:
        place, current = _place(_read(tx, where)), _read(tx, plan_key)
        problem, status = claim(current, place, _here_now(payload, lambda key: _read(tx, key)))
        if status:
            tx.put(plan_key, {**current, "status": status})
        if not problem:
            record = _record(agent, activity, current)
            place["replies"][_turn(payload)] = [plan_id, time.time()]
            place["plans"] = [p for p in place["plans"] if p[0] != plan_id]
            tx.put(where, place)
            tx.put(_key(plan_id), record)
            tx.put(INDEX, [*(_read(tx, INDEX) or []), plan_id][-KEEP:])
            _enqueue(record, 0, put=tx.insert)
    if problem:
        if status:
            _drop_blocks(plan_id, len(saved.get("blocks") or []))
        return {"ok": False, "error": problem}
    return {
        "ok": True, "started": plan_id, "items": record["total"], "steps": record["chunks"],
        "time": saved["eta"],
        "note": ("It runs in the background. Tell the operator in one line: started, the time, and that "
                 "progress and the file will post here. Don't wait for it."),
    }


def _read(tx, key: str, *, lock: bool = True) -> Any:
    value = tx.get(key, lock=lock)
    return json.loads(value) if isinstance(value, str) else value


def _record(agent: str, activity: Activity, saved: dict) -> dict:
    """The running job, from the plan the operator approved."""
    return {
        "id": saved["id"], "activity": saved["activity"], "label": saved["label"], "args": saved["args"],
        "total": saved["total"], "chunk_size": saved["chunk_size"], "chunks": saved["chunks"],
        "workers": saved["workers"], "agent": agent, "channel": saved["channel"], "thread": saved["thread"],
        "operator_id": saved["operator_id"], "conversation_id": saved.get("conversation_id", ""),
        "selection": saved.get("selection"), "blocks": saved.get("blocks") or [],
        "in_order": saved.get("in_order", True), "signature": saved.get("signature", ""),
        "head": saved.get("head", HEAD),
        "usage_cap": saved.get("usage_cap", saved["total"] * activity.usage_per_item),
        "revision": saved.get("revision", ""), "account": saved.get("account"),
        "status": "running", "next": 1, "done": [], "processed": 0,
        "failed": 0, "posted": [], "started": time.time(), "quoted": saved["seconds"],
    }


def _enqueue(record: dict, index: int, *, delay: float = 0, put: Callable[..., Any] | None = None) -> None:
    (put or bus.enqueue)(
        record["agent"], "batch_chunk",
        {"batch": record["id"], "index": index, "safe_retry": True, "operator_id": record["operator_id"],
         "channel_id": record["channel"]},
        "batch", slack_channel=record["channel"] or None, slack_thread=record.get("thread"),
        priority=bus.WORK, delay=delay,
    )


# ── one step ─────────────────────────────────────────────────────────────────

def _cell(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= CELL else value[:CELL] + "…"
    return value


def flatten(row: Any, prefix: str = "", depth: int = 0) -> dict:
    """One CSV row from nested JSON: two levels of names, short lists joined, long ones counted."""
    if not isinstance(row, dict):
        return {prefix or "value": _cell(row)}
    out: dict[str, Any] = {}
    for name, value in row.items():
        col = f"{prefix}.{name}" if prefix else str(name)
        if isinstance(value, dict):
            if depth < 1:
                out.update(flatten(value, col, depth + 1))
            else:
                out[col] = _cell(json.dumps(value, default=str))
        elif isinstance(value, list):
            simple = all(not isinstance(v, (dict, list)) for v in value)
            out[col] = _cell("; ".join(str(v) for v in value[:5])) if simple and len(value) <= 5 else f"{len(value)} items"
        else:
            out[col] = _cell(value)
    return out


def _one(activity: Activity, item: Any) -> dict:
    with activity.context() if activity.context else contextlib.nullcontext():
        return activity.run_item(item)


class _Claims:
    """Who is working a step, and which of its items were already started. One worker at a time."""

    def __init__(self, part_key: str):
        self.key, self.token, self.lost = f"{part_key}:claims", uuid.uuid4().hex, False

    def open(self) -> tuple[float, set[str]]:
        """(seconds until the current holder's turn runs out, items started earlier). 0 means it's ours."""
        def take(old):
            old = old if isinstance(old, dict) else {}
            wait_for = float(old.get("until") or 0) - time.time()
            if wait_for > 0:
                return old, (wait_for, set())
            started = list(old.get("ids") or [])
            return {"token": self.token, "until": time.time() + LEASE_SECONDS, "ids": started}, (0.0, set(started))
        return state.update(self.key, take)

    def take(self, item: str) -> bool:
        """Record an item as started, before it runs. False when another worker took the step over."""
        def claim(old):
            if not isinstance(old, dict) or old.get("token") != self.token or item in old["ids"]:
                return old, False
            return {**old, "until": time.time() + LEASE_SECONDS, "ids": [*old["ids"], item]}, True
        got = state.update(self.key, claim)
        self.lost = self.lost or not got
        return got

    def give_back(self, item: str) -> None:
        self._mine(lambda old: {**old, "ids": [i for i in old["ids"] if i != item]})

    def close(self) -> None:
        self._mine(lambda old: {**old, "until": 0})

    def _mine(self, change) -> None:
        state.update(self.key, lambda old: (
            change(old) if isinstance(old, dict) and old.get("token") == self.token else old, None))


def _save_part(part_key: str, part: dict) -> dict:
    """Merge finished rows into the saved step, so two workers never erase each other's receipts."""
    def merge(old):
        old = old if isinstance(old, dict) else {}
        rows = {r["id"]: r for r in [*(old.get("rows") or []), *part["rows"]]}
        failed = {f["id"]: f for f in [*(old.get("failed") or []), *part["failed"]] if f["id"] not in rows}
        new = {"ids": part["ids"] if part["ids"] is not None else old.get("ids"),
               "rows": list(rows.values()), "failed": list(failed.values())}
        return new, new
    return state.update(part_key, merge)


def _work(activity: Activity, todo: list, workers: int, part: dict, claims: _Claims,
          save: Callable[[], None]) -> tuple[int, StopBatch | None, Pause | None]:
    """Run the items. On a stop or pause, start no new item; the ones running finish and are saved."""
    stop: StopBatch | None = None
    pause: Pause | None = None
    done = 0
    queue = list(todo)
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        running: dict = {}
        while queue or running:
            while queue and len(running) < workers and not (stop or pause or claims.lost):
                item = queue.pop(0)
                if not claims.take(item):
                    break
                running[pool.submit(contextvars.copy_context().run, _one, activity, item)] = item
            if not running:
                break
            finished, _ = wait(running, return_when=FIRST_COMPLETED)
            for future in finished:
                item = running.pop(future)
                try:
                    row = future.result()
                except StopBatch as exc:
                    stop = stop or exc
                    continue
                except Pause as exc:
                    pause = pause or exc
                    claims.give_back(item)
                    continue
                except Exception as exc:  # noqa: BLE001 — one bad item never ends the batch
                    part["failed"].append({"id": str(item), "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
                    done += 1
                    continue
                part["rows"].append({"id": str(item), **flatten(row)})
                done += 1
                if done % FLUSH_ITEMS == 0:
                    save()
    return done, stop, pause


def run_chunk(agent: str, payload: dict) -> dict:
    """One step. Returns {"text", "files"} for the channel; empty text posts nothing."""
    batch_id, index = str(payload.get("batch") or ""), int(payload.get("index") or 0)
    record = state.get(_key(batch_id))
    if not isinstance(record, dict) or record.get("status") != "running" or record.get("agent") != agent:
        return {"text": ""}
    activity = ACTIVITIES.get(record["activity"])
    if activity is None:
        return _finish(batch_id, "That job's activity is no longer available")
    if index in record["done"]:
        return _already_done(record, index)
    part_key = f"{_key(batch_id)}:part:{index}"
    claims = _Claims(part_key)
    wait_for, begun = claims.open()
    if wait_for:
        # The same step arrived twice. Look again once the worker that has it is done or gone.
        _enqueue(record, index, delay=wait_for + 5)
        return {"text": ""}
    try:
        return _run_step(record, activity, index, part_key, claims, begun)
    finally:
        claims.close()


def _already_done(record: dict, index: int) -> dict:
    """A finished step delivered again: make sure the job moves on, and do nothing twice."""
    following = (record.get("after") or {}).get(str(index))
    if following is not None and following not in record["done"] and not state.get(
            f"{_key(record['id'])}:part:{following}:claims"):
        _enqueue(record, following)
    elif len(record["done"]) >= record["chunks"]:
        return _finish(record["id"], "")
    return {"text": ""}


def _run_step(record: dict, activity: Activity, index: int, part_key: str, claims: _Claims, begun: set[str]) -> dict:
    batch_id = record["id"]
    part = state.get(part_key) or {"ids": None, "rows": [], "failed": []}
    started = time.monotonic()
    stop: StopBatch | None = None
    pause: Pause | None = None
    if blocked := _preflight(record, activity, frozen=part["ids"] is not None):
        return _finish(batch_id, blocked)
    if part["ids"] is None:
        offset = index * record["chunk_size"]
        size = min(record["chunk_size"], record["total"] - offset)
        ids = _approved_ids(record, offset, size)
        if ids is None:
            return _finish(batch_id, "the approved list of items couldn't be read back. Plan the rest again")
        try:
            if record.get("selection") is None and record.get("in_order", True) \
                    and [str(i) for i in activity.collect(record["args"], offset, size)] != ids:
                return _finish(batch_id, "the matching items changed after you approved the job. Plan the rest again")
            part["ids"] = ids
            _save_part(part_key, part)
        except Pause as exc:
            pause = exc
        except Exception as exc:  # noqa: BLE001
            stop = StopBatch(f"listing the items failed ({type(exc).__name__})")
    seen = {r["id"] for r in part["rows"]} | {f["id"] for f in part["failed"]}
    for item in part["ids"] or []:
        if item in begun and item not in seen:
            part["failed"].append({"id": item, "error": "The worker stopped while this one was running. It may have been "
                                                        "opened, so it was not opened again."})
            seen.add(item)
    todo = [i for i in part["ids"] or [] if i not in seen]
    capped: StopBatch | None = None
    if activity.usage_per_item and todo:
        # The approved usage is a ceiling for the whole job, across steps and replays.
        spent = record["processed"] + (len(seen) if index not in record["done"] else 0)
        room = (record.get("usage_cap", record["total"] * activity.usage_per_item)
                - spent * activity.usage_per_item) // activity.usage_per_item
        if room < len(todo):
            todo = todo[:max(0, room)]
            capped = StopBatch("it reached the usage you approved")
    done = 0
    if todo and not (stop or pause):
        done, stop, pause = _work(activity, todo, record["workers"], part, claims, lambda: _save_part(part_key, part))
    if part["ids"] is not None:
        part = _save_part(part_key, part)
    if claims.lost:
        return {"text": ""}  # another worker has this step now; it carries on from the saved rows
    stop = stop or capped
    if done:
        timings.record(f"batch:{activity.name}", time.monotonic() - started, items=done)
    if pause and not stop:
        claims.close()
        _enqueue(record, index, delay=pause.seconds)
        first = state.update(_key(batch_id), lambda r: ({**r, "paused": True} if isinstance(r, dict) else r,
                                                        isinstance(r, dict) and not r.get("paused")))
        if first:
            return {"text": f"{record['label'].capitalize()} paused: {pause}. It picks up by itself in "
                            f"{timings.describe(pause.seconds).replace('about ', '')}."}
        return {"text": ""}
    finished, failed = len(part["rows"]) + len(part["failed"]), len(part["failed"])

    def advance(r):
        if not isinstance(r, dict) or r.get("status") != "running":
            return r, None
        r = {**r, "paused": False}
        if index not in r["done"]:
            r["done"] = [*r["done"], index]
            r["processed"] += finished
            r["failed"] += failed
        nxt = None
        if not stop and r["next"] < r["chunks"]:
            nxt, r["next"] = r["next"], r["next"] + 1
            r["after"] = {**(r.get("after") or {}), str(index): nxt}
        last = stop or len(r["done"]) >= r["chunks"]
        crossed = [m for m in MILESTONES if r["processed"] >= m * r["total"] and m not in r["posted"]]
        if crossed and not last:
            r["posted"] = [*r["posted"], *crossed]
        return r, {"next": nxt, "last": last, "milestone": bool(crossed), "record": r}

    outcome = state.update(_key(batch_id), advance)
    if outcome is None:
        return {"text": ""}
    if outcome["next"] is not None:
        _enqueue(outcome["record"], outcome["next"])
    if outcome["last"]:
        return _finish(batch_id, str(stop) if stop else "")
    if outcome["milestone"]:
        r = outcome["record"]
        left = (r["total"] - r["processed"]) * timings.per_item(f"batch:{activity.name}")
        return {"text": f"{r['label'].capitalize()}: {r['processed']:,} of {r['total']:,} done. "
                        f"{timings.describe(left).capitalize()} left."}
    return {"text": ""}


def _still_assigned(agent: str, skill: str) -> bool:
    from . import skills
    from .registry import load_agents

    current = load_agents().get(agent)
    return bool(current) and any(t.skill == skill for t in skills.tools_for(current))


def _revision(agent: str, skill: str) -> str:
    from . import skills
    from .registry import load_agents

    current = load_agents().get(agent)
    return skills.revision(current, skill) if current and skill else ""


def _preflight(record: dict, activity: Activity, *, frozen: bool) -> str:
    """Before each step: the agent still holds the skill, the items are still the approved ones,
    and the account still has usage. Empty when the step may run."""
    from . import usage

    if usage.moved(record):
        return "the DataSift account changed after you approved the job. Plan the rest again on this account"
    try:
        if not _still_assigned(record["agent"], activity.skill):
            return f"{activity.skill} was taken off {record['agent'].capitalize()}"
        if record.get("revision") and record["revision"] != _revision(record["agent"], activity.skill):
            return (f"{record['agent'].capitalize()}'s {activity.skill} skill or its settings changed after you "
                    "approved the job. Plan the rest again to run it on the current version")
    except Exception as exc:  # noqa: BLE001
        return f"couldn't confirm access ({type(exc).__name__})"
    if record.get("selection") is None and not frozen and record.get("signature"):
        try:
            fresh = _signature(activity, record["args"], int(activity.count(record["args"])),
                               record.get("head", HEAD))
        except Exception as exc:  # noqa: BLE001
            return f"couldn't recheck the items ({type(exc).__name__})"
        if fresh != record["signature"]:
            return "the matching items changed after you approved the job. Plan the rest again"
    if activity.allowance and activity.usage_per_item:
        with contextlib.suppress(Exception):
            left, auto = activity.allowance()
            if isinstance(left, int) and left < activity.usage_per_item and not auto:
                return "the account is out of property usage for the month"
    return ""


def _finish(batch_id: str, stopped: str) -> dict:
    record = state.get(_key(batch_id)) or {}
    rows: list[dict] = []
    failures: list[dict] = []
    for index in range(record.get("chunks", 0)):
        part = state.get(f"{_key(batch_id)}:part:{index}") or {}
        rows.extend(part.get("rows") or [])
        failures.extend(part.get("failed") or [])
    columns: dict[str, None] = {"id": None}
    for row in rows:
        columns.update(dict.fromkeys(row))
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(columns), extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    name = f"{record.get('activity', 'batch').split(':')[-1]}-{batch_id[:8]}.csv"
    files = [{"name": name, "content": buffer.getvalue()}] if rows else []
    if failures:
        lines = io.StringIO()
        out = csv.DictWriter(lines, fieldnames=["id", "error"])
        out.writeheader()
        out.writerows(failures)
        files.append({"name": f"failed-{batch_id[:8]}.csv", "content": lines.getvalue()})
    took = timings.describe(time.time() - record.get("started", time.time())).replace("about ", "")
    label, total = record.get("label", "items"), record.get("total", 0)
    if stopped:
        text = f"Stopped after {len(rows):,} of {total:,} {label}: {stopped}."
        text += " What finished is attached." if rows else ""
    else:
        text = f"Done: {len(rows):,} of {total:,} {label} in {took}."
        text += f" {len(failures):,} failed; they're in the second file." if failures else ""
        text += " The file is attached." if rows else ""
    state.update(_key(batch_id), lambda r: ({**(r or {}), "status": "stopped" if stopped else "done",
                                              "finished": time.time(), "rows": len(rows),
                                              "failed": len(failures), "file": name if rows else ""}, None))
    for index in range(record.get("chunks", 0)):
        state.put(f"{_key(batch_id)}:part:{index}", None)
        state.put(f"{_key(batch_id)}:part:{index}:claims", None)
    _drop_blocks(batch_id, len(record.get("blocks") or []))
    _log(f"{batch_id} {'stopped' if stopped else 'done'}: {len(rows)} rows, {len(failures)} failed")
    return {"text": text, "files": files}


# ── status and cancel ────────────────────────────────────────────────────────

def status(agent: str, channel: str) -> list[dict]:
    out = []
    for batch_id in reversed(state.get(INDEX) or []):
        r = state.get(_key(batch_id))
        if not isinstance(r, dict) or r.get("agent") != agent or (channel and r.get("channel") != channel):
            continue
        item = {"label": r["label"], "status": r["status"], "done": r["processed"], "of": r["total"],
                "failed": r["failed"]}
        if r["status"] == "running":
            left = (r["total"] - r["processed"]) * timings.per_item(f"batch:{r['activity']}")
            item["time_left"] = timings.describe(left)
            item["paused"] = bool(r.get("paused"))
        out.append(item)
        if len(out) >= 5:
            break
    return out


def cancel(tx, *, agent: str, channel: str) -> int:
    """Stop this agent's running jobs in this channel, inside the caller's transaction."""
    stopped = 0
    ids = tx.get(INDEX) or []
    for batch_id in ids if isinstance(ids, list) else []:
        r = tx.get(_key(batch_id), lock=True)
        r = json.loads(r) if isinstance(r, str) else r
        if isinstance(r, dict) and r.get("status") == "running" and r.get("agent") == agent \
                and r.get("channel") == str(channel or ""):
            tx.put(_key(batch_id), {**r, "status": "cancelled", "finished": time.time()})
            stopped += 1
    return stopped


# ── agent tools ──────────────────────────────────────────────────────────────

def tools(agent_name: str, payload: dict, skills: set[str]) -> list:
    """plan_batch, start_batch and batch_status, for the activities this agent's skills grant."""
    from .skills import Tool

    offered = available(skills)
    if not offered:
        return []
    channel = str(payload.get("channel_id") or "")

    def plan_run(args: dict) -> dict:
        limit = args.get("limit")
        return propose(agent_name, str(args.get("activity") or ""), args.get("args") or {},
                       limit=int(limit) if limit else None, payload=payload,
                       replaces=str(args.get("replaces") or ""))

    def start_run(args: dict) -> dict:
        return start(agent_name, str(args.get("plan_id") or ""), payload)

    def status_run(args: dict) -> dict:
        waiting = [{"plan_id": p["id"], "question": _question(p), "confirm_code": p["code"]}
                   for p in _open_plans(payload, state.get) if p["agent"] == agent_name]
        return {"ok": True, "jobs": status(agent_name, channel), **({"waiting_for_a_yes": waiting} if waiting else {})}

    catalog = " ".join(f"{a.name}: {a.label}. {a.help}" for a in offered)
    return [
        Tool(name="plan_batch", skill="", run=plan_run, schema={
            "name": "plan_batch",
            "description": (
                "Size a long job before it runs: counts the items for free, then quotes steps, usage and time. "
                "Use it when one request needs more than one pull or more than a few minutes, like opening "
                "details for the first 2,000 absentee owners in a county. Nothing runs or spends. End your reply with "
                f"the question it returns, then wait for their OK in a new message. Activities: {catalog}"
            ),
            "input_schema": {
                "type": "object",
                "properties": {
                    "activity": {"type": "string", "enum": sorted(a.name for a in offered)},
                    "args": {"type": "object", "description": "The activity's inputs."},
                    "limit": {"type": "integer", "description": "At most this many items, in list order."},
                    "replaces": {"type": "string", "description": "The plan_id this one takes the place of, when "
                                 "the operator asked to change a plan they haven't approved."},
                },
                "required": ["activity", "args"],
            },
        }),
        Tool(name="start_batch", skill="", run=start_run, schema={
            "name": "start_batch",
            "description": (
                "Start a plan from plan_batch, only after the operator approved the whole plan in a later message "
                "(yes, go ahead, or the code). One message starts one plan. With more than one plan waiting, they "
                "have to give the code. It runs in the background in steps, posts progress here, and "
                "attaches a file at the end."
            ),
            "input_schema": {
                "type": "object",
                "properties": {"plan_id": {"type": "string", "description": "The plan's id, or its code from the chat."}},
                "required": ["plan_id"],
            },
        }),
        Tool(name="batch_status", skill="", run=status_run, schema={
            "name": "batch_status",
            "description": ("Progress and time left for long jobs in this channel, and plans still waiting for a yes. To ask "
                            "about a waiting plan again, end your reply with exactly its question."),
            "input_schema": {"type": "object", "properties": {}},
        }),
    ]


# ── DataSift activities ──────────────────────────────────────────────────────

def _clients():
    folder = str(Path(__file__).resolve().parents[1] / "clients")
    if folder not in sys.path:
        sys.path.insert(0, folder)
    import datasift_account
    import throttle

    return datasift_account, throttle


def _map_query(args: dict) -> Any:
    query = args.get("query", args)
    return json.loads(query) if isinstance(query, str) else query


def _map_count(args: dict) -> int:
    ds, _ = _clients()
    found = ds.Account().map_search(_map_query(args), limit=1)
    if not isinstance(found, dict) or "total" not in found:
        raise ValueError("That search needs a clear place first. Run map-search, settle the area, then plan.")
    return int(found["total"] or 0)


MAP_PAGE = 100


def _map_collect(args: dict, offset: int, limit: int) -> list:
    ds, _ = _clients()
    account, ids, at = ds.Account(), [], offset
    prepared = account.map_query(_map_query(args))
    if "pending" in prepared:
        raise ValueError("That search needs a clear place first. Run map-search, settle the area, then plan.")
    while len(ids) < limit:
        rows = account.map_page(prepared["query"], min(MAP_PAGE, limit - len(ids)), at).get("rows")
        if not rows:
            break
        ids.extend(str(r["id"]) for r in rows if isinstance(r, dict) and r.get("id"))
        at += len(rows)
    return ids[:limit]


def _map_open(item: Any) -> dict:
    ds, pacing = _clients()
    try:
        opened = ds.Account().map_detail([int(item)], commit=True)
    except pacing.RateLimitError as exc:
        raise Pause(exc.retry_after, "the hourly DataSift API budget is full") from exc
    except ds.DataSiftAuthError as exc:
        raise StopBatch("DataSift rejected the API key") from exc
    except ds.CRMError as exc:
        text = str(exc)
        if ds.OUT_OF_USAGE in text:
            raise StopBatch("the account is out of property usage for the month") from exc
        if "hourly budget reached" in text:
            wait_min = re.search(r"~(\d+) min", text)
            raise Pause(int(wait_min.group(1)) * 60 if wait_min else 600,
                        "the hourly DataSift API budget is full") from exc
        raise
    return opened.get("detail") or opened


def _map_capacity() -> tuple[float, int, int]:
    _, pacing = _clients()
    budget = pacing.DEFAULT_RATE_BUDGET
    per_minute, per_hour = budget.limits(background=True)
    pace = min(per_minute, pacing.DEFAULT_THROTTLE.per_minute, pacing.DEFAULT_MAP_THROTTLE.per_minute)
    used = max(budget.status("api")["used_hour"], budget.status("map")["used_hour"])
    return pace, max(0, per_hour - used), per_hour


def _map_allowance() -> tuple[int | None, bool]:
    ds, _ = _clients()
    usage = ds.Account().usage_left()
    if not isinstance(usage, dict):
        return None, False
    left = usage.get("allowance_left")
    if not isinstance(left, int) and isinstance(usage.get("limit"), int) and isinstance(usage.get("usage"), int):
        left = usage["limit"] - usage["usage"]
    return (left if isinstance(left, int) else None), bool(usage.get("auto_use"))


def _map_note(total: int) -> str:
    left, auto = _map_allowance()
    if not isinstance(left, int):
        return ""
    if auto:
        return f"{left:,} property usage left this month; Auto-use credits covers the rest."
    if total > left:
        return (f"Only {left:,} property usage left this month. It stops when that runs out unless "
                "Auto-use credits is on in Settings, then Credits.")
    return f"{left:,} property usage left this month."


def _background():
    _, pacing = _clients()
    return pacing.background()


register(Activity(
    name="datasift:map-detail",
    label="property details",
    skill="datasift-account",
    help=("args: {query: the same query you'd pass to map-search (county, state, filters)}. limit: how many, "
          "in SiftMap's list order, e.g. 2000 for 'the first 2,000'."),
    count=_map_count,
    collect=_map_collect,
    run_item=_map_open,
    collect_name="datasift:map-search",
    page_size=MAP_PAGE,
    usage_per_item=1,
    usage_unit="property usage (free if already opened this month)",
    capacity=_map_capacity,
    context=_background,
    note=_map_note,
    allowance=_map_allowance,
))
