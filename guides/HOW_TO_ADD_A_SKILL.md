# How to add a skill to an agent

Puts a skill that already exists onto an employee. Most skills belong to exactly one agent. Exception: `datasift-account` is shared — install it on every employee so anyone can read the Sift account. Creating the skill is [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md). Taking it off is [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md). Handing a single-owner skill to someone else is [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md).

Easiest way: tell your AI "Add `<skill>` to `<employee>` following guides/HOW_TO_ADD_A_SKILL.md."

The skill has to live in `Skills/<category>/<skill>/` (see `Skills/README.md`) with `model.primary` already written. `install_skill.py` refuses anything that has not been through the A/B test.

---

1. **Confirm the owner.** One agent. Check `TEAM.md`. If another employee already has this skill, move it instead of installing a second copy.
2. **Install it.** Never copy the folder by hand.

   ```text
   python scripts/install_skill.py <skill> <owner>
   ```

   That writes `agents/<owner>/.claude/skills/<skill>/`. Rerun the same command after any later change to `Skills/<skill>` so the installed copy matches. `python scripts/check.py` compares the two byte for byte.

3. **Tell the agent about it.**
   - `agents/<owner>/CLAUDE.md`: one short section. What the skill is for, when to use it, how to write the reply.
   - `TEAM.md`: the **Live skills** column (and **Scheduled**, if it is).
   - `agents/<owner>/agent.yaml`: `job_for_operator` and `introduction` if Hello World should mention it.
   - [`AGENTS.md`](../AGENTS.md) → **What exists right now** table, if it's a headline capability.

   Never give an agent a capability in its docs that it doesn't actually have.

4. **Schedule it** (optional): [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md).
5. **Prove it.** `ruff check .` and `python scripts/check.py`. Restart `python -m app.gateway`, or commit and `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)). Then ask for it in the owner's channel. `https://<your-app>.fly.dev/health` lists the tool under that owner. A scheduled skill: force a run ([`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md) → step 3).

---

## Checklist

- [ ] `python scripts/install_skill.py <skill> <owner>` (not a hand copy)
- [ ] Owner's `CLAUDE.md`, `TEAM.md`, intro, and `AGENTS.md` table (if headline) updated
- [ ] Scheduled (if needed) and force-run once
- [ ] `ruff check .` and `python scripts/check.py` pass
- [ ] Tested in that employee's channel
