# How to move a skill to another employee

Each skill belongs to exactly one employee. To hand a job from one to another, say Roma's Lead Management report moving to Quinn, follow these steps in order. Tell your AI "Move `<skill>` from `<old>` to `<new>` following guides/HOW_TO_MOVE_A_SKILL.md" and it does them.

---

1. **Point the A/B test at the new owner.** In `Skills/<skill>/ab_cases.yaml`, change `agent:` to the new employee. Rerun the cost test only if the new owner writes replies very differently: `python scripts/ab_test_skill.py <skill> --apply`.
2. **Install it on the new owner:**

   ```text
   python scripts/install_skill.py <skill> <new-owner>
   ```

3. **Remove it from the old owner:** delete `agents/<old-owner>/.claude/skills/<skill>/`. Steps 4–6 move the schedule, the instructions, and the public description onto the new owner. That is the same uninstall as [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md), except the pieces get pasted onto the new employee instead of dropped.
4. **Move the schedule** (if it has one): cut the `- skill: <skill>` block from `agents/<old-owner>/agent.yaml` → `schedules:` and paste it into the new owner's. Change `channel:` if it should post somewhere else.
5. **Move the instructions:** cut the skill's section from `agents/<old-owner>/CLAUDE.md` and paste it into `agents/<new-owner>/CLAUDE.md`. Fix any name inside it ("Roma writes…" becomes "Quinn writes…").
6. **Update what people see:**
   - `TEAM.md`: move the skill in the **Live skills** and **Scheduled** columns.
   - Both employees' `job_for_operator` and `introduction` in `agent.yaml`.
   - [`AGENTS.md`](../AGENTS.md) → **What exists right now** table.
7. **Check it:** `python scripts/run_schedule_now.py --list` shows the schedule under the new owner. Ask the new owner for it in their channel.
8. **Cloud:** commit and `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)), or `fly deploy --ha=false -a <your-app>`, then check `/health` lists the skill under the new owner.

Slack: nothing to do, one app posts for everyone. Discord: the new owner's bot needs the same permissions the old one had in the channel it posts to (for reports with files: **Attach Files**, and **Create Public Threads** for threads).
