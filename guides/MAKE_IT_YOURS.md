# Make it yours

The team ships set up for the person who built it. Change these before or right after Hello World. You can hand this whole page to your AI assistant: "Walk me through guides/MAKE_IT_YOURS.md."

---

## Must change

| What | Where | Why |
|---|---|---|
| **Fly app name** | `fly.toml` line 1 (`app = "..."`), plus every `-a <name>` in the commands you run | Fly app names are global. It ships as `your-app-name`; pick your own (e.g. `yourcompany-ai-team`). Only needed for the cloud. |
| **Roma's report time and time zone** | `agents/roma/agent.yaml` → `schedules:` → `at:` and `timezone:` | Ships as 8:54 AM Eastern. Use your own [time zone name](https://en.wikipedia.org/wiki/List_of_tz_database_time_zones), e.g. `America/Chicago`, `America/Denver`, `America/Los_Angeles`. |
| **Roma's report time zone (the data)** | `Skills/sales/lead-management-kpi-qa/config.json` → `timezone` | Decides what counts as "yesterday" in the report. Match the line above. |
| **Test addresses** | `Skills/research/datasift-record-lookup/ab_cases.yaml` → the first two `prompt:` lines | They point at a property in the original builder's DataSift account. Use one that's in yours, or Diggs's A/B test fails. |

After changing anything under `Skills/`, run `python scripts/install_skill.py <skill> <agent>` so the agent's copy matches (your AI knows this from `AGENTS.md`).

## Worth changing

| What | Where |
|---|---|
| Get @-mentioned when Roma finds a problem | `config.json` → `discord.mention_user_id` (used on Slack too): your Discord user id (Settings → Advanced → Developer Mode on, then right-click your name → Copy User ID) or Slack member ID (your profile → **⋮** → Copy member ID) |
| Team chat name, shared channels like `#marketing` | `channels.yaml`: [`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md) |
| Your company name on Roma's dashboard | `config.json` → `account_name` |
| Only your lead managers should own leads | `config.json` → `lead_manager_user_ids`: the DataSift user ids. Turns on the "assignee isn't a lead manager" check. |
| Renamed boards, statuses or task presets | `config.json` → `boards`, `status_roles`, `phase_roles`, `task_roles`. Only needed if you changed the shipped defaults. Anything Roma can't match shows up as **Unmapped status** in her report, so you'll know. |
| Employee names, roles, personalities | `agents/<name>/agent.yaml` and `agents/<name>/CLAUDE.md` |
| Which days Roma posts | `agents/roma/agent.yaml` → `days:` |

## Then grow the team

- How the pieces fit: [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md)
- Create a skill (DataSift-first): [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md). Put it on an employee: [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Take it off: [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md)
- Hire another employee: [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md)
- Run a skill on a schedule: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md)
- See what the cheaper models save you: [`reference/cost-savings.md`](../reference/cost-savings.md)
