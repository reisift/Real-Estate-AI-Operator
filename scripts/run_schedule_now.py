"""Fire an agent's scheduled skill right now, the same way the 8:54 schedule does.

  python scripts/run_schedule_now.py roma lead-management-kpi-qa
  python scripts/run_schedule_now.py --list

Queues the task on the bus; the running dispatcher (Fly worker, or `discord_gateway` locally)
picks it up and posts to the schedule's channel. With MEMORY_BUS=1 there's no shared bus, so it
runs the task inline in this process instead. Doesn't touch the once-a-day claim, so the regular
schedule still fires.
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import bus, dispatcher, scheduler, skills  # noqa: E402
from app.registry import load_agents  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("agent", nargs="?")
    parser.add_argument("skill", nargs="?")
    parser.add_argument("--list", action="store_true", help="show every schedule and whether it's active")
    args = parser.parse_args()

    agents = load_agents()
    if args.list or not (args.agent and args.skill):
        for agent in agents.values():
            active = skills.active_skills(agent)
            for s in agent.schedules:
                state = "active" if s.get("skill") in active else "NOT ACTIVE (install + route it)"
                print(f"{agent.name:10} {s.get('skill'):28} {s.get('at')} {s.get('timezone', scheduler.DEFAULT_TZ)} #{s.get('channel')}  {state}")
        return 0 if args.list else 2

    agent = agents.get(args.agent)
    if agent is None:
        print(f"no agent '{args.agent}'", file=sys.stderr)
        return 2
    if args.skill not in skills.active_skills(agent):
        print(f"{args.agent}/{args.skill} isn't active (installed + routed)", file=sys.stderr)
        return 2

    task = scheduler.run_now(args.agent, args.skill)
    if not task:
        return 1
    print(f"queued task {task['id']} -> channel {task.get('slack_channel') or '(none found)'}")
    if bus._use_memory():
        claimed = bus.claim(agent.name, "run_schedule_now")
        if claimed:
            asyncio.run(dispatcher.handle(agent, claimed))
            print("ran inline (memory bus)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
