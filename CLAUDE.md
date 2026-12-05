# CLAUDE.md — Real Estate AI Operator Bootcamp (read this first)

You are helping a **real estate operator** build an AI employee team. This file is the project entry point. Don't invent a different architecture.

---

## What exists right now

| Employee | Role | Live skills |
|----------|------|-------------|
| **Atlas** | Analysis | none |
| **Diggs** | Research | `datasift-record-lookup` (read-only DataSift record lookup) |
| **Roma** | Sales Assistant | `lead-management-kpi-qa` (read-only Lead Management KPI + STAB'M QA report, scheduled 8:54 AM ET → `#roma`) |
| **Quinn** | Operations | none |
- The operator talks to them in **Discord or Slack** (`CHAT_PLATFORM`; rooms in `channels.yaml`). Agents chat and route on **Anthropic**; after a skill runs, the skill's A/B-picked model (often via OpenRouter) writes the reply.
- **DataSift** is the one external system, used by Diggs's and Roma's skills, through `DATASIFT_API_KEY`.
- Nothing else is wired up yet: no Slack, Google Drive, underwriting, or buyer finder.

**How it runs:** `app/gateway.py` → `app/discord_gateway.py` (one bot per agent) or `app/slack_gateway.py` (one Socket Mode app posting as each agent) → `app/inbox.py` routes by room (`app/channels.py`) → task bus (`app/bus.py`: memory locally, Supabase Postgres in the cloud) → `app/dispatcher.py` → `app/runner.py` → reply posted as that agent through `app/chat.py` (`discord_api.py` / `slack_api.py`). Code outside the gateways must use `app/chat.py`, never a platform module directly. `app/scheduler.py` runs inside the dispatcher loop and enqueues each agent's `schedules:` (from `agent.yaml`) once per day.

The runner builds each agent's system prompt from `agent.yaml` + root `TEAM.md` + `agents/<name>/CLAUDE.md` + any installed `SKILL.md`. Installed skills with an adapter in `app/skills.py` become Anthropic tools.

---

## Doc map

| File | When to use it |
|------|----------------|
| **`CLAUDE.md` (this file)** | Always first |
| `AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md` | Human front door: starter prompt, tool choice, basics to install, accounts, milestones |
| `STARTER_PROMPT.md` | The paste-in prompt: asks the user's tools / OS / local-or-cloud, then walks setup |
| `README.md` | Technical overview: architecture, run locally, Fly / Supabase commands |
| `guides/README.md` | Index of the one-task-per-file guides below. **When a user asks to do one of these tasks, follow that guide.** |
| `guides/SETUP_VS_CODE.md`, `SETUP_CLAUDE_DESKTOP.md`, `SETUP_CURSOR.md` | Per-tool setup, incl. connecting Supabase + Fly MCP (`.mcp.json` ships both for Claude Code) |
| `guides/TOOLS.md` | Plain-English explanation of every product used |
| `guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md` | Four bots, intents, permissions, channels |
| `guides/API_KEYS_AND_SECRETS.md` | Where every key goes |
| `guides/MAKE_IT_YOURS.md` | Per-user changes: Fly app name, Roma's time zone, test addresses, Roma `config.json` |
| `guides/HOW_TO_CREATE_THE_SLACK_APP.md` | Slack setup: manifest, `SLACK_BOT_TOKEN` + `SLACK_APP_TOKEN`, invite the app |
| `guides/HOW_TO_SET_UP_CHANNELS.md` + `channels.yaml` | Team chat name, own channels, shared channels (which agents answer where), both platforms |
| `guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md` | User's own private repo (`upstream` = Bootcamp, `origin` = theirs); `.github/workflows/ci.yml` lints + `scripts/check.py` on every push, deploys `main` to Fly |
| `guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md` | Supabase schema, Fly app, secrets via stdin (never printed), deploy, verify |
| `guides/HOW_TO_ADD_A_SKILL.md` | Create a skill and add it to an agent (full walkthrough) |
| `guides/HOW_TO_SCHEDULE_A_SKILL.md` | Add or change a `schedules:` entry; test with `run_schedule_now.py` |
| `guides/HOW_TO_MOVE_A_SKILL.md` | Hand a skill from one agent to another |
| `guides/HOW_TO_ADD_AN_AGENT.md` | Add an employee |
| `guides/TROUBLESHOOTING.md` | Common errors and fixes |
| `reference/datasift-api.md` | DataSift rules — always check https://developers.datasift.ai/ |
| `reference/models.md` | Which LLM each skill runs on; required A/B gate before installing a skill |
| `reference/cost-savings.md` | Savings table per skill (A/B winner vs Claude); `--apply` keeps it current |
| `TEAM.md` | Org chart injected into every agent's prompt |
| `agents/<name>/` | `agent.yaml` (identity) + `CLAUDE.md` (persona) + `.claude/skills/` (installed skills) |
| `Skills/<name>/` | Canonical copy of each skill |
| `clients/` | Shared read-only DataSift client (`datasift_auth.py`, `datasift_crm.py`, `throttle.py`) |

---

## Hard rules

- Don't give an agent a capability in its `CLAUDE.md` or intro that it doesn't actually have.
- **Every new or changed skill gets routed to a model before it's added to an agent.** Agents stay on Claude (`ANTHROPIC_API_KEY`). Skills run on the cheapest model that matches Claude's quality, picked from Artificial Analysis, tested through OpenRouter, and set with `python scripts/ab_test_skill.py <skill> --apply`. Install with `python scripts/install_skill.py <skill> <agent>`, never by copying folders by hand. Rules: `reference/models.md`.
- DataSift work: read `reference/datasift-api.md` and check **https://developers.datasift.ai/** for fresh information. Don't invent endpoints.
- Secrets live in `.env` (local) or Fly secrets. Never commit or print them. The user pastes keys into `.env` themselves; never ask for them in chat.
- Before every commit, run `ruff check .` and `python scripts/check.py` (the same checks GitHub Actions runs) and fix what they report. With auto-deploy on, a push to `main` is a production deploy.
- Users are mostly beginners. Give OS-specific commands (Mac and Windows differ), one step at a time, and say plainly when something fails or needs their approval.
- Web never runs agents; it only serves `/health` and task inspection.
