# How to add a skill to an agent

Puts a skill that already exists onto an employee. Building one is [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md).

Easiest way: tell your AI "Add `<skill>` to `<employee>` following guides/HOW_TO_ADD_A_SKILL.md."

The skill has to live in `Skills/<category>/<skill>/` (see `Skills/README.md`) with `model.primary` already written. `install_skill.py` refuses anything that hasn't been through the A/B test.

---

## Add, move or remove?

A skill has one **definition**, in `Skills/`. Each employee that holds it has an **assignment**: an installed copy plus its own settings. So a second employee can hold the same skill with different access:

```yaml
# agents/atlas/agent.yaml
assignments:
  datasift-account: {paid_opens_per_pull: 50}

# agents/casey/agent.yaml
assignments:
  datasift-account: {writes: false, paid_opens_per_pull: 0, note: "reads only"}
```

| You want | Do |
|---|---|
| Two employees to both do it | Add a second assignment (this page). The first one doesn't change |
| Someone else to own it from now on | [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md) |
| Nobody on that employee's desk to do it | [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md) |

An unchanged skill needs no new A/B test on a second employee. Leave `ab_cases.yaml` alone: its `agent:` line only says whose voice the test used, and editing the file makes the benchmark stale, which means paying for it again.

Before you add a second assignment for a specialist job, check it won't confuse the room: two employees answering the same ask, or two schedules posting the same report. If only one should answer, move it.

`datasift-account` is the shared reader. Every employee who should answer from your DataSift account needs it. An employee without it can chat but is refused all account data.

---

1. **Install it.** Never copy the folder by hand.

   ```text
   python scripts/install_skill.py <skill> <employee>
   ```

   That writes the skill's manifest (`skill.yaml`: its tool, inputs, outputs, steps, clients, what it may do, and a hash of every file) and copies the folder to `agents/<employee>/.claude/skills/<skill>/`. It refuses a playbook whose step skills aren't on this employee yet and names the installs to run first. After any later change to the skill, rerun it for **every** employee that holds it: `python scripts/check.py` compares each copy byte for byte.

2. **Decide this employee's settings.** Don't copy another employee's. They go under `assignments:` in `agents/<employee>/agent.yaml`:

   | Setting | Default when left out | Meaning |
   |---|---|---|
   | `enabled` | `true` | `false` takes the tool away on the next call |
   | `writes` | `true` | `false`: read and preview only; an operator-asked post (underwrite, comps note) runs without posting |
   | `paid_opens_per_pull` | the employee's `detail_opens_per_pull` | lower ceiling for this skill; never higher than the employee's |
   | `note` | none | why this employee's settings differ |

   Leaving it out means writes are allowed once you approve them. For a second employee, start with `writes: false` and `paid_opens_per_pull: 0` unless you've decided otherwise.

   A typo in a setting switches that skill off for the employee rather than widening it, and `check.py` names it. If `assignments:` itself isn't a list of settings, every skill on that employee is off until it's fixed. When one skill runs another as a step, or makes its paid pull, the lower of the two limits holds. A write or paid pull is never granted by a persona, a title, a model setting or a template: only by the operator's own yes, inside these settings.

3. **Test and lock it.**

   ```text
   python scripts/assignments.py accept <employee>/<skill>
   ```

   This runs the skill's tests from `reference/skill-tests.yaml`, and its steps' tests, on the installed copy, then `scripts/test_live_team.py` on this employee as it's set up now: its settings, its limits and its schedules. If one fails, is skipped or never ran the skill's code, nothing is locked. `python scripts/assignments.py` on its own lists every employee/skill pair changed since it was last locked: the installed copy, the adapter in `app/skills.py`, a shared library in `clients/`, the settings, or a step skill. `check.py` fails until they're accepted. The lock covers the installed copy, so a copy that's behind `Skills/` is named when you accept it.

4. **Tell the agent about it.**
   - `agents/<employee>/CLAUDE.md`: one short section. What the skill is for, when to use it, how to write the reply.
   - `TEAM.md`: the **Live skills** column (and **Scheduled**, if it is).
   - `agents/<employee>/agent.yaml`: `job_for_operator` and `introduction` if Hello World should mention it.
   - [`AGENTS.md`](../AGENTS.md) → **What exists right now** table, if it's a headline capability.

   Never give an agent a capability in its docs that it doesn't actually have.

5. **Schedule it** (optional): [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md). A schedule never comes along with an install.
6. **Prove it.** `ruff check .` and `python scripts/check.py`. Restart `python -m app.gateway`, or commit and `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)). Then ask for it in that employee's channel. `https://<your-app>.fly.dev/health` lists the tool under them.

---

## Undo it

**Right now:** set `<skill>: {enabled: false}` under `assignments:` and restart (or push). The tool is gone on the next call, and anything already previewed or queued with it stops.

**A changed skill that turned out worse:** go back to the version before it. If you put each skill change in its own commit, undo that commit:

```text
git revert <commit>
python scripts/check.py
```

That brings back the skill, its installed copies, its `reference/models.md` row and its lock together, so there's no new A/B test. Restoring only the skill folder leaves the other three behind, and `check.py` will say so. Work that was approved on the newer version pauses and asks again.

The full checklist for a new or changed skill is at the end of [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md#checklist).
