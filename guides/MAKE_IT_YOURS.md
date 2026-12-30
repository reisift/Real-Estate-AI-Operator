# Make it yours

The team ships set up for the person who built it. Change these before or right after Hello World. You can hand this whole page to your AI assistant: "Walk me through guides/MAKE_IT_YOURS.md."

---

## Must change

| What | Where | Why |
|---|---|---|
| **Fly app name** | `fly.toml` line 1 (`app = "..."`), plus every `-a <name>` in the commands you run | Fly app names are global. It ships as `your-app-name`; pick your own (e.g. `yourcompany-ai-team`). Only needed for the cloud. |
| **Report times and time zone** | `python scripts/setup_schedules.py` (steps below) | Shipped reports arrive on Eastern time and count their data on Eastern time. |

## Set your report times and time zone

This covers every schedule on every employee, including employees and skills you add later.

1. **See what's scheduled.** Daily reports are listed first, then weekly ones such as Friday audits.

   ```text
   python scripts/setup_schedules.py
   ```

2. **Set the daily reports.** Use your own [time zone name](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones), e.g. `America/Chicago`, `America/Denver`, `America/Los_Angeles`. Add one `--at` for each time you want moved, using the name from the list. Add `--dry-run` to preview.

   ```text
   python scripts/setup_schedules.py --timezone America/Chicago --daily --at <employee>/<schedule>=08:30
   ```

3. **Decide separately about weekly and other schedules.** To move those to the same time zone, run the command again with `--other`. Use `--only <employee>/<schedule>` for just one. Skip this step to leave them as they are.

   ```text
   python scripts/setup_schedules.py --timezone America/Chicago --other
   ```

4. **Check the result.** The command prints the new list. `python scripts/run_schedule_now.py --list` also shows whether each schedule is active.

5. **Restart the team.** On your computer, press Ctrl+C in the terminal running the team, then start it again with `python -m app.gateway`. In the cloud, commit and push to `main` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)), or run `fly deploy --ha=false -a <your-app>`.

The command changes two places so they agree: `at:` and `timezone:` under `schedules:` in each `agents/<employee>/agent.yaml` (when the report arrives), and `timezone` in that skill's `Skills/<category>/<skill>/config.json` (what counts as "yesterday" in the data). It then reinstalls only the skills whose `config.json` changed and runs `python scripts/assignments.py accept` for only those assignments and any that run them as steps. Unrelated pending edits stay pending. If one of the affected assignments has another edit, or a test fails, it stops and puts everything back. Permissions and switched-off schedules stay as they were.

If you edit a `config.json` by hand, reinstall that skill on each employee who holds it and accept just those assignments:

```text
python scripts/install_skill.py <skill> <employee>
python scripts/assignments.py accept <employee>/<skill>
```

## Leave the benchmark files alone

Each skill's `ab_cases.yaml` holds made-up examples with matching results. They don't touch your account, and editing one makes the benchmark stale so the skill can't be installed.

**Optional: try a lookup.** In the channel of the employee who has `datasift-record-lookup` (`#diggs` on the starter team), ask `look up <address>` with an address you know is already in your DataSift account. It's read-only. Type the address only in that chat, and keep it out of shared files, screenshots and recordings.

## Worth changing

`config.json` below is `Skills/sales/lead-management-kpi-qa/config.json` unless noted. Other skills keep their own settings in their own `config.json`.

| What | Where |
|---|---|
| Get @-mentioned when the Lead Management report finds a problem | `config.json` → `discord.mention_user_id` (used on Slack too): your Discord user id (Settings → Advanced → Developer Mode on, then right-click your name → Copy User ID) or Slack member ID (your profile → **⋮** → Copy member ID) |
| Team chat name, shared channels like `#marketing` | `channels.yaml`: [`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md) |
| Your company name on the Lead Management dashboard | `config.json` → `account_name` |
| Only your lead managers should own leads | `config.json` → `lead_manager_user_ids`: the DataSift user ids. Turns on the "assignee isn't a lead manager" check. |
| Renamed boards, statuses or task presets | `config.json` → `boards`, `status_roles`, `phase_roles`, `task_roles`. Only needed if you changed the shipped defaults. Anything the report can't match shows up as **Unmapped status**, so you'll know. |
| Employee names, roles, personalities | `agents/<name>/agent.yaml` (`display_name:`) and `agents/<name>/CLAUDE.md`. |
| Which days a report posts | `agents/<employee>/agent.yaml` → `schedules:` → `days:` |

## Then grow the team

- How the pieces fit: [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md)
- Create a skill (DataSift-first): [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md). Put it on an employee: [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Take it off: [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md)
- Hire another employee: [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md)
- Run a skill on a schedule: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md)
- See what the cheaper models save you: [`reference/cost-savings.md`](../reference/cost-savings.md)
