"""Connect the team to chat: Discord or Slack, whichever CHAT_PLATFORM says.

  python -m app.gateway

With the memory bus on (no DATABASE_URL, or MEMORY_BUS=1) the task queue only exists in this
process, so the dispatcher runs here on a background thread. With Postgres, run
`python -m app.dispatcher` as its own process (the Fly `worker`).
"""
from __future__ import annotations

import asyncio
import threading
import time

from . import bus, chat, config, dispatcher


def _platform():
    if config.CHAT_PLATFORM == "slack":
        from . import slack_gateway

        return slack_gateway
    if config.CHAT_PLATFORM != "discord":
        raise SystemExit(f"CHAT_PLATFORM must be discord or slack, not '{config.CHAT_PLATFORM}'")
    from . import discord_gateway

    return discord_gateway


def _start_inprocess_dispatcher() -> None:
    threading.Thread(target=lambda: asyncio.run(dispatcher.main()), name="dispatcher", daemon=True).start()
    print(f"[{chat.name().lower()}] memory bus on — dispatcher running in-process", flush=True)


def main() -> None:
    platform = _platform()
    problem = platform.ready()
    if problem:
        # Sleep rather than exit, so a cloud machine doesn't crash-loop before its tokens are set.
        print(f"[{chat.name().lower()}] {problem} — sleeping. Set it and restart.", flush=True)
        while True:
            time.sleep(3600)
    if bus._use_memory():
        _start_inprocess_dispatcher()
    platform.run()


if __name__ == "__main__":
    main()
