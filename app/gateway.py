"""Connect the team to chat: Discord or Slack, whichever CHAT_PLATFORM says.

  python -m app.gateway

With the memory bus on (no DATABASE_URL, or MEMORY_BUS=1) the task queue only exists in this
process, so the dispatcher runs here on a background thread. In the cloud that never happens
by accident: without a working database this waits and says why. With Postgres, run
`python -m app.dispatcher` as its own process (the Fly `worker`). Only the Fly
`chat` group with Postgres and Discord runs a supervised gateway per bot.
"""
from __future__ import annotations

import asyncio
import os
import threading
import time

from . import bus, chat, config, supervisor


def _platform():
    if config.CHAT_PLATFORM == "slack":
        from . import slack_gateway

        return slack_gateway
    if config.CHAT_PLATFORM != "discord":
        raise SystemExit(f"CHAT_PLATFORM must be discord or slack, not '{config.CHAT_PLATFORM}'")
    from . import discord_gateway

    return discord_gateway


def _start_inprocess_dispatcher() -> None:
    from . import dispatcher

    threading.Thread(target=lambda: asyncio.run(dispatcher.main()), name="dispatcher", daemon=True).start()
    print(f"[{chat.name().lower()}] memory bus on — dispatcher running in-process", flush=True)


def main() -> None:
    memory = bus._use_memory()
    bus.wait_until_ready(os.getenv("CHAT_AGENT") or "chat")
    if config.CHAT_PLATFORM == "discord" and not memory and os.getenv("FLY_PROCESS_GROUP") == "chat":
        agent = os.getenv("CHAT_AGENT")
        if agent:
            if not config.DISCORD_BOT_TOKENS.get(agent):
                raise SystemExit("CHAT_AGENT must name a configured Discord bot")
            supervisor.arm_watchdog()
        else:
            # The parent needs neither the Discord client nor a dispatcher. If no
            # bots are configured, keep the gateway's usual setup message and wait.
            names = tuple(name for name in config.DISCORD_AGENTS if config.DISCORD_BOT_TOKENS.get(name))
            if names:
                supervisor.run(names)
                return

    platform = _platform()
    problem = platform.ready()
    if problem:
        # Sleep rather than exit, so a cloud machine doesn't crash-loop before its tokens are set.
        print(f"[{chat.name().lower()}] {problem} — sleeping. Set it and restart.", flush=True)
        while True:
            time.sleep(3600)
    if memory:
        _start_inprocess_dispatcher()
    platform.run()


if __name__ == "__main__":
    main()
