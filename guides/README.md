# Guides

One guide per task. Each one works on its own. You can also hand any of them to your AI: "Do this following guides/<guide>.md."

New? Open [`START_HERE.md`](../START_HERE.md) in the main folder.

## Mental model

| Guide | Use it to |
|---|---|
| [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md) | Agent vs skill vs script vs app — how they call each other |

## Get set up

[Skip tracing and scoring](SKIP_TRACE_PROVIDERS.md) covers provider access, pricing checks, a DirectSkip request email and the first-record pilot.

| Guide | Use it to |
|---|---|
| [`TOOLS.md`](TOOLS.md) | Understand every product we use, in plain English, with rough costs |
| [`SETUP_VS_CODE.md`](SETUP_VS_CODE.md) | Set up VS Code + Claude Code (recommended) |
| [`SETUP_CLAUDE_DESKTOP.md`](SETUP_CLAUDE_DESKTOP.md) | Set up the Claude desktop app (Code tab) |
| [`SETUP_CURSOR.md`](SETUP_CURSOR.md) | Set up Cursor |
| [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md) | Discord: create the five bots, invite them, make the channels |
| [`HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](HOW_TO_GIVE_AN_AGENT_A_VOICE.md) | Optional. Discord voice for any employee. Text chat does not need it |
| [`HOW_TO_CREATE_THE_SLACK_APP.md`](HOW_TO_CREATE_THE_SLACK_APP.md) | Slack instead: one app from a manifest, two tokens, invite it to the channels |
| [`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md) | Name the team chat, change an employee's channel, add a shared channel like `#marketing` (Discord or Slack) |
| [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) | See every key, where it comes from, where it goes (Core / Communication / Skills / Apps) |
| [`../brain/interview.md`](../brain/interview.md) | Interview the operator so agents know the company |
| [`MAKE_IT_YOURS.md`](MAKE_IT_YOURS.md) | Change the settings that are still the original builder's (report times, time zone, Fly app name) |

## Run it

| Guide | Use it to |
|---|---|
| [`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md) | Make your own private repo; automatic checks on every push; auto-deploy to Fly from `main`; pull updates from the class repo |
| [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) | Run the team 24/7 on Supabase + Fly |
| [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) | Fix common errors |

## Grow the team

| Guide | Use it to |
|---|---|
| [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md) | Build a new skill (DataSift-first) from `templates/skill/`, through the A/B test. Holds the one checklist for a new or changed skill |
| [`HOW_TO_CREATE_AN_APP.md`](HOW_TO_CREATE_AN_APP.md) | Build a bolt-on app: `API.md`, a Python client, then copy that client into `clients/` so the employees can call it |
| [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md) | Put an existing skill on an employee, or on a second one, with that employee's own settings (read only, paid limit). Also how to undo it |
| [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md) | Switch a skill off for an employee, or take it off. The skill stays in `Skills/` |
| [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md) | Hand a skill from one employee to another |
| [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md) | Make a skill run on its own at a time of day (even twice a day), or change an existing schedule |
| [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md) | Hire a new employee from `templates/agent/` |

## Reference (for the AI and the curious)

| File | What's in it |
|---|---|
| [`reference/approvals.md`](../reference/approvals.md) | What counts as your yes for each write or paid pull |
| [`reference/models.md`](../reference/models.md) | How each skill's AI model gets picked (A/B test rules) |
| [`reference/cost-savings.md`](../reference/cost-savings.md) | What each skill saves vs Claude, updated automatically |
| [`reference/datasift-api.md`](../reference/datasift-api.md) | DataSift API rules |
| [`COUNTY_EDGE_CASES.md`](COUNTY_EDGE_CASES.md) | Traps to cover while building a county pull (probate, foreclosure). The record shape stays on the entry page |
| [`DIGGS_FTM_UPLOAD.md`](DIGGS_FTM_UPLOAD.md) | Spreadsheet upload: confirm the list and the county, then where each row lands |
| [`AGENTS.md`](../AGENTS.md) | The AI's instruction file (`CLAUDE.md` points here) |
| [`START_HERE.md`](../START_HERE.md) | Human tutorial — open this first |
| [`TEAM.md`](../TEAM.md) | Who does what. Every employee reads it. |
