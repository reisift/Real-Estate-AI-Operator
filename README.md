# Real Estate AI Operator Bootcamp — AI employee team

Four AI employees — **Atlas, Diggs, Roma, Quinn** — that you talk to in **Discord or Slack**. Every agent chats through **Anthropic**; each skill runs on the cheapest model that passed its A/B test ([`reference/models.md`](reference/models.md)). Two skills are live:

- **Diggs → `datasift-record-lookup`** — read-only lookup of a property record in your DataSift account (owner, phones, status, pipeline, tasks, notes, activity).
- **Roma → `lead-management-kpi-qa`** — read-only Lead Management KPI and STAB'M QA report, posted in `#roma` every day at 8:54 AM ET.

Everyone else is a blank slate until you build their skills.

**New here? Open [`AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md`](AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md).** It starts with the prompt to paste into your AI, and helps you pick your tools (VS Code + Claude Code, the Claude desktop app, or Cursor).

**Docs**

- [`AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md`](AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md) — start here
- [`STARTER_PROMPT.md`](STARTER_PROMPT.md) — paste into your AI assistant to get it running
- [`guides/`](guides/README.md) — one guide per task: setup per tool, Discord bots or Slack app, channels, keys, deploy to the cloud, add / schedule / move a skill, add an agent, make it yours, troubleshooting
- [`CLAUDE.md`](CLAUDE.md) — AI entry point (what / how it runs / doc map)
- [`reference/`](reference/README.md) — DataSift API rules, model routing, cost savings

This page is the technical overview. The beginner versions of the chat and cloud sections below are [`guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md`](guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md), [`guides/HOW_TO_CREATE_THE_SLACK_APP.md`](guides/HOW_TO_CREATE_THE_SLACK_APP.md), [`guides/HOW_TO_SET_UP_CHANNELS.md`](guides/HOW_TO_SET_UP_CHANNELS.md) and [`guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md`](guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md).

---

## How it runs

```text
Discord or Slack message (CHAT_PLATFORM)
  → app.gateway → discord_gateway (one bot per agent) or slack_gateway (one Socket Mode app), 4s debounce
  → app.inbox: channels.yaml room → which agent answers (team chat / own channel / shared channel)
  → task bus (memory locally, Supabase Postgres in the cloud)
  → app.dispatcher claims it → app.runner
       chat: Anthropic Messages API with recent channel history
             + tools for installed skills (Diggs: datasift_record_lookup, Roma: lead_management_kpi_qa)
             + hand_off (every agent): pass the request to the teammate who owns it;
               they answer in the same channel (relayed by the first agent if their bot can't post there)
             after a tool runs, the skill's own model (SKILL.md `model:`) writes the reply
       "hello world": deterministic intro chain Atlas → Diggs → Roma → Quinn
  → reply posted as that agent via app.chat (+ any dashboard / CSV the skill attached)

app.scheduler (inside the dispatcher loop, every 20 s)
  → agents/*/agent.yaml `schedules:` due now? claim it once for today in kv_state
  → enqueue a scheduled_skill task → the agent runs the skill and posts to the schedule's channel
```

---

## Run locally (fastest)

```powershell
cd real-estate-ai-operator-agent-team
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

Fill `.env`: `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` (optional), `CHAT_PLATFORM` plus either the four `DISCORD_BOT_TOKEN_*` or `SLACK_BOT_TOKEN` + `SLACK_APP_TOKEN`, and `DATASIFT_API_KEY`. Keep `MEMORY_BUS=1`.

```powershell
python -m app.gateway
```

With the memory bus on, the gateway runs the dispatcher and scheduler in the same process — one terminal is all you need.

Test the skills without chat:

```powershell
python agents\diggs\.claude\skills\datasift-record-lookup\scripts\lookup.py "606 W Yukon St, Tampa, FL"
python agents\roma\.claude\skills\lead-management-kpi-qa\scripts\kpi_qa.py --csv flagged.csv
python scripts\run_schedule_now.py --list
```

---

## Discord setup

One Discord application **per employee**. Each bot speaks as itself. API reference: https://docs.discord.com/developers/reference

1. [Discord Developer Portal](https://discord.com/developers/applications) → New Application four times: Atlas, Diggs, Roma, Quinn.
2. Each app → **Bot** → Reset Token. On every bot, turn on **Message Content Intent**.
3. Each app → **Installation**: **Guild Install** and **User Install** on. Install Link = None.
4. Each app → **OAuth2** → URL Generator → scope `bot`. Same permission set on all four:

   | Group | Permissions |
   |-------|-------------|
   | General | Change Nickname, View Channels |
   | Text | Send Messages, Send Messages in Threads, Embed Links, Attach Files, Read Message History, Use External Emojis, Send Voice Messages |
   | Voice | Connect, Speak, Use Voice Activity |

   Permissions integer: `70643726273536`. Invite all four into the same server. **Read Message History** is required — agents read the recent conversation before replying. **Attach Files** is how Roma's daily CSV gets posted. Optional: add **Create Public Threads** (integer `70678086011904`) to put that CSV in a thread instead of under the report.
5. Channels:
   - `#atlas`, `#diggs`, `#roma`, `#quinn` — you're talking to that agent only. Invite that bot.
   - `#general` — every bot. Name an agent in your message to pick who answers (default Atlas). `hello world` / `meet the team` runs the intro chain.
   - Messages wait 4 seconds of silence. Another message restarts the clock, then the agent sees the whole burst as one turn.
   - Room names and shared channels: `channels.yaml` ([`guides/HOW_TO_SET_UP_CHANNELS.md`](guides/HOW_TO_SET_UP_CHANNELS.md)).

## Slack setup (instead of Discord)

One app for the whole team, Socket Mode (no public URL). It posts under each agent's `display_name` and `icon` (`chat:write.customize`). Set `CHAT_PLATFORM=slack`, `SLACK_BOT_TOKEN` (`xoxb-`) and `SLACK_APP_TOKEN` (`xapp-`, `connections:write`). Manifest, scopes and steps: [`guides/HOW_TO_CREATE_THE_SLACK_APP.md`](guides/HOW_TO_CREATE_THE_SLACK_APP.md). Invite the app to the team chat and each agent channel. Replies go in the channel, or in the thread the operator wrote in.

---

## Cloud: Supabase + Fly

### 1. Supabase

1. Create a project.
2. SQL Editor → run `supabase/schema.sql`.
3. Copy the Database URI → `DATABASE_URL` (add `?sslmode=require` if needed).

### 2. Fly

Fly app names are global, so pick your own, set it on line 1 of `fly.toml` (it ships as `your-app-name`), and use it wherever you see `<your-app>`. Beginner version: [`guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md`](guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md).

```bash
fly auth login
fly apps create <your-app>

fly secrets set \
  DATABASE_URL="postgresql://..." \
  MEMORY_BUS=0 \
  ANTHROPIC_API_KEY="sk-ant-..." \
  OPENROUTER_API_KEY="sk-or-..." \
  DATASIFT_API_KEY="..." \
  DISCORD_BOT_TOKEN_ATLAS="..." \
  DISCORD_BOT_TOKEN_DIGGS="..." \
  DISCORD_BOT_TOKEN_ROMA="..." \
  DISCORD_BOT_TOKEN_QUINN="..." \
  -a <your-app>

fly deploy --ha=false -a <your-app>
fly scale count web=1 worker=1 chat=1 -a <your-app>

curl https://<your-app>.fly.dev/health
```

`/health` lists agents, which skills each one has, their schedules, whether the Anthropic and OpenRouter keys are loaded, the chat platform, which Discord bots or Slack tokens are set, and the channel map. Schedules fire from the **worker** process group. Force one on Fly: `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`. `GET /threads/{thread_id}` shows the tasks on a thread.

---

## Sharing it

Users get it from GitHub: `git clone https://github.com/reisift/AI-Operator.git` (private, so invite them first), then `git pull` for updates.

To send a zip instead (Mac or Windows):

```text
python scripts/pack.py
```

It writes `../<folder>.zip` with whatever git would commit (so no `.env`, no `ab-testing/`), the canonical copy of each installed skill, and the Fly app name swapped for `your-app-name`. Recipients open `AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md`.
