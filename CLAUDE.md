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
| **Candyman** | Dispositions | none |

- The operator talks to them in **Discord** only. Agents chat and route on **Anthropic**; after a skill runs, the skill's A/B-picked model (often via OpenRouter) writes the reply.
- **DataSift** is the one external system, used by Diggs's and Roma's skills, through `DATASIFT_API_KEY`.
- Nothing else is wired up yet: no Slack, Google Drive, underwriting, or buyer finder.

**How it runs:** `app/discord_gateway.py` (one bot per agent) → task bus (`app/bus.py`: memory locally, Supabase Postgres in the cloud) → `app/dispatcher.py` → `app/runner.py` → reply posted by that agent's bot. `app/scheduler.py` runs inside the dispatcher loop and enqueues each agent's `schedules:` (from `agent.yaml`) once per day.

The runner builds each agent's system prompt from `agent.yaml` + root `TEAM.md` + `agents/<name>/CLAUDE.md` + any installed `SKILL.md`. Installed skills with an adapter in `app/skills.py` become Anthropic tools.

---

## Doc map

| File | When to use it |
|------|----------------|
| **`CLAUDE.md` (this file)** | Always first |
| `README.md` | Run locally, Discord setup, Fly / Supabase deploy |
| `STARTER_PROMPT.md` | Paste into Cursor Agent to get it running |
| `GETTING_STARTED.md` | Human walkthrough |
| `API_KEYS_AND_SECRETS.md` | Where every key goes |
| `reference/datasift-api.md` | DataSift rules — always check https://developers.datasift.ai/ |
| `HOW_TO_ADD_A_SKILL.md` | How to create a skill and add it to an agent (full walkthrough) |
| `AFTER_HELLO_WORLD.md` | Short pointer: what to do once Hello World works |
| `reference/models.md` | Which LLM each skill runs on; required A/B gate before installing a skill |
| `ADDING_A_TEAM_MEMBER.md` | How to add an employee |
| `TEAM.md` | Org chart injected into every agent's prompt |
| `agents/<name>/` | `agent.yaml` (identity) + `CLAUDE.md` (persona) + `.claude/skills/` (installed skills) |
| `Skills/<name>/` | Canonical copy of each skill |
| `clients/` | Shared read-only DataSift client (`datasift_auth.py`, `datasift_crm.py`, `throttle.py`) |

---

## Hard rules

- Don't give an agent a capability in its `CLAUDE.md` or intro that it doesn't actually have.
- **Every new or changed skill gets routed to a model before it's added to an agent.** Agents stay on Claude (`ANTHROPIC_API_KEY`). Skills run on the cheapest model that matches Claude's quality, picked from Artificial Analysis, tested through OpenRouter, and set with `python scripts/ab_test_skill.py <skill> --apply`. Install with `python scripts/install_skill.py <skill> <agent>`, never by copying folders by hand. Rules: `reference/models.md`.
- DataSift work: read `reference/datasift-api.md` and check **https://developers.datasift.ai/** for fresh information. Don't invent endpoints.
- Secrets live in `.env` (local) or Fly secrets. Never commit or print them.
- Web never runs agents; it only serves `/health` and task inspection.
