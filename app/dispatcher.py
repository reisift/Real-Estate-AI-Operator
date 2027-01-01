"""Worker: scheduler tick → claim → run → optional handoff → complete → post to chat (Discord or Slack).

  python -m app.dispatcher

With the memory bus on, the chat gateway (app/gateway.py) runs this loop in-process instead.
"""
from __future__ import annotations

import asyncio
import os
import signal
import socket
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor

from . import batch, bus, chat, config, conversation, jobs, lesson_access, llm, objectives, origin, registry, rooms, scheduler, timings, work
from .registry import Agent, load_agents
from . import lookups  # noqa: E402
from .runner import run_agent

WORKER_ID = f"{socket.gethostname()}-{os.getpid()}"
# Fly sends SIGTERM on deploy and waits kill_timeout (fly.toml) before SIGKILL.
DELIVERY_GRACE = 30
_drain: asyncio.Event | None = None


def draining() -> bool:
    return _drain is not None and _drain.is_set()


def _begin_drain() -> None:
    if _drain is not None and not _drain.is_set():
        print(f"[dispatcher] {WORKER_ID} draining: no new claims, finishing running jobs", flush=True)
        _drain.set()


def _chunks(text: str, size: int) -> list[str]:
    """Split on paragraph, then line, then hard boundaries so each piece fits one chat message."""
    text = (text or "").strip()
    out: list[str] = []
    while len(text) > size:
        cut = text.rfind("\n\n", 0, size)
        if cut < size // 2:
            cut = text.rfind("\n", 0, size)
        if cut < size // 2:
            cut = size
        out.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        out.append(text)
    return out


async def handle(agent: Agent, task: dict) -> None:
    payload = await asyncio.to_thread(work.start, task)
    if payload is None:
        return
    job = asyncio.create_task(run_agent(agent, task["task_type"], payload))
    run = None
    started = time.monotonic()
    try:
        timeout = 900 if task["priority"] >= bus.WORK or (payload.get("objective") or {}).get("required_data") else 180
        async with asyncio.timeout(timeout):
            while not job.done():
                await asyncio.wait({job}, timeout=work.LEASE_SECONDS / 3)
                if not job.done() and not await asyncio.to_thread(work.renew, task):
                    return
            run = job.result()
        if task["task_type"] != "batch_chunk":  # a chunk times its own items
            await asyncio.to_thread(timings.record, timings.task_activity(task["task_type"], payload),
                                    time.monotonic() - started)
        ready = await asyncio.to_thread(work.save, task, payload, run)
    except Exception as exc:
        print(f"[dispatcher] {task['id']} {task['task_type']} failed: {type(exc).__name__}", flush=True)
        # Code bugs only: frames and message, never provider or DataSift response text.
        if isinstance(exc, (AttributeError, TypeError, KeyError, IndexError)):
            frames = traceback.extract_tb(exc.__traceback__)[-6:]
            where = " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(frames))
            print(f"[dispatcher] {task['id']} {type(exc).__name__}: {str(exc)[:200]} at {where}", flush=True)
        calls = exc.calls if isinstance(exc, llm.LLMError) else run.calls if run else []
        await asyncio.to_thread(work.failed, task, work.explain(exc, agent.label, timeout), calls, started=payload)
        ready = True
    finally:
        if not job.done():
            job.cancel()
    # The local one-shot schedule command has no ongoing delivery pump.
    if ready and str(task["claimed_by"]).startswith("run_schedule_now:"):
        await asyncio.to_thread(deliver, task)


def _post(agent: str, task: dict, text: str, reply_to: str | None, nonce: str) -> str | None:
    """Post as the agent; the message id, or None. On a handoff the agent's bot may not be in
    that channel (or has no token yet), so the teammate who handed off relays it."""
    channel = task.get("slack_channel") or ""
    msg_id = chat.post_message(channel, text, agent=agent, reply_to=reply_to, nonce=nonce)
    if msg_id:
        return msg_id
    data = task.get("payload") or {}
    relay = data.get("handed_off_by") or data.get("guest_of")
    if relay and relay != agent:
        return chat.post_message(channel, f"**{registry.label(agent)}:** {text}", agent=relay, reply_to=reply_to, nonce=nonce)
    return None


def _hold(tx, row):
    if not row.get("conversation_id"):
        return False
    if rooms.speaking(tx, row):
        return True
    for other in tx.open_turns(row["conversation_id"]):
        if str(other["id"]) == str(row["id"]):
            continue
        if other["status"] == "sending":
            return True
        # Parked jobs never block conversation. Live questions preserve intake order.
        if other["status"] == "waiting" and not other["payload"].get("questions"):
            continue
        if other["priority"] <= bus.LIVE and (
            row["priority"] > bus.LIVE or (
                not other["payload"].get("assignment")
                and bus.timestamp(other["created_at"]) < bus.timestamp(row["created_at"])
            )
        ):
            return True
    return False


def _nonce(row, part):
    return str(uuid.uuid5(uuid.UUID(str(row["id"])), str(part)))


def receipt(task):
    with bus.transaction(bus.key(task)) as tx:
        row = tx.task(task["id"])
        if not row or row["status"] not in ("pending", "claimed", "running", "waiting"):
            return
        data = row["payload"]
        if "receipt" in data or row["parent_task_id"] or rooms.speaking(tx, row):
            return
        asked_at = data.get("asked_at") or bus.timestamp(row["created_at"])
        if time.time() - asked_at < 1:
            return
        data["receipt"] = time.time()
        tx.save(row)
        tx.event(row["id"], row["target_agent"], "receipt", {"seconds": data["receipt"] - asked_at})
        if data.get("voice"):
            line = "I'll use that result when it comes back." if data.get("questions") else "Got it."
            rooms.enqueue(tx, row, line, receipt=True)
            return
    chat.receipt(
        row["slack_channel"], agent=row["target_agent"], reply_to=row["slack_thread"],
        nonce=_nonce(row, "ack"), message_id=data.get("first_message_id"),
    )


def _handoff(tx, row, nxt):
    target = nxt["target_agent"]
    if target == row["target_agent"] or target in row["payload"].get("ancestors", []):
        raise ValueError("Circular transfer")
    data = dict(nxt.get("payload") or {})
    if nxt["task_type"] == "operator_message":
        data.pop("account_id", None)
        data.pop("drew_on", None)
        data.update(origin.carry(row["payload"]))
        drew_on = [owner] if (owner := origin.drawn(row)) else []
        lessons = lesson_access.of(row["payload"])
        data.pop(lesson_access.FIELD, None)
        carried = conversation.carry(tx, row, drew_on=drew_on, lessons=lessons)
        if lessons:
            data[lesson_access.FIELD] = lessons
        if lesson_access.COMPANY in row["payload"]:
            data[lesson_access.COMPANY] = row["payload"][lesson_access.COMPANY]
        if drew_on and not origin.held(data):
            data["drew_on"] = drew_on[0]
        data.update(delegated=True, assignment=True, operator_id=row["payload"].get("operator_id"),
                    voice=rooms.transfer(tx, row, target), also_typed=row["payload"].get("also_typed", False),
                    asked=conversation.operator_words(row["payload"]), standing=row["payload"].get("standing", []),
                    **{k: row["payload"][k] for k in ("held", "since", "account") if k in row["payload"]},
                    objective=objectives.open_goal(data.get("text") or ""), carried=carried)
    lookups.stamp(data, row["payload"])
    wait = max(0.0, float(data[lookups.HOLD]["until"]) - time.time()) if lookups.holding(data) else 0
    child = tx.insert(
        target, nxt["task_type"], data, f"agent:{row['target_agent']}",
        conversation_id=row.get("conversation_id"), thread_id=row["thread_id"],
        slack_channel=row["slack_channel"], slack_thread=row["slack_thread"],
        hop=row["hop"] + 1, priority=bus.LIVE, delay=wait,
    )
    tx.event(row["id"], row["target_agent"], "handoff", {"to": target, "child": str(child["id"])})


def _voice_only(tx, row):
    """Only a live conversational answer can skip the written delivery path."""
    data, result = row["payload"], row["result"]
    if not data.get("voice") or (data.get("origin") or row["source"]) != "voice" or data.get("also_typed"):
        return False
    # A completed background job, appended report or attachment is a deliverable.
    # Never switch transport partway through a post or an uncertain retry.
    reply = result.get("reply") or result["text"]
    if (data.get("resume") or result.get("files") or result.get("posts") or result.get("failed")
            or result.get("text_only") or result.get("question") or jobs.previewed(tx, row) or reply.strip() != result["text"].strip() or result.get("sent")
            or row["attempts"] or batch.quoting(tx, row)):
        return False
    return rooms.enqueue(tx, row, reply, only_if_unmirrored=True)


def _finish_delivery(tx, row):
    result = row["result"]
    if result.get("handoff"):
        _handoff(tx, row, result["handoff"])
    jobs.delivered(tx, row)
    elapsed = time.time() - (row["payload"].get("asked_at") or bus.timestamp(row["created_at"]))
    tx.event(row["id"], row["target_agent"], "delivered", {"seconds": elapsed})
    bus.finish(tx, row, result["text"] if result.get("failed") else "")


def deliver(task):
    """Claim a stored answer, not the job. No locks or DB connections during HTTP."""
    key = bus.key(task)
    with bus.transaction(key) as tx:
        row = tx.task(task["id"])
        if not row or row["status"] != "ready" or not bus.is_available(row["available_at"]):
            return False
        if _hold(tx, row):
            row["available_at"] = bus._now(0.25)
            tx.save(row)
            return False
        if origin.release(row):
            tx.event(row["id"], row["target_agent"], "withheld", {})
        if _voice_only(tx, row):
            # Queue, transfer and history commit together, even with competing workers.
            _finish_delivery(tx, row)
            return True
        batch.settle(tx, row)
        row.update(status="sending", claimed_by=str(uuid.uuid4()), claimed_at=bus._now(), attempts=row["attempts"] + 1)
        tx.save(row)
        jobs.close_question(tx, row)
    result = row["result"]
    last = result.get("last_post")
    try:
        posts = result.get("posts") or [(row["target_agent"], result["text"])]
        pieces = [(name, part) for name, text in posts for part in _chunks(text, chat.max_message() - 40)]
        files = result.get("files") or []
        for index in range(result.get("sent", 0), len(pieces) + len(files)):
            with bus.transaction(key) as tx:
                current = tx.task(row["id"])
                if not bus.owns(current, row, ("sending",)):
                    return False
                if _hold(tx, current) or lesson_access.lost(current["payload"]):
                    current.update(status="ready", available_at=bus._now(0.25), claimed_at=None, claimed_by=None,
                                   attempts=current["attempts"] - 1)
                    tx.save(current)
                    return False
            nonce = _nonce(row, index)
            if index < len(pieces):
                thread = row["slack_thread"] if index == 0 or config.CHAT_PLATFORM == "slack" else None
                name, text = pieces[index]
                last = _post(name, row, text, thread, nonce)
                if not last:
                    raise RuntimeError("Message not accepted")
            else:
                thread = (row["slack_thread"] or last) if config.CHAT_PLATFORM == "slack" else last
                if not chat.post_files(row["slack_channel"], [files[index - len(pieces)]],
                                       agent=row["target_agent"], after_message=thread, nonce=nonce):
                    raise RuntimeError("Attachment not accepted")
            with bus.transaction(key) as tx:
                current = tx.task(row["id"])
                if not bus.owns(current, row, ("sending",)):
                    return False
                current["result"].update(sent=index + 1, last_post=last)
                if index < len(pieces):  # Someone can reply to any part of a long answer.
                    current["result"].setdefault("post_ids", []).append(str(last))
                    batch.posted(tx, current, last)
                    jobs.posted(tx, current, last)
                current["claimed_at"] = bus._now()
                tx.save(current)
    except Exception as exc:
        with bus.transaction(key) as tx:
            current = tx.task(row["id"])
            if bus.owns(current, row, ("sending",)):
                tx.event(row["id"], row["target_agent"], "post_error", {"type": type(exc).__name__})
                if current["attempts"] >= work.MAX_ATTEMPTS:
                    bus.finish(tx, current, "Delivery failed. The saved result is still available.")
                else:
                    current.update(status="ready", available_at=bus._now(2), claimed_at=None, claimed_by=None)
                    tx.save(current)
        return False
    with bus.transaction(key) as tx:
        current = tx.task(row["id"])
        if not bus.owns(current, row, ("sending",)):
            return False
        spoken = work.SPOKEN_FAILURE if result.get("text_only") else result.get("reply") or result["text"]
        rooms.enqueue(tx, current, spoken)
        batch.delivered(tx, current)
        _finish_delivery(tx, current)
    return True


def _done(active, key, finished):
    active.pop(key, None)
    if not finished.cancelled() and finished.exception():
        print(f"[dispatcher] task error: {type(finished.exception()).__name__}", flush=True)


async def _lane(name, slots, *, foreground=None):
    """Independent capacity for live work, background reads, receipts and delivery."""
    active = {}
    agents = await asyncio.to_thread(load_agents)
    poll = min(0.25, max(0.05, config.WORKER_POLL_SECONDS))
    while True:
        if draining() and name in ("live", "work"):
            if active:
                await asyncio.wait(active.values())
            return
        try:
            free = slots - len(active)
            if not free:
                await asyncio.wait(active.values(), return_when=asyncio.FIRST_COMPLETED)
                continue
            if name == "answers":
                tasks = await asyncio.to_thread(bus.due, ("ready",))
            elif name == "receipts":
                tasks = await asyncio.to_thread(bus.due, ("pending", "claimed", "running", "waiting"),
                                                older_than=1, receipts=True)
            else:
                tasks = await asyncio.to_thread(bus.claim_batch, agents, WORKER_ID, free, foreground=foreground)
            for task in tasks:
                # A just-finished controller can be claimed again before its done callback fires.
                # Never discard a new, fenced claim because the old future is still in the map.
                key = str(task["id"]) if name in ("answers", "receipts") else task["claimed_by"]
                if key in active or len(active) >= slots:
                    continue
                if name in ("answers", "receipts"):
                    coro = asyncio.to_thread(deliver if name == "answers" else receipt, task)
                else:
                    coro = handle(agents[task["target_agent"]], task)
                future = active[key] = asyncio.create_task(coro)
                future.add_done_callback(lambda f, k=key: _done(active, k, f))
        except Exception as exc:
            print(f"[dispatcher] {name} poll: {type(exc).__name__}", flush=True)
            await asyncio.sleep(1)
        await asyncio.sleep(poll if foreground is not False else max(poll, 0.5))


async def _periodic(fn, seconds):
    while True:
        try:
            await asyncio.to_thread(fn)
        except Exception as exc:
            print(f"[dispatcher] {fn.__name__}: {type(exc).__name__}", flush=True)
        await asyncio.sleep(seconds)


async def _deliver_remaining() -> None:
    """After the last job finishes, give the answers lane time to post what it saved."""
    deadline = time.monotonic() + DELIVERY_GRACE
    while time.monotonic() < deadline:
        try:
            if not await asyncio.to_thread(bus.due, ("ready", "sending")):
                return
        except Exception as exc:
            print(f"[dispatcher] drain check: {type(exc).__name__}", flush=True)
            return
        await asyncio.sleep(1)


async def main() -> None:
    global _drain
    print(f"[dispatcher] {WORKER_ID} memory_bus={bus._use_memory()}", flush=True)
    loop = asyncio.get_running_loop()
    # Slots bound both long jobs and blocking adapters even on a single-core Fly VM.
    loop.set_default_executor(ThreadPoolExecutor(max_workers=22))
    _drain = asyncio.Event()
    try:
        loop.add_signal_handler(signal.SIGTERM, _begin_drain)
    except (NotImplementedError, RuntimeError, ValueError, AttributeError):
        pass  # Windows, or the gateway's in-process thread: no drain, same as before.
    workers = [asyncio.create_task(_lane("live", 4, foreground=True)),
               asyncio.create_task(_lane("work", 4, foreground=False))]
    background = [asyncio.create_task(coro) for coro in (
        _lane("answers", 3), _lane("receipts", 2),
        _periodic(scheduler.tick, 5), _periodic(work.recover, 15),
    )]
    await asyncio.gather(*workers)
    await _deliver_remaining()
    for task in background:
        task.cancel()
    await asyncio.gather(*background, return_exceptions=True)
    print(f"[dispatcher] {WORKER_ID} drained", flush=True)


if __name__ == "__main__":
    bus.wait_until_ready("worker")
    asyncio.run(main())
