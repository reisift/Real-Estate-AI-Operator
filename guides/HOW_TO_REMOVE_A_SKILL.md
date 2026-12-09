# How to remove a skill from an agent

Takes a job off one employee. The skill stays in `Skills/<skill>/`, so you can add it to someone else later. To hand it straight to another employee, use [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md) instead of this page.

Easiest way: tell your AI "Remove `<skill>` from `<employee>` following guides/HOW_TO_REMOVE_A_SKILL.md."

---

1. **Delete the installed copy:** `agents/<owner>/.claude/skills/<skill>/`. Leave `Skills/<skill>/` where it is.
2. **Delete its schedule**, if `agents/<owner>/agent.yaml` has a `- skill: <skill>` block under `schedules:`. `python scripts/check.py` fails when a schedule names a skill that is not installed.
3. **Cut the skill's section** out of `agents/<owner>/CLAUDE.md`.
4. **Stop claiming it.**
   - `TEAM.md`: take it out of the **Live skills** and **Scheduled** columns.
   - That employee's `job_for_operator` and `introduction` in `agent.yaml`, so Hello World does not mention it.
   - [`AGENTS.md`](../AGENTS.md) → **What exists right now** table, if it was listed.
5. **Leave the skill itself.** Do not delete `Skills/<skill>/`, the adapter in `app/skills.py`, or the row in `reference/models.md`. Those are the skill. This page only takes it off the employee.
6. **Prove it.** `python scripts/check.py`. Restart `python -m app.gateway`, or commit and `git push`. `/health` no longer lists the tool under that owner. A question in their channel should not run it.

Slack: nothing to change. Discord: nothing to revoke. The bot can stay in the channel.
