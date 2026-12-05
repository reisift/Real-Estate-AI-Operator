# Real Estate AI Operator Bootcamp — AI employee team

Five AI employees — **Atlas, Diggs, Roma, Quinn, Candyman** — that you talk to in **Discord**. Every agent chats through **Anthropic**; each skill runs on the cheapest model that passed its A/B test ([`reference/models.md`](reference/models.md)). Two skills are live:

- **Diggs → `datasift-record-lookup`** — read-only lookup of a property record in your DataSift account (owner, phones, status, pipeline, tasks, notes, activity).
- **Roma → `lead-management-kpi-qa`** — read-only Lead Management KPI and STAB'M QA report, posted in `#roma` every day at 8:54 AM ET.

Everyone else is a blank slate until you build their skills.

**Docs**

- [`CLAUDE.md`](CLAUDE.md) — AI entry point (what / how it runs / doc map)
- [`STARTER_PROMPT.md`](STARTER_PROMPT.md) — paste into Cursor to get it running
- [`GETTING_STARTED.md`](GETTING_STARTED.md) — human walkthrough
- [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) — where keys go
- [`reference/datasift-api.md`](reference/datasift-api.md) — DataSift rules (always check https://developers.datasift.ai/)
- [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md) — create a skill and add it to an agent
- [`ADDING_A_TEAM_MEMBER.md`](ADDING_A_TEAM_MEMBER.md) — hiring employee #6

---

## How it runs

```text
Discord message
  → app.discord_gateway (one bot per agent, 4s debounce)
  → task bus (memory locally, Supabase Postgres in the cloud)
  → app.dispatcher claims it → app.runner
       chat: Anthropic Messages API with recent channel history
             + tools for installed skills (Diggs: datasift_record_lookup, Roma: lead_management_kpi_qa)
             + hand_off (every agent): pass the request to the teammate who owns it;
               they answer in the same channel (relayed by the first agent if their bot can't post there)
             after a tool runs, the skill's own model (SKILL.md `model:`) writes the reply
       "hello world": deterministic intro chain Atlas → … → Candyman
  → reply posted by that agent's bot (+ any dashboard / CSV the skill attached)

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

Fill `.env`: `ANTHROPIC_API_KEY`, `OPENROUTER_API_KEY` (optional), the five `DISCORD_BOT_TOKEN_*`, and `DATASIFT_API_KEY`. Keep `MEMORY_BUS=1`.

```powershell
python -m app.discord_gateway
```

With the memory bus on, the gateway runs the dispatcher and scheduler in the same process — one terminal is all you need.

Test the skills without Discord:

```powershell
python agents\diggs\.claude\skills\datasift-record-lookup\scripts\lookup.py "606 W Yukon St, Tampa, FL"
python agents\roma\.claude\skills\lead-management-kpi-qa\scripts\kpi_qa.py --csv flagged.csv
python scripts\run_schedule_now.py --list
```

---

## Discord setup

One Discord application **per employee**. Each bot speaks as itself. API reference: https://docs.discord.com/developers/reference

1. [Discord Developer Portal](https://discord.com/developers/applications) → New Application five times: Atlas, Diggs, Roma, Quinn, Candyman.
2. Each app → **Bot** → Reset Token. On every bot, turn on **Message Content Intent**.
3. Each app → **Installation**: **Guild Install** and **User Install** on. Install Link = None.
4. Each app → **OAuth2** → URL Generator → scope `bot`. Same permission set on all five:

   | Group | Permissions |
   |-------|-------------|
   | General | Change Nickname, View Channels |
   | Text | Send Messages, Send Messages in Threads, Embed Links, Attach Files, Read Message History, Use External Emojis, Send Voice Messages |
   | Voice | Connect, Speak, Use Voice Activity |

   Permissions integer: `70643726273536`. Invite all five into the same server. **Read Message History** is required — agents read the recent conversation before replying. **Attach Files** is how Roma's daily CSV gets posted. Optional: add **Create Public Threads** (integer `70678086011904`) to put that CSV in a thread instead of under the report.
5. Channels:
   - `#atlas`, `#diggs`, `#roma`, `#quinn`, `#candyman` — you're talking to that agent only. Invite that bot.
   - `#general` — every bot. Name an agent in your message to pick who answers (default Atlas). `hello world` / `meet the team` runs the intro chain.
   - Messages wait 4 seconds of silence. Another message restarts the clock, then the agent sees the whole burst as one turn.

---

## Cloud: Supabase + Fly

### 1. Supabase

1. Create a project.
2. SQL Editor → run `supabase/schema.sql`.
3. Copy the Database URI → `DATABASE_URL` (add `?sslmode=require` if needed).

### 2. Fly

```bash
fly auth login
fly apps create re-ai-operator-bootcamp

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
  DISCORD_BOT_TOKEN_CANDYMAN="..." \
  -a re-ai-operator-bootcamp

fly deploy -a re-ai-operator-bootcamp
fly scale count web=1 worker=1 discord=1 -a re-ai-operator-bootcamp

curl https://re-ai-operator-bootcamp.fly.dev/health
```

`/health` lists agents, which skills each one has, their schedules, whether the Anthropic and OpenRouter keys are loaded, and which Discord bots have tokens. Schedules fire from the **worker** process group. Force one on Fly: `fly ssh console -a re-ai-operator-bootcamp --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`. `GET /threads/{thread_id}` shows the tasks on a thread.

---

## Zip for classmates

```powershell
.\scripts\pack.ps1
```

Recipients open `START_HERE.md`.
