# How to remove a skill from an agent

Takes a job off one employee. The definition stays in `Skills/<category>/<skill>/` and anyone else who holds it keeps it. To hand it to another employee, start with [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md).

Easiest way: tell your AI "Remove `<skill>` from `<employee>` following guides/HOW_TO_REMOVE_A_SKILL.md."

**Just switching it off for a while?** Leave it installed and set it off in `agents/<employee>/agent.yaml`:

```yaml
assignments:
  <skill>: {enabled: false, note: "off until the pricing is checked"}
```

If it runs on a schedule, set `active: false` on that `- skill: <skill>` block too, or `check.py` asks you to.

The employee loses the tool on its next call. A write it previewed earlier, a queued job and the rest of a batch all stop instead of running, and its schedule stops firing. Delete the line, or set `enabled: true`, to turn it back on. Either way, record it: `python scripts/assignments.py accept <employee>/<skill>`. `writes: false` keeps reads and previews but blocks every change; `paid_opens_per_pull: 0` keeps it from opening paid property detail without a confirm code.

---

1. **Check what leans on it.** A playbook that runs it as a step stops working without it: `underwrite` needs comps and rehab, `market-analysis` needs market weather and reports its other pieces as missing. Remove the playbook too, or leave this skill installed and switch it off above. Items a batch already finished stay finished; the rest won't run.
2. **Delete the installed copy:** `agents/<employee>/.claude/skills/<skill>/`. Leave `Skills/` where it is.
3. **Delete its settings and schedule** in `agents/<employee>/agent.yaml`: its line under `assignments:` and any `- skill: <skill>` block under `schedules:`.
4. **Stop claiming it.**
   - Its section in `agents/<employee>/CLAUDE.md`.
   - `TEAM.md`: the **Live skills** and **Scheduled** columns.
   - That employee's `job_for_operator` and `introduction` in `agent.yaml`, so Hello World doesn't mention it.
   - [`AGENTS.md`](../AGENTS.md) → **What exists right now** table, if it was listed.
5. **Record it:**

   ```text
   python scripts/assignments.py accept <employee>/<skill>
   python scripts/check.py
   ```

   With the skill gone there's no tool to test, so `accept` checks the removal: no settings, schedule or playbook on this employee still needs it. If one does, it says which and the lock doesn't change. A playbook that shared the skill's paid limit shows up as changed too; accept that one after you've looked at its own limit.
6. **Go live.** Restart `python -m app.gateway`, or commit and `git push`. `/health` no longer lists the tool under that employee, and asking for it in their channel doesn't run it.

**To undo it,** install it again with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md), or `git revert` the commit. No new A/B test: the definition never changed.

**Retiring a skill for good** is a separate step, once no employee holds it. Remove its adapter from `app/skills.py`, its line in `reference/skill-tests.yaml`, its test and `Skills/<category>/<skill>/`. Keep its rows in `reference/models.md` as the record of what was tested.

Slack and Discord: nothing to change. The bot can stay in the channel.
