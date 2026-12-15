# Real Estate AI Operator

Hire five AI employees — **Atlas, Diggs, Reed, Roma, Quinn** — talk to them in Discord (or Slack), and give them jobs against your **DataSift** account. Clone the repo, fill `.env`, say `hello world`, and the team is online. No reprogramming.

Text chat is the required path. **Voice is optional**, and today it is a Discord voice channel. Leave the ElevenLabs lines blank and the team still chats. The steps are [`guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md). Slack has no voice room this gateway can join.

| Employee | Job today |
|---|---|
| **Atlas** | Analysis. Blank slate until you add a skill. |
| **Diggs** | Research. Live: `datasift-record-lookup` (read-only property record). |
| **Reed** | Prospecting conversations. Blank slate until you add a skill. Practice is in chat, or out loud in his Discord voice channel if you turned voice on. |
| **Roma** | Sales. Live: `lead-management-kpi-qa` every morning at 8:54 AM ET in `#roma`. |
| **Quinn** | Operations. Blank slate until you add a skill. |

Agents chat on **Anthropic**. After a skill runs, the skill's A/B-picked model writes the reply ([`reference/models.md`](reference/models.md)). DataSift is the core system the team is built on.

**Layers:** agent → skill → Python script. Bolt-on **apps** (SMS, scrapers) are separate machines, not skills. Full map: [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md). Skills are **DataSift-first** — optional vendor APIs are documented in the skill, not required to run.

**New here?** Open [`START_HERE.md`](START_HERE.md), then paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md) into your AI. Discord first. Slack second. One Fly app when you go to the cloud — add machines on that app, do not create a second Fly project.

---

## Setup

1. Open [`START_HERE.md`](START_HERE.md). Clone with Git in your IDE (no GitHub CLI).
2. Paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md). Agents always load [`brain/datasift/`](brain/datasift/).
3. `copy .env.example .env` (Windows) or `cp .env.example .env` (Mac). Fill **Core** + **Communication**.
4. `python scripts/catalog_doctor.py` — names only, never prints a value.
5. Invite all five Discord bots to `#general` (or the Slack app to every channel).
6. `python -m app.gateway` → `#general`: `how cool is DataSift`, then `hello world`, then your interview in `brain/interview.md`.

```powershell
cd real-estate-ai-operator-agent-team
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python scripts\catalog_doctor.py
python -m app.gateway
```

Fill `.env`: `ANTHROPIC_API_KEY`, `CHAT_PLATFORM=discord` plus the five `DISCORD_BOT_TOKEN_*`, and `DATASIFT_API_KEY` (put the same key in `REISIFT_API_KEY` if you will use the catalog). Keep `MEMORY_BUS=1` locally. Keys never go in chat — paste them into `.env` yourself. Fly: [`guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md`](guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md) sends `.env` through stdin without printing them.

---

## After Hello World

| Next | Where |
|---|---|
| Create a skill, then add it to an employee | [`guides/HOW_TO_CREATE_A_SKILL.md`](guides/HOW_TO_CREATE_A_SKILL.md), then [`guides/HOW_TO_ADD_A_SKILL.md`](guides/HOW_TO_ADD_A_SKILL.md) |
| Schedule a skill | [`guides/HOW_TO_SCHEDULE_A_SKILL.md`](guides/HOW_TO_SCHEDULE_A_SKILL.md) |
| Hire another employee | [`guides/HOW_TO_ADD_AN_AGENT.md`](guides/HOW_TO_ADD_AN_AGENT.md) |
| Optional: talk out loud in Discord | [`guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md) |
| Operator company facts | [`brain/`](brain/interview.md) |

Build skills against the DataSift API first (market, comps, lists, reports). Optional enrichments (Zillow, etc.) belong in the skill as opt-in, not as required keys. Do not duplicate Roma’s 8:54 report. SMS, dialer, and county scrapers are apps (separate machines), not skills — not wired yet. A person still approves every text send.

---

## Docs

- [`START_HERE.md`](START_HERE.md) — human tutorial
- [`STARTER_PROMPT.md`](STARTER_PROMPT.md) — paste into your AI
- [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md) — agent / skill / script / app
- [`guides/`](guides/README.md) — one guide per task
- [`guides/API_KEYS_AND_SECRETS.md`](guides/API_KEYS_AND_SECRETS.md) — every key, Fly via stdin

- [`AGENTS.md`](AGENTS.md) — AI entry point
- [`reference/`](reference/README.md) — DataSift API, models, cost savings

---

## How it runs

```text
Discord or Slack (CHAT_PLATFORM)
  → app.gateway → discord_gateway (one bot per agent) or slack_gateway (one Socket Mode app)
  → app.inbox + channels.yaml → which agent answers
  → task bus (memory locally, Supabase in the cloud)
  → app.dispatcher → app.runner
       chat: Anthropic + installed skill tools + hand_off
       after a tool runs, the skill's model writes the reply
       "hello world": Atlas → Diggs → Reed → Roma → Quinn
  → reply as that agent via app.chat

app.scheduler (inside the dispatcher, every 20 s)
  → agents/*/agent.yaml schedules: once per day, claimed in kv_state
```

Test skills without chat:

```powershell
python agents\diggs\.claude\skills\datasift-record-lookup\scripts\lookup.py "606 W Yukon St, Tampa, FL"
python agents\roma\.claude\skills\lead-management-kpi-qa\scripts\kpi_qa.py --csv flagged.csv
python scripts\run_schedule_now.py --list
```

---

## Discord (first)

One Discord application per employee. API: https://docs.discord.com/developers/reference

1. [Discord Developer Portal](https://discord.com/developers/applications) → New Application five times: Atlas, Diggs, Reed, Roma, Quinn.
2. Each app → **Bot** → Reset Token. Turn on **Message Content Intent**.
3. OAuth2 → scope `bot`. Permissions integer `70643726273536` (optional threads: `70678086011904`). Invite all five.
4. Channels `#atlas`, `#diggs`, `#reed`, `#roma`, `#quinn` (that bot only) and `#general` (every bot). Room names: `channels.yaml`.

Profile pictures: `avatars/*.png`. Set them on each Discord bot in the Developer Portal if you want.

**Voice (optional).** A voice channel named after the employee (`#reed`, `#atlas`, and the same for the others) is that employee's room. They sit in it when the gateway is running and ElevenLabs is filled in. Text chat does not use those channels. Slack has no equivalent. Guide: [`guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md).

## Slack (second)

One app, Socket Mode. Posts as each agent's `display_name` and `icon`. Set `CHAT_PLATFORM=slack`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`. Guide: [`guides/HOW_TO_CREATE_THE_SLACK_APP.md`](guides/HOW_TO_CREATE_THE_SLACK_APP.md).

---

## Cloud: one Fly app

Supabase for the task bus. Fly for three machines on **one** app: `web`, `worker`, `chat`. Later apps (SMS, scraper) are more machines on that same app, each with their own `requirements.txt` — not a second Fly project.

```bash
fly auth login
fly apps create <your-app>
# send .env without printing keys — see guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md
fly deploy --ha=false -a <your-app>
fly scale count web=1 worker=1 chat=1 -a <your-app>
curl https://<your-app>.fly.dev/health
```

`/health` lists agents, skills, schedules, and which key *names* are loaded. Force Roma's report: `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`.

---

## Sharing

```text
git clone https://github.com/reisift/AI-Operator.git
```

Or `python scripts/pack.py` for a zip with no `.env`.
