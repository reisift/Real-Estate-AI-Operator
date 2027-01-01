"""Assignment lifecycle. All transitions are short, fenced bus transactions.

Controllers never wait on a child inside a worker. A parent returns to pending
exactly once, in the transaction that finishes its last outstanding dependency.
"""
from __future__ import annotations

import re
import time
import uuid
from copy import deepcopy

from . import bus, chat, conversation, jobs, lesson_access, objectives, origin, privacy, rate_queue, rooms, spend, timings
from . import evidence as checks

LEASE_SECONDS = 90
MAX_ATTEMPTS = 2
MAX_BRANCHES = jobs.MAX_BRANCHES
SPOKEN_FAILURE = "I hit a problem and stopped. I put the reason in the text chat."
ASSIGNMENT_FALLBACK = "Got it. I'm starting on that. If I have the assignment wrong, say so."

# (pattern in the error, why it stopped, what the operator can do). First match wins.
_FAILURES = (
    (r"max_tokens", "my answer ran past the model's reply length limit (max tokens)",
     "Ask for a shorter answer, a narrower question, or a file."),
    (r"out of credits", "the AI provider account is out of credits", "Add credits, then ask again."),
    (r"context too long|request_too_large|HTTP 413", "this conversation got too long for the model to read at once",
     "Start a new thread with just this question."),
    (r"HTTP 429|rate_limit", "the AI provider is rate-limiting this account", "Try again in a minute."),
    (r"HTTP 5\d\d|overloaded|api_error", "the AI provider was overloaded or down", "Try again in a minute."),
    (r"HTTP 40[13]|authentication|permission_error|API_KEY is not set",
     "the AI provider rejected the API key", "Check ANTHROPIC_API_KEY in the Fly secrets."),
    (r"returned no text|Empty reply", "the model returned an empty answer", "Ask again."),
    (r"Missing tool call|Unexpected tool call|Malformed|Invalid or repeated tool call|repeated a completed tool",
     "the model sent a broken tool request, so I didn't run it", "Ask again."),
    (r"stream (?:error|ended)|Incomplete Anthropic message|Out-of-order content",
     "the AI provider's answer broke off partway", "Try again in a minute."),
    (r"Network|ConnectError|ReadTimeout|ConnectTimeout|RemoteProtocolError",
     "the connection to the AI provider failed", "Try again in a minute."),
)


def explain(exc, label, seconds):
    """What stopped a run, in words the operator can act on. Never provider text, keys or bodies."""
    if isinstance(exc, TimeoutError):
        why, step = f"the work ran past its {round(seconds / 60)}-minute time limit", \
            "Ask for a smaller piece, or say continue to pick up from the saved progress."
    else:
        text = f"{type(exc).__name__} {exc}"
        why, step = next(((w, s) for pattern, w, s in _FAILURES if re.search(pattern, text, re.I)),
                         (f"of an unexpected error ({type(exc).__name__})", "Ask again. If it repeats, check the logs."))
    return f"{label} stopped because {why}. I don't have a verified result to report. {step}"


def _finding(child, parent=None):
    result = child["result"] or {}
    evidence = result.get("evidence") or {}
    data = child["payload"]
    came = evidence.get("origin") if isinstance(evidence.get("origin"), dict) else None
    unstamped = parent is not None and not (came or {}).get("scope") and child["status"] == "done" \
        and (data.get("seal") or isinstance(data.get("bound"), dict) and data["bound"].get("sealed"))
    if parent is not None and origin.elsewhere(child, parent) or unstamped or evidence.get("withheld"):
        # Checked again where the parent picks it up. Only the fact that it was withheld goes on.
        result, evidence, came = {}, origin.withheld(), None
        child = {**child, "error": ""}
        if data.get("drew_on") or lesson_access.of(data) or not data.get("bound") and (data.get("delegated") or child["task_type"] == "specialist") \
                and child["task_type"] != "assignment_add":
            data = {**data, "text": "", "expected": ""}  # A model wrote this from what was read.
    reports = [a["file"]["name"] for a in evidence.get("attachments", []) if a.get("file")]
    finding = {
        "kind": child["task_type"], "agent": child["target_agent"], "request": data.get("text"),
        "expected": data.get("expected"),
        "source": evidence.get("source") or data.get("tool") or child["task_type"],
        "ok": child["status"] == "done" and evidence.get("ok", child["task_type"] not in ("read_objective", "dataset_read")),
        "facts": evidence.get("facts") or result.get("reply") or result.get("text") or "",
        "error": child.get("error") or evidence.get("error"), "reports": reports,
    }
    if child["task_type"] == "skill_job" and data.get("tool"):
        finding["tool"] = data["tool"]
    elif child["task_type"] == "dataset_read" and not finding["ok"]:
        finding["source"] = (data.get("args") or {}).get("source") or finding["source"]
    if child.get("finished_at"):
        finding["as_of"] = str(child["finished_at"])
    if isinstance(data.get("bound"), dict):
        finding.update(bound={k: data["bound"].get(k) for k in ("outcome", "ref")},
                       inputs=data.get("args") or data.get("inputs") or {},
                       stage=checks.stage(child["status"]))
        if data["bound"].get("sealed"):
            finding["bound"]["scope"] = data["bound"].get("scope") or ""
            finding["scope"] = (came or {}).get("scope") or origin.scope(data)
        if child["task_type"] == "specialist" and finding["ok"] and not result.get("turns"):
            finding["unverified"] = True  # A canned reply, such as a missing key, isn't finished work.
        proof = evidence.get("facts") if child["task_type"] == "read_objective" else None
        if isinstance(proof, dict):
            finding.update(proofs=proof.get("proofs") or [], refused=proof.get("refused") or {},
                           report=proof.get("report") or "")
            if proof.get("choices"):
                finding["choices"] = proof["choices"]
    if evidence.get("withheld"):
        finding["withheld"] = True
    if came:
        finding["origin"] = came
    if data.get("tool") == "datasift_account":
        action = (data.get("args") or {}).get("action")
        if action in jobs._READS:
            finding["action"] = action
            if data.get("delegated") and isinstance(data["args"].get("args"), dict) \
                    and not ((data.get("drew_on") or lesson_access.of(data)) and evidence.get("withheld")):
                finding["target"] = data["args"]["args"]
            if action not in objectives.DISCOVERY and not objectives.read_ok(evidence.get("facts")) \
                    and origin.kept(came) is None:
                finding["unverified"] = True
    if child["task_type"] == "read_objective" and finding["ok"]:
        finding["summary"] = (result.get("reply") or "")[:900]
        finding["status"] = (data.get("objective") or {}).get("status")
    if not finding["ok"] and not finding["error"]:
        finding["error"] = "No verified result. Report the missing input or failed lookup."
    if result.get("sources"):
        finding["sources"] = result["sources"]
    return privacy.mask_phones(finding)


def _datasets(tx, parent, children):
    """Only follow actual dependency edges. The model never supplies a task ID to fetch."""
    for child in children:
        if (child["status"] != "done" or child["conversation_id"] != parent["conversation_id"]
                or child["payload"].get("operator_id") != parent["payload"].get("operator_id")):
            continue
        if str(child["thread_id"]) != str(parent["thread_id"]) and not parent["payload"].get("reuse_saved"):
            continue
        result = child.get("result") or {}
        if origin.elsewhere(child, parent["payload"]) or child["payload"].get("bound") \
                and (result.get("evidence") or {}).get("withheld"):
            continue
        if child["task_type"] == "dataset_read" and result.get("dataset"):
            yield result["dataset"]
        elif child["task_type"] in ("read_objective", "assignment_add"):
            yield from _datasets(tx, child, tx.children(child["id"]))


from . import lookups  # noqa: E402


def _limit(tx, row):
    """A no-lookups limit anywhere above this job holds here, even if it was added after the job was queued.
    Returns how long this job still has to wait while the operator says which work a limit was for."""
    above, parent_id = [], row.get("parent_task_id")
    while parent_id and len(above) < 20:
        parent = tx.task(parent_id, lock=False)
        if not parent:
            break
        above.append({**parent["payload"], "kind": parent["task_type"]})
        parent_id = parent.get("parent_task_id")
    own = {**row["payload"], "kind": row["task_type"]}
    limits = lookups.carried(own, *above)
    hold = limits.pop(lookups.HOLD, None) or (own.get(lookups.HOLD) if lookups.holding(own) else None)
    row["payload"].update(limits)
    if lookups.expired(own):
        row["payload"].pop(lookups.HOLD, None)
    return max(0.0, float(hold["until"]) - time.time()) if hold and not limits.get(lookups.FIELD) else 0.0


def _wait(tx, row, seconds):
    row.update(status="pending", claimed_by=None, claimed_at=None, available_at=bus._now(seconds),
               attempts=max(0, row["attempts"] - 1))
    tx.save(row)


def start(task):
    with bus.transaction(bus.key(task)) as tx:
        row = tx.task(task["id"])
        if not bus.owns(row, task, ("claimed",)):
            return None
        if seconds := _limit(tx, row):
            _wait(tx, row, seconds)
            return None
        row.update(status="running", claimed_at=bus._now())
        if row["payload"].get("assignment") and not row["payload"].get("objective"):
            row["payload"]["objective"] = objectives.contract(row["payload"]["text"])
        tx.save(row)
        tx.event(row["id"], row["target_agent"], "started", {"attempt": row["attempts"]})
        data = deepcopy(row["payload"])
        data.update(
            kind=row["task_type"], hop=row["hop"], internal=bool(row["parent_task_id"]),
            task_id=str(row["id"]), conversation_id=row.get("conversation_id") or "",
        )
        if row.get("conversation_id"):
            data.setdefault(lesson_access.COMPANY, "")  # Queued with no company on record: no learned knowledge.
        if origin.adrift(data) and _fresh(row):
            # A retry of the operator's own words starts over from what this connection may see.
            for held in ("drew_on", lesson_access.FIELD):
                row["payload"].pop(held, None)
                data.pop(held, None)
            if data.get("objective"):
                row["payload"]["objective"] = objectives.contract(_asked(data))
                data["objective"] = deepcopy(row["payload"]["objective"])
            tx.save(row)
        if row["conversation_id"] and not (data.get("checkpoint") or {}).get("prompt"):
            data["verified"] = []
            drew_on, lessons = [], []
            data["history"], data["active"] = conversation.context(tx, row, verified=data["verified"],
                                                                   drew_on=drew_on, lessons=lessons)
            reads = row["task_type"] in ("operator_message", "team_chat", "practice") and not data.get("direct_reply")
            if drew_on and reads and not data.get("drew_on"):
                data["drew_on"] = drew_on[0]
            if lessons and reads:
                lesson_access.keep(data, {lesson_access.FIELD: lessons})
        if data.get("resume") or data.get("reuse_saved"):
            children = conversation.dependencies(tx, row)
            if data.get("reuse_saved") and data.get("reuse_from"):
                previous = tx.task(data["reuse_from"], lock=False)
                if (previous and previous["status"] == "done"
                        and previous["conversation_id"] == row["conversation_id"]
                        and previous["payload"].get("operator_id") == data.get("operator_id")
                        and not origin.elsewhere(previous, data)):
                    extra = [c for c in tx.children(previous["id"]) if c["status"] != "superseded"]
                    seen = {str(c["id"]) for c in children}
                    children = children + [c for c in extra if str(c["id"]) not in seen]
            data["findings"] = {bus.dependency_key(c): _finding(c, data) for c in children}
            data["datasets"] = list(_datasets(tx, row, children))
            previous = row.get("result") or {}
            data["progress"] = previous.get("reply") or data.get("progress")
            if origin.foreign(origin.held_by(previous), data):
                data["progress"] = None
            _lean_on(data, children, row if data["progress"] else None)
        return data


def _fresh(row):
    """Whether a task holds nothing but the operator's own request, so it can start over."""
    data = row["payload"]
    return not (row["parent_task_id"] or conversation.relayed(data) or origin.held(data)
                or any(data.get(k) for k in ("checkpoint", "resume", "carried", "clarification_of",
                                             "map_selection", "direct_reply")))


def _asked(data):
    return (data.get("original", "") + "\n" + data["text"]).strip()


def _lean_on(data, children, earlier=None):
    """Keep the owner of saved results a resumed turn is given. Sealed work stamps its own."""
    lesson_access.keep(data, *(s["payload"] for s in children if not origin.elsewhere(s, data)))
    if data.get("drew_on") or origin.held(data) or (data.get("checkpoint") or {}).get("seal") \
            or (data.get("objective") or {}).get("outcomes"):
        return
    for source in [*children, *([earlier] if earlier else [])]:
        if not origin.elsewhere(source, data) and (owner := origin.drawn(source)):
            data["drew_on"] = owner
            return


def _publish_brief(tx, row) -> None:
    """Post the assignment once, while the reads are still running."""
    data = row["payload"]
    brief = (data.get("brief") or "").strip()
    if not brief or data.get("brief_posted") or row["parent_task_id"] or origin.adrift(data):
        return
    if data.get("voice"):
        rooms.enqueue(tx, row, brief, brief=True)
    jobs.close_question(tx, row)
    posted = chat.post_message(
        row["slack_channel"], brief, agent=row["target_agent"], reply_to=row["slack_thread"],
        nonce=str(uuid.uuid5(uuid.UUID(str(row["id"])), "brief")),
    )
    if posted:
        data["brief_posted"] = True
        tx.save(row)


def renew(task):
    with bus.transaction(bus.key(task)) as tx:
        row = tx.task(task["id"])
        if not bus.owns(row, task):
            return False
        row["claimed_at"] = bus._now()
        tx.save(row)
        return True


def _stage(tx, row):
    row.update(status="ready", available_at=bus._now(), claimed_at=None, claimed_by=None, attempts=0)
    if row["payload"].get("assignment"):
        row["priority"] = bus.LIVE if row["payload"].get("questions") else bus.REPORT
    tx.save(row)
    asked = row["payload"].get("asked_at") or bus.timestamp(row["created_at"])
    tx.event(row["id"], row["target_agent"], "ready", {"seconds": time.time() - asked})


def _usage(row, calls, turns, cost_usd=0):
    """Append just this claim's attempts while holding the task's ownership fence."""
    previous = row.get("result") or {}
    before = previous.get("calls") or []
    current = spend.billable(calls)
    row["cost_usd"] = round(bus.call_total(before, row.get("cost_usd")) + bus.call_total(current, cost_usd), 9)
    return {"turns": previous.get("turns", 0) + turns, "calls": before + current}


def _outdated(tx, row, started, calls, turns, cost_usd=0):
    """Bill a stale model call, but never dispatch its requests, reply or failure."""
    if row["payload"].get("scope_version", 0) == started.get("scope_version", 0):
        return False
    row["result"] = _usage(row, calls, turns, cost_usd)
    row.update(status="waiting", claimed_by=None, claimed_at=None, available_at=bus._now())
    tx.save(row)
    bus.wake(tx, row["id"])
    return True


def save(task, started, run):
    """Persist work already done even if another question arrived while the model ran."""
    with bus.transaction(bus.key(task)) as tx:
        row = tx.task(task["id"])
        if not bus.owns(row, task):
            return False
        data = row["payload"]
        if _outdated(tx, row, started, run.calls, run.turns, run.cost_usd):
            return False
        if (run.evidence or {}).get("held_back"):
            # Nothing ran. It goes back in line until the operator answers.
            row["result"] = _usage(row, run.calls, run.turns, run.cost_usd)
            _wait(tx, row, _limit(tx, row))
            return False
        result = row["result"] = {
            "text": privacy.mask_phones(run.text), "reply": privacy.mask_phones(run.reply or run.text),
            **_usage(row, run.calls, run.turns, run.cost_usd),
        }
        if run.evidence:
            result["evidence"] = privacy.mask_phones(run.evidence)
        if started.get("drew_on"):
            data["drew_on"] = started["drew_on"]
        lesson_access.keep(data, started)
        if started.get("refused_skills"):
            data["refused_skills"] = list(started["refused_skills"])
            tx.event(row["id"], row["target_agent"], "refused", {"skills": list(started["refused_skills"])})
        if (result.get("evidence") or {}).get("withheld") and not run.children:
            data.pop("drew_on", None)  # Only the notice is left.
            data.pop(lesson_access.FIELD, None)
        if getattr(run, "text_only", False):
            result["text_only"] = True
        if run.dataset and row["task_type"] == "dataset_read":
            result["dataset"] = run.dataset
        if run.objective:
            data["objective"] = privacy.mask_phones(run.objective)
        data.update({k: v for k, v in lookups.carried({**data, "kind": row["task_type"]}, started).items()
                     if k != lookups.HOLD})
        if run.posts:
            result["posts"] = [[name, privacy.mask_text(text)] for name, text in run.posts]
        if run.files:
            result["files"] = privacy.mask_phones(run.files)
        if run.handoff:
            result["handoff"] = run.handoff
        existing = [c for c in tx.children(row["id"]) if c["status"] != "superseded"]
        if not run.children and not origin.held_by(result) and not (result.get("evidence") or {}).get("withheld") \
                and (owner := origin.inherited(c for c in existing if not c["payload"].get("bound"))):
            # Every way a turn can end keeps the owner of the sealed reads it was built on.
            result.setdefault("evidence", {})["origin"] = {"scope": owner}
        if run.children:
            keys = {bus.dependency_key(child) for child in existing}
            if len(keys.union(job["retry_key"] for job in run.children)) > MAX_BRANCHES:
                raise ValueError("Too many parallel assignments")
            data.update(assignment=True, checkpoint=run.checkpoint)
            # Advice comes back in seconds, so the combined answer is the only post.
            quiet = (all(job["task_type"] == "specialist" for job in run.children)
                     and (data.get(lookups.FIELD) or objectives.advice_only(conversation.operator_words(data))
                          or objectives.advice_only(data.get("original") or "")))
            if (row["task_type"] == "operator_message" and not row["parent_task_id"]
                    and not data.get("brief") and not quiet):
                data["brief"] = privacy.mask_phones(
                    (run.reply or "").strip()
                    or ASSIGNMENT_FALLBACK
                )
                eta = timings.jobs_eta(run.children)
                if eta >= 30:
                    data["brief"] += f" {timings.describe(eta).capitalize()}."
            for job in run.children:
                if data.get("drew_on") and not origin.held(job["payload"]):
                    job = {**job, "payload": {**job["payload"], **origin.derive(data)}}
                bus.insert_child(tx, row, job)
        changed = data.get("revision", 0) != started.get("revision", 0)
        unseen = any(bus.dependency_key(c) not in (started.get("findings") or {}) for c in existing)
        if changed or run.children or unseen:
            row.update(status="waiting", claimed_by=None, claimed_at=None, available_at=bus._now())
            tx.save(row)
            tx.event(row["id"], row["target_agent"], "waiting", {"children": len(run.children)})
            _publish_brief(tx, row)
            bus.wake(tx, row["id"])  # fast child or late follow-up may already be complete
            return False
        if objective := data.get("objective"):
            if objective["status"] == "open":
                if objective.get("required_data"):
                    objective.update(status="blocked", gaps=["No verified result."])
                else:
                    objective["status"] = "answered"
            tx.event(row["id"], row["target_agent"], "outcome", {
                "status": objective["status"], "gaps": objective.get("gaps", []),
            })
        if data.get("resume") and not (result.get("evidence") or {}).get("withheld"):
            for child in existing:
                branch = child.get("result") or {}
                if origin.elsewhere(child, data):
                    continue
                for file in branch.get("files", []):
                    if file not in result.setdefault("files", []):
                        result["files"].append(file)
                if child["task_type"] == "skill_job" and not child["payload"].get("delegated"):
                    if picker := jobs.neighborhood_pick(child):
                        result["neighborhood_pick"] = picker
                    for attachment in branch.get("evidence", {}).get("attachments", []):
                        if attachment.get("text"):
                            result["text"] += "\n\n" + attachment["text"]
        if row["parent_task_id"]:
            if started.get("findings") and row["task_type"] != "read_objective" \
                    and not (result.get("evidence") or {}).get("withheld"):
                result["sources"] = list(started["findings"].values())
            bus.finish(tx, row)
            return False
        if row["task_type"] == "operator_message":
            if not data.get(lookups.FIELD) and (hit := rate_queue.is_budget_error(result.get("text") or "")):
                group, needed = hit
                rate_queue.enqueue(row, group=group, calls_needed=needed, reason=result.get("text") or "")
                note = ("\n\nI've queued this task to run automatically as soon as the hourly DataSift "
                        "API budget opens up, and I'll post the result in this channel (with top-of-the-hour "
                        "updates while it's waiting).")
                result["text"] = (result.get("text") or "") + note
                result["reply"] = (result.get("reply") or result["text"])
            if question := getattr(run, "question", None):
                # Last, so it's what they read last. An agent that already ended on the same words doesn't say it twice.
                question = result["question"] = privacy.mask_phones(question)
                for field in ("text", "reply"):
                    if not result[field].rstrip().endswith(question["text"]):
                        result[field] = f"{result[field].rstrip()}\n\n{question['text']}"
        _stage(tx, row)
        return True


def _missing(tx, row, message):
    data = row["payload"]
    if goal := data.get("objective"):
        goal.update(status="blocked", gaps=[message])
    if row["parent_task_id"]:
        bus.finish(tx, row, message)
        return
    if row["task_type"] == "operator_message" and not data.get(lookups.FIELD):
        if hit := rate_queue.is_budget_error(message):
            group, needed = hit
            rate_queue.enqueue(row, group=group, calls_needed=needed, reason=message)
            message += ("\n\nI've queued this task to run automatically as soon as the hourly DataSift "
                        "API budget opens up, and I'll post the result in this channel (with top-of-the-hour "
                        "updates while it's waiting).")
    # A failure is a written explanation. Voice only says to look at the text chat.
    result = row["result"] = {**(row.get("result") or {}), "text": message, "reply": message, "text_only": True}
    result.pop("question", None)  # That one was in an answer this replaces.
    children = conversation.dependencies(tx, row) if data.get("resume") else []
    if (goal or {}).get("required_data") or any(c["task_type"] in {"read_objective", "dataset_read"} for c in children):
        _lean_on(data, children)
        # The investigation failed, but the blocker and its source facts are a deliverable.
        attempt = objectives.Assignment({**data, "datasets": list(_datasets(tx, row, children)),
                                         "task_id": str(row["id"]),
                                         "findings": {bus.dependency_key(c): _finding(c, data) for c in children}})
        answer, result["evidence"], _ = attempt.finish(message, [message])
        if attempt.tracked:
            result["text"] = result["reply"] = privacy.mask_phones(f"{message}\n{answer}")
            data["objective"] = privacy.mask_phones(attempt.goal)
    else:
        result["failed"] = True
    data.pop("checkpoint", None)
    _stage(tx, row)


def failed(task, message, calls=None, *, started=None):
    with bus.transaction(bus.key(task)) as tx:
        row = tx.task(task["id"])
        if bus.owns(row, task):
            if started and _outdated(tx, row, started, calls or [], len(calls or [])):
                return
            if calls:
                row["result"] = _usage(row, calls, len(calls))
            if started and started.get("drew_on"):
                row["payload"]["drew_on"] = started["drew_on"]
            lesson_access.keep(row["payload"], started)
            tx.event(row["id"], row["target_agent"], "run_error", {"reason": message})
            _missing(tx, row, message)


def recover():
    """Only replay known safe work. Deliveries retry stored answers, never tools."""
    expired = bus.due(("claimed", "running", "sending"), older_than=LEASE_SECONDS)
    for task in expired:
        with bus.transaction(bus.key(task)) as tx:
            row = tx.task(task["id"])
            if not bus.owns(row, task, ("claimed", "running", "sending")):
                continue
            if bus.timestamp(row["claimed_at"]) > time.time() - LEASE_SECONDS:
                continue
            sending = row["status"] == "sending"
            safe = row["status"] == "claimed" or row["payload"].get("safe_retry")
            if (sending or safe) and row["attempts"] < MAX_ATTEMPTS:
                row.update(status="ready" if sending else "pending", claimed_by=None, claimed_at=None,
                           available_at=bus._now())
                tx.save(row)
                tx.event(row["id"], row["target_agent"], "recovered", {})
            elif sending:
                bus.finish(tx, row, "Delivery could not be confirmed.")
            else:
                _missing(tx, row, "I lost the result. Check DataSift before repeating a write or a charged pull.")
    # Also covers orphaned work for a removed/disabled specialist that was never claimed.
    for task in bus.due(("waiting",), older_than=1200):
        with bus.transaction(bus.key(task)) as tx:
            row = tx.task(task["id"])
            if not row or row["status"] != "waiting" or bus.timestamp(row["available_at"]) > time.time() - 1200:
                continue
            for child in tx.children(row["id"]):
                if child["status"] in bus.OPEN:
                    conversation._cancel(tx, child)
                    bus.finish(tx, child, "Timed out. No verified result; do not repeat a write or charge.")
            bus.wake(tx, row["id"])
