"""Worker: scheduler tick → claim → run → optional handoff → complete → post to Discord.

  python -m app.dispatcher

With the memory bus on, the Discord gateway runs this loop in-process instead.
"""
from __future__ import annotations

import asyncio
import os
import socket
import threading
import traceback

from . import bus, config, discord_api, scheduler
from .registry import Agent, load_agents
from .runner import run_agent

WORKER_ID = f"{socket.gethostname()}-{os.getpid()}"

_DISCORD_CHUNK = 1900


def _chunks(text: str, size: int = _DISCORD_CHUNK) -> list[str]:
    """Split on paragraph, then line, then hard boundaries so each piece fits one Discord message."""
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
    task_id = task["id"]
    bus.mark_running(task_id)
    bus.log(task_id, agent.name, "started", {"task_type": task["task_type"]})
    try:
        run = await run_agent(agent, task["task_type"], task.get("payload") or {})
        _deliver(agent, task, run.text, run.files)

        if run.handoff:
            nxt = run.handoff
            if nxt["target_agent"] == agent.name:
                raise RuntimeError("self-handoff forbidden")
            child = bus.enqueue(
                target_agent=nxt["target_agent"],
                task_type=nxt["task_type"],
                payload=nxt.get("payload") or {},
                source=f"agent:{agent.name}",
                thread_id=str(task["thread_id"]),
                slack_channel=task.get("slack_channel"),
                slack_thread=task.get("slack_thread"),
                hop=int(task.get("hop") or 0) + 1,
            )
            bus.log(
                task_id,
                agent.name,
                "handoff",
                {"to": nxt["target_agent"], "child_task": child["id"]},
            )

        bus.complete(task_id, {"text": run.text, "turns": run.turns}, cost_usd=run.cost_usd)
    except Exception as e:  # noqa: BLE001
        err = f"{e}\n{traceback.format_exc()}"
        bus.fail(task_id, err)
        _notify_failure(agent, task, str(e))


def _post(agent: Agent, task: dict, text: str, reply_to: str | None) -> str | None:
    """Post as the agent; the message id, or None. On a handoff the agent's bot may not be in
    that channel (or has no token yet), so the teammate who handed off relays it."""
    channel = task.get("slack_channel") or ""
    msg_id = discord_api.post_message(channel, text, agent=agent.name, reply_to=reply_to)
    if msg_id:
        return msg_id
    relay = (task.get("payload") or {}).get("handed_off_by")
    if relay and relay != agent.name:
        return discord_api.post_message(channel, f"**{agent.label}:** {text}", agent=relay, reply_to=reply_to)
    return None


def _post_files(agent: Agent, task: dict, files: list[dict], after_message: str | None) -> None:
    """Files go in a thread on the last message when the bot may create threads, else in the channel."""
    channel = task.get("slack_channel") or ""
    target = channel
    if after_message:
        thread = discord_api.start_thread(channel, after_message, files[0]["name"].rsplit(".", 1)[0], agent=agent.name)
        target = thread or channel
    for f in files:
        content = f["content"].encode("utf-8") if isinstance(f["content"], str) else f["content"]
        discord_api.post_file(target, f["name"], content, agent=agent.name)


def _deliver(agent: Agent, task: dict, text: str, files: list[dict] | None = None) -> None:
    reply_to = task.get("slack_thread")
    last = None
    for i, piece in enumerate(_chunks(text, _DISCORD_CHUNK - 40)):
        last = _post(agent, task, piece, reply_to if i == 0 else None) or last
    if files:
        _post_files(agent, task, files, last)


def _notify_failure(agent: Agent, task: dict, msg: str) -> None:
    _post(agent, task, f"{agent.label} failed `{task['task_type']}`: {msg[:500]}", task.get("slack_thread"))


async def main() -> None:
    print(
        f"[dispatcher] {WORKER_ID} poll={config.WORKER_POLL_SECONDS}s memory_bus={bus._use_memory()}",
        flush=True,
    )
    while True:
        try:
            scheduler.tick()
        except Exception as e:  # noqa: BLE001 — a scheduler hiccup must never stop chat
            print(f"[dispatcher] scheduler tick failed: {e}", flush=True)
        agents = load_agents()
        claimed = False
        for agent in agents.values():
            task = bus.claim(agent.name, WORKER_ID)
            if task:
                claimed = True
                if task["task_type"] in _LONG_TASKS:
                    _in_background(agent, task)
                else:
                    await handle(agent, task)
        if not claimed:
            await asyncio.sleep(config.WORKER_POLL_SECONDS)


_LONG_TASKS = {"scheduled_skill"}


def _in_background(agent: Agent, task: dict) -> None:
    """Scheduled skills can take minutes; run them on their own thread so chat keeps flowing."""
    threading.Thread(
        target=lambda: asyncio.run(handle(agent, task)),
        name=f"task-{str(task['id'])[:8]}",
        daemon=True,
    ).start()


if __name__ == "__main__":
    asyncio.run(main())
