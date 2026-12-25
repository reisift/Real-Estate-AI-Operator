"""Fire an agent's scheduled skill right now, the same way the 8:54 schedule does.

  python scripts/run_schedule_now.py roma lead-management-kpi-qa
  python scripts/run_schedule_now.py roma lead-management-kpi-qa@16:00   # one of two runs of a skill
  python scripts/run_schedule_now.py --list

Queues the task on the bus; the running dispatcher (Fly worker, or `discord_gateway` locally)
picks it up and posts to the schedule's channel. With MEMORY_BUS=1 there's no shared bus, so it
runs the task inline in this process instead. Doesn't touch the once-a-day claim, so the regular
schedule still fires. Refuses a schedule that `python scripts/check.py` would call invalid.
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
    parser.add_argument("schedule", nargs="?", help="the skill, or the schedule id when a skill runs twice")
    parser.add_argument("--list", action="store_true", help="show every schedule and whether it's active")
    args = parser.parse_args()

    agents = load_agents()
    if args.list or not (args.agent and args.schedule):
        for agent in agents.values():
            active = skills.active_skills(agent)
            invalid = scheduler.problems(agent)
            for n, s in enumerate(agent.schedules, 1):
                mine = [p for p in invalid if p.startswith(f"{agent.name}/{s.get('skill')} schedule {n}:")]
                state = ("OFF (active: false)" if s.get("active") is False
                         else "NOT ACTIVE (install + route it)" if s.get("skill") not in active
                         else "INVALID: " + "; ".join(p.split(": ", 1)[1] for p in mine) if mine else "active")
                print(f"{agent.name:10} {scheduler.schedule_id(agent, s):34} {s.get('at')} "
                      f"{s.get('timezone', scheduler.DEFAULT_TZ)} #{s.get('channel')}  {state}")
        return 0 if args.list else 2

    agent = agents.get(args.agent)
    if agent is None:
        print(f"no agent '{args.agent}'", file=sys.stderr)
        return 2
    found = [(n, s) for n, s in enumerate(agent.schedules, 1)
             if args.schedule in (scheduler.schedule_id(agent, s), s.get("skill"))]
    n, schedule = found[0] if len(found) == 1 else (0, {"skill": args.schedule})
    if len(found) > 1:
        ids = ", ".join(scheduler.schedule_id(agent, s) for _, s in found)
        print(f"{args.agent} runs {args.schedule} more than once. Name one: {ids}", file=sys.stderr)
        return 2
    if schedule.get("skill") not in skills.active_skills(agent):
        print(f"{args.agent}/{schedule.get('skill')} isn't active (installed + routed)", file=sys.stderr)
        return 2
    if n and (bad := [p for p in scheduler.problems(agent) if p.startswith(f"{agent.name}/{schedule['skill']} schedule {n}:")]):
        print("Not running an invalid schedule:\n  " + "\n  ".join(bad), file=sys.stderr)
        return 2

    task = scheduler.enqueue(agent, schedule, reason="manual")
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
