"""A no-lookups limit the operator sends after asking for the work.

It reaches the work it points at, and every job under that work, before anything else in the message is acted on.
When it isn't clear which work they mean, everything it could mean waits until they say. Only this operator's
work in this room is ever touched, and only work that was already asked for.
"""
from __future__ import annotations

import re
import time
import uuid

from . import bus, lookups, objectives, quotes, rate_queue, registry

APPLIED = "Got it. No more lookups on that work."
NARROWED = "Got it. That stays off for this work, and only the other reads you asked for can run."
TOO_LATE = " Some of it had already started, and I can't undo reads that already happened."
FINISHED = "That work already finished, so I can't undo any reads it made."
RELEASED = "Okay. That work carries on as it was."
WHICH = "Which work should that limit apply to?"
WHETHER = "Does that limit apply to work already under way, or only to this new message?"
_ORDINALS = {"first": 1, "1st": 1, "one": 1, "second": 2, "2nd": 2, "two": 2, "third": 3, "3rd": 3, "three": 3,
             "fourth": 4, "4th": 4, "four": 4, "fifth": 5, "five": 5}
_PLACE = re.compile(r"\b(?:the|my) (first|second|third|fourth|fifth|last|latest) "
                    r"(?:one|report|task|job|request|run|pull|search|question|ask)\b", re.I)
_NONE = re.compile(r"^(?:none(?: of (?:them|those|it))?|neither(?: of them)?|nothing|never ?mind|nvm|forget it|"
                   r"(?:the |just |only )?(?:new|this new|my new|latest new) (?:one|request|message|question)|"
                   r"not (?:those|them|that|any of (?:them|those))|let (?:it|them|both|all) (?:run|continue|go)|"
                   r"(?:keep|leave) (?:it|them|those|both) (?:running|going|as is|alone)|cancel (?:the |that )?limit)$")


def _family(tx, row) -> list[dict]:
    out = []
    for child in tx.children(row["id"]):
        out += [child, *_family(tx, child)]
    return out


def _said(data: dict) -> str:
    return "\n".join(dict.fromkeys(lookups.words(data)))


def _deferred(entry: dict) -> dict:
    """A retry waiting on the hourly budget, shaped like the work it will become."""
    data = dict(entry.get("payload") or {"text": entry.get("ask", "")})
    return {"id": f"queued:{entry['id']}", "queued": entry["id"], "target_agent": entry.get("agent", ""),
            "task_type": "operator_message", "status": "queued", "payload": data, "result": None,
            "created_at": entry.get("queued_at"), "thread_id": entry.get("thread_id")}


def _save(tx, row):
    if row.get("queued"):
        rate_queue.change(tx, row["queued"], row["payload"])
    else:
        tx.save(row)


def _kids(tx, row) -> list[dict]:
    return [] if row.get("queued") else _family(tx, row)


def underway(tx, scope: str, opened: list[dict], members) -> list[dict]:
    """This operator's work here that could still look something up, oldest first."""
    out = []
    for row in opened:
        data, result = row["payload"], row.get("result") or {}
        if row["task_type"] != "operator_message" or row["status"] == "sending" or result.get("sent"):
            continue
        if row["target_agent"] not in members and row.get("source") != "rate_queue":
            continue
        if any(data.get(k) for k in ("direct_reply", "status_only", "feedback_only")):
            continue
        if row["status"] == "ready" and not result.get("handoff"):
            continue
        out.append(row)
    out += [_deferred(e) for e in rate_queue.waiting(tx, scope)]
    # Small talk waiting beside real work isn't what a limit is about.
    real = [r for r in out if r.get("queued") or r["payload"].get("assignment") or r["payload"].get(lookups.HOLD)
            or r.get("source") == "rate_queue"]
    return sorted(real or out, key=lambda r: bus.timestamp(r["created_at"]))


def _refs(row) -> set[str]:
    data, result = row["payload"], row.get("result") or {}
    found = {data.get("first_message_id"), result.get("last_post"), *(result.get("post_ids") or [])}
    found |= {j.get("first_message_id") for j in data.get("joined") or []}
    return {str(f) for f in found if f}


def _about(tx, row) -> str:
    parts = [_said(row["payload"])]
    for kid in _kids(tx, row):
        data = kid["payload"]
        args = data.get("args") if isinstance(data.get("args"), dict) else {}
        parts += [str(data.get("tool") or ""), str(data.get("skill") or ""),
                  str(args.get("action") or args.get("source") or "")]
    return " ".join(parts).replace("_", " ").replace("-", " ")


def _people(tx, row) -> set[str]:
    said = _said(row["payload"])
    return {row["target_agent"], *(k["target_agent"] for k in _kids(tx, row)), *objectives.consulted(said)}


def _started(tx, row) -> bool:
    """Whether some of this work may already have read something."""
    data = row["payload"]
    if row["status"] in ("running", "ready") or data.get("resume") or (data.get("checkpoint") or {}).get("inline_reads"):
        return True
    return any(k["task_type"] in lookups.LIVE_JOBS and k["status"] in ("running", "done", "failed")
               for k in _kids(tx, row))


def apply(tx, row, text: str = "") -> bool:
    """Put the limit on this work and every open job under it. True when some of it had already started."""
    started = _started(tx, row)
    data = row["payload"]
    limits = {lookups.FIELD: True}
    if text and not lookups.refused(text):
        narrowed = lookups.targeted(quotes.joined(_said(data), text))
        if narrowed.get("allowed"):
            limits = {lookups.SCOPE: lookups.merge(lookups.scope(data), narrowed)}
    held = data.pop(lookups.HOLD, None) is not None
    data.update(limits)
    if held and row["status"] == "pending":
        row["available_at"] = bus._now()
    _save(tx, row)
    for kid in _kids(tx, row):
        if kid["status"] not in bus.OPEN:
            continue
        if limits.get(lookups.SCOPE):
            kid["payload"][lookups.SCOPE] = lookups.merge(kid["payload"].get(lookups.SCOPE) or {}, limits[lookups.SCOPE])
            if kid["status"] == "running" and kid["task_type"] not in ("skill_job", "dataset_read", "specialist"):
                kid["payload"]["scope_version"] = kid["payload"].get("scope_version", 0) + 1
        else:
            kid["payload"][lookups.FIELD] = True
        if held and kid["status"] == "pending":
            kid["available_at"] = bus._now()
        tx.save(kid)
    if limits.get(lookups.SCOPE) and row["status"] == "running":
        # The turn under way doesn't know the narrower scope. It starts over knowing it.
        data["scope_version"] = data.get("scope_version", 0) + 1
        tx.save(row)
    return started


def _hold(tx, rows, text: str, fresh: bool):
    until = time.time() + lookups.HOLD_SECONDS
    group = uuid.uuid4().hex[:10]
    for n, row in enumerate(rows, 1):
        row["payload"][lookups.HOLD] = {"group": group, "n": n, "until": until, "said": text, "fresh": fresh}
        if row["status"] == "pending":
            row["available_at"] = bus._now(lookups.HOLD_SECONDS)
        _save(tx, row)
        for kid in _kids(tx, row):
            if kid["status"] == "pending":
                kid["available_at"] = bus._now(lookups.HOLD_SECONDS)
                tx.save(kid)


def _release(tx, row):
    row["payload"].pop(lookups.HOLD, None)
    if row["status"] == "pending":
        row["available_at"] = bus._now()
    _save(tx, row)
    for kid in _kids(tx, row):
        if kid["status"] == "pending":
            kid["available_at"] = bus._now()
            tx.save(kid)


def _label(row) -> str:
    said = " ".join(_said(row["payload"]).split())
    return f"{registry.label(row['target_agent'])}: {said[:80]}{'…' if len(said) > 80 else ''}"


def _done(tx, rows, text) -> str:
    started = [apply(tx, row, text) for row in rows]
    reply = NARROWED if all(not r["payload"].get(lookups.FIELD) for r in rows) else APPLIED
    return reply + (TOO_LATE if any(started) else "")


def _matching(tx, rows, text, wanted: set[str], called=()) -> list[dict]:
    """The work these words single out, by teammate or by what it was about."""
    named = set(registry.mentioned(quotes.masked(text)))
    about = named - set(called)
    pool = rows
    for who in (about, named):
        if who:
            hits = [r for r in rows if _people(tx, r) & who]
            if hits:
                pool = hits
                break
    if wanted:
        scored = [(len(wanted & lookups.mentions(_about(tx, r))), r) for r in pool]
        best = max((s for s, _ in scored), default=0)
        if best:
            return [r for s, r in scored if s == best]
    return pool if pool is not rows else []


def choose(tx, rows, text, ref="", called=()):
    """(the work this limit is for, whether that's certain)."""
    if ref and (hit := [r for r in rows if ref in _refs(r)]):
        return hit, True
    own = quotes.masked(text) or text
    if lookups.EVERY.search(own):
        return rows, True
    if len(rows) == 1:
        return rows, True
    if place := _PLACE.search(own):
        n = len(rows) if place[1].casefold() in ("last", "latest") else _ORDINALS[place[1].casefold()]
        return ([rows[n - 1]], True) if n <= len(rows) else (rows, False)
    hits = _matching(tx, rows, text, lookups.refers(text, registry.team()), called)
    if len(hits) == 1:
        return hits, True
    return hits or rows, False


def _ask(rows, fresh: bool) -> str:
    listed = "\n".join(f"{n}. {_label(r)}" for n, r in enumerate(rows, 1))
    lead = WHETHER if fresh else WHICH
    every = "all" if len(rows) > 1 else "1"
    return (f"{lead} I've paused {'these' if len(rows) > 1 else 'it'} until you say.\n{listed}\n"
            f"Reply with a number, \"{every}\" or \"none\". With no answer in {lookups.HOLD_SECONDS // 60} minutes, "
            "lookups stay off for all of it.")


def answer(tx, scope, opened, members, text, ref=""):
    """(reply, the new request to go ahead with or "") when this settles an open question about a limit."""
    if not any(lookups.holding(r["payload"]) for r in opened) and not any(
            i.get("conversation_id") == scope and lookups.holding(i.get("payload")) for i in rate_queue.list_queue()):
        return None
    rows = sorted((r for r in underway(tx, scope, opened, members) if lookups.holding(r["payload"])),
                  key=lambda r: r["payload"][lookups.HOLD]["n"])
    if not rows:
        return None
    group = max(rows, key=lambda r: r["payload"][lookups.HOLD]["until"])["payload"][lookups.HOLD]["group"]
    rows = [r for r in rows if r["payload"][lookups.HOLD]["group"] == group]
    hold = rows[0]["payload"][lookups.HOLD]
    line = " ".join(re.findall(r"[a-z0-9#]+", quotes.masked(text).casefold().replace("'", "").replace("’", "")))
    line = re.sub(r"^(?:(?:i meant|i mean|just|only|for|on|apply it to|its|it is|please)\s+)+", "", line)
    line = re.sub(r"\s+(?:please|thanks|only)$", "", line)
    if not line or len(line.split()) > 10:
        return None
    chosen = None
    if _NONE.match(line):
        chosen = []
    elif re.fullmatch(r"(?:all|both|everything|each|every one|all of (?:them|it|those|these)|both of them|"
                      r"all (?:the )?(?:tasks|jobs|requests|reports|work)|them all|everything above)", line):
        chosen = rows
    elif hold.get("fresh") and len(rows) == 1 and re.fullmatch(
            r"(?:yes|yep|yeah|that|that one|it|the (?:old|earlier|previous|pending|running|existing|current) "
            r"(?:one|work|task|job|request|report)|(?:the )?(?:work )?(?:already )?(?:under way|underway|in progress))", line):
        chosen = rows
    elif hold.get("fresh") and re.fullmatch(r"(?:no|nope|(?:this|my|the) (?:new )?(?:message|request|question)|new)", line):
        chosen = []
    elif ref and (hit := [r for r in rows if ref in _refs(r)]) and len(line.split()) <= 4 and not lookups.limits(text):
        chosen = hit
    else:
        picks = re.fullmatch(r"(?:(?:the|number|option|#)\s*)*((?:#?\d+|first|second|third|fourth|fifth|last|latest|"
                             r"1st|2nd|3rd|4th|one|two|three|four|five)(?:\s+(?:and\s+)?#?\w+)?)"
                             r"(?:\s+(?:one|ones|task|job|request|report))?", line)
        if picks:
            by_n = {r["payload"][lookups.HOLD]["n"]: r for r in rows}
            found = []
            for word in re.findall(r"\w+", picks[1]):
                if word in ("and", "one") and found:
                    continue
                n = int(word) if word.isdigit() else max(by_n) if word in ("last", "latest") else _ORDINALS.get(word)
                if n not in by_n:
                    found = []
                    break
                found.append(by_n[n])
            chosen = found or None
        elif len(line.split()) <= 6 and "?" not in text and not lookups.limits(text) and not re.match(
                r"(?:run|pull|check|find|get|show|ask|have|create|make|build|stop|cancel|what|how|why|is|are|can)\b", line):
            hits = _matching(tx, rows, text, lookups.refers(text, registry.team()))
            if len(hits) == 1:
                chosen = hits
    if chosen is None:
        return None
    ids = {str(r["id"]) for r in chosen}
    for row in rows:
        if str(row["id"]) not in ids:
            _release(tx, row)
    reply = _done(tx, chosen, hold["said"]) if chosen else RELEASED
    return reply, hold["said"] if hold.get("fresh") and not chosen else ""


def intake(tx, scope, opened, history, members, text, *, ref="", called=(), follows=None, cancels=False):
    """Act on a limit in a new message. Returns None when there's nothing under way it concerns, else
    {"rows": the work it was put on, "reply": what to say back, or "" to carry on handling the message}."""
    if not lookups.limits(text):
        return None
    rows = underway(tx, scope, opened, members)
    if ref and not any(ref in _refs(r) for r in rows):
        past = [r for r in [*history, *opened] if ref in _refs(r) and r["payload"].get("assignment")]
        if past and lookups.alone(text, registry.team()):
            return {"rows": [], "reply": FINISHED}
        if past:
            return None
    if not rows:
        return None
    names = registry.team()
    kind = lookups.follow_up(text, names, [_about(tx, r) for r in rows])
    if follows is not None and (kind != "new" or not lookups.separate(text)):
        # A correction, an addition or a question about one piece of work limits that work first.
        chosen, sure = choose(tx, rows, text, ref, called) if rows else ([follows], True)
        if kind == "attached" and not cancels:
            if not lookups.refused(text) and not _concerns(tx, rows or [follows], text):
                return None
            if sure and len(chosen) == 1 and str(chosen[0]["id"]) == str(follows["id"]):
                more = lookups.changes(text, names, [_about(tx, follows)])
                return {"rows": [follows], "reply": "", "attached": True, "more": more,
                        "done": _done(tx, [follows], text)}
        elif not lookups.refused(text) and not _concerns(tx, [follows], text):
            return None
        else:
            apply(tx, follows, text)
            return {"rows": [follows], "reply": ""}
    if ref and kind != "new":
        kind = "attached"
    if kind == "new":
        return None
    if not lookups.refused(text) and not _concerns(tx, rows, text):
        return None
    chosen, sure = choose(tx, rows, text, ref, called)
    if cancels:
        for row in chosen:
            apply(tx, row, text)
        return {"rows": chosen, "reply": ""}
    if kind == "attached" and sure:
        return {"rows": chosen, "reply": _done(tx, chosen, text)}
    _hold(tx, chosen, text, kind == "unclear")
    return {"rows": chosen, "reply": _ask(chosen, kind == "unclear"), "held": True}


def _concerns(tx, rows, text) -> bool:
    """A prohibition on one thing is about work under way only when that work is about the same thing,
    or when it names nothing in particular."""
    wanted = lookups.refers(text, registry.team())
    return not wanted or any(wanted & lookups.mentions(_about(tx, r)) for r in rows)
