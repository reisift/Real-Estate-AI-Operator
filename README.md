# Real Estate AI Operator

Hire five AI employees — **Atlas, Diggs, Reed, Roma, Quinn** — talk to them in Discord (or Slack), and give them jobs against your **DataSift** account. Clone the repo, fill `.env`, say `hello world`, and the team is online. No reprogramming.

Text chat is the required path. **Voice is optional**, and today it is a Discord voice channel. Leave the ElevenLabs lines blank and the team still chats. The steps are [`guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md). Slack has no voice room this gateway can join.

| Employee | Job today |
|---|---|
| **Atlas** | Market analysis (weather, counts, unique buyers, value band, Demand Score, farm rank, buy box, closed-deal and leads overlays), SiftMap, and `doors-to-deal` on request. |
| **Diggs** | Research. Live: `datasift-record-lookup` (read-only property record). |
| **Reed** | Prospecting conversations and practice, in text or by invitation in Discord voice. |
| **Roma** | Comps, rehab, buyer lists, quick and full underwrites, `lead-management-kpi-qa` every morning at 8:54 AM ET in `#roma`, and Friday 3:00 PM ET Lead Management / Acquisitions hygiene. |
| **Quinn** | Systems design and account workflows. |

**Claude Sonnet 5.5** handles conversation, coordination and fallback. ElevenLabs handles speech. A skill's A/B winner can write its text or scheduled summary ([`reference/models.md`](reference/models.md)). Every employee has shared DataSift reads and previews. Shared access cannot commit a CRM change. Only Roma's installed comps, rehab and underwrite skills can post their own generated reports, on a direct request for that skill and property. Delegating work doesn't grant write or spending permission.

**Layers:** agent → skill → Python script. Bolt-on **apps** (SMS, scrapers) are separate machines, not skills. Full map: [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md). Skills are **DataSift-first** — optional vendor APIs are documented in the skill, not required to run.

**New here?** Open [`START_HERE.md`](START_HERE.md), then paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md) into your AI. Discord first. Slack second. One Fly app when you go to the cloud — add machines on that app, do not create a second Fly project.

---

## Setup

1. Open [`START_HERE.md`](START_HERE.md). Clone with Git in your IDE (no GitHub CLI).
2. Paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md). Agents always load [`brain/datasift/`](brain/datasift/).
3. `copy .env.example .env` (Windows) or `cp .env.example .env` (Mac). Fill **Core** + **Communication**.
4. `python scripts/verify_setup.py` — do the packages really load here? Then `python scripts/catalog_doctor.py` — are the keys filled in? Names only, never prints a value. Before the first start, `python scripts/verify_setup.py --launch` checks that `.env` and the employees are ready to run.
5. Invite all five Discord bots to `#general` (or the Slack app to every channel).
6. `python -m app.gateway` → `#general`: `how cool is DataSift`, then `hello world`, then your interview in `brain/interview.md`.

`requirements.txt` is the only file you install to get started. `requirements-voice.txt` is the optional Discord voice add-on, and Fly installs `requirements-cloud.txt` for you.

On Windows, as below. On a Mac it's the same with `python3 -m venv .venv`, `source .venv/bin/activate`, `cp .env.example .env` and `/` in the script paths.

```powershell
cd real-estate-ai-operator-agent-team
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python scripts\verify_setup.py
copy .env.example .env
python scripts\catalog_doctor.py
python -m app.gateway
```

Fill `.env`: `ANTHROPIC_API_KEY`, `CHAT_PLATFORM=discord` plus the five `DISCORD_BOT_TOKEN_*`, and `DATASIFT_API_KEY`. Keep `MEMORY_BUS=1` locally. Keys never go in chat — paste them into `.env` yourself. Fly: [`guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md`](guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md) sends `.env` through stdin without printing them.

---

## After Hello World

| Next | Where |
|---|---|
| Create a skill, then add it to an employee | [`guides/HOW_TO_CREATE_A_SKILL.md`](guides/HOW_TO_CREATE_A_SKILL.md), then [`guides/HOW_TO_ADD_A_SKILL.md`](guides/HOW_TO_ADD_A_SKILL.md) |
| Create an app the employees can call | [`guides/HOW_TO_CREATE_AN_APP.md`](guides/HOW_TO_CREATE_AN_APP.md) |
| Schedule a skill | [`guides/HOW_TO_SCHEDULE_A_SKILL.md`](guides/HOW_TO_SCHEDULE_A_SKILL.md) |
| Hire another employee | [`guides/HOW_TO_ADD_AN_AGENT.md`](guides/HOW_TO_ADD_AN_AGENT.md) |
| Optional: talk out loud in Discord | [`guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md) |
| Operator company facts | [`brain/`](brain/interview.md) |

New skills and employees start from [`templates/`](templates/) and follow the one checklist at the end of [`guides/HOW_TO_CREATE_A_SKILL.md`](guides/HOW_TO_CREATE_A_SKILL.md). Each employee's access to a skill (on or off, read only, paid limit) is set per employee in its `agent.yaml`; `python scripts/assignments.py` shows which employees a code change touched, and `accept` tests them.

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
  → app.gateway → Discord (one bot per agent) or Slack (one Socket Mode app)
  → app.inbox + channels.yaml → owner, conversation and pending questions
  → task bus (memory locally, Supabase in the cloud)
  → app.dispatcher → app.runner
       delegate: parallel written assignments → findings back to the owner
       hand_off: transfer an answer when requested
       "hello world": Atlas → Diggs → Reed → Roma → Quinn
  → stored answer → app.chat in the original channel/thread + active invited voice session

app.scheduler (dispatcher polls every 5 s; checks due schedules every 20 s)
  → agents/*/agent.yaml schedules: once per day, claimed in kv_state
```

Test skills without chat:

```powershell
python agents\diggs\.claude\skills\datasift-record-lookup\scripts\lookup.py "606 W Yukon St, Tampa, FL"
python agents\roma\.claude\skills\lead-management-kpi-qa\scripts\kpi_qa.py
python scripts\run_schedule_now.py --list
```

---

## Discord (first)

One Discord application per employee. API: https://docs.discord.com/developers/reference

1. [Discord Developer Portal](https://discord.com/developers/applications) → New Application five times: Atlas, Diggs, Reed, Roma, Quinn.
2. Each app → **Bot** → Reset Token. Turn on **Message Content Intent**.
3. OAuth2 → scope `bot`. Permissions integer `70643726273600` covers replies, reactions, and files in existing threads. Invite all five.
4. Channels `#atlas`, `#diggs`, `#reed`, `#roma`, `#quinn` (that bot only) and `#general` (every bot). Room names: `channels.yaml`.

Profile pictures: `avatars/*.png`. Set them on each Discord bot in the Developer Portal if you want.

**One owner per job.** In `#general`, say `Atlas, analyze this property. Have Roma run comps and Diggs check our record.` Atlas combines their findings. Unnamed work defaults to the lead in `channels.yaml`. Ask for a discussion to hear from the group. Follow-ups stay with the same person and channel or thread. See [channel routing](guides/HOW_TO_SET_UP_CHANNELS.md).

**Voice (optional).** Join a voice channel. Type `Atlas and Roma, join me on voice` in the text channel where you want results. One listener and one speaker coordinate the room. Ordinary answers stay in voice unless you say or type `chat copies on` for this call. `Chat copies off` stops the copies. Reports and files still go to chat.

Ask a question mid-report; it gets priority. `Stop talking` cuts audio, not the task. Type `Everyone, leave voice` to disconnect. See [voice controls](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md).

## Slack (second)

One app, Socket Mode. Posts as each agent's `display_name` and `icon`. Set `CHAT_PLATFORM=slack`, `SLACK_BOT_TOKEN`, `SLACK_APP_TOKEN`. Guide: [`guides/HOW_TO_CREATE_THE_SLACK_APP.md`](guides/HOW_TO_CREATE_THE_SLACK_APP.md).

---

## Cloud: one Fly app

Supabase for the task bus. Fly for three machines on **one** app: `web`, `worker`, `chat`. With Discord and Postgres, the `chat` supervisor restarts an individual stalled bot. Accepted tasks stay with the worker and database. The bots still share one VM. Local memory mode runs in one process and is not durable.

**Upgrading?** Follow the [shared-work upgrade](guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md#existing-installations-shared-work-upgrade) before pushing or deploying. Apply the schema first and don't mix old and new workers.

```bash
fly auth login
fly apps create <your-app>
# send .env without printing keys — see guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md
fly deploy --remote-only --ha=false -a <your-app>
fly scale count web=1 worker=1 chat=1 -a <your-app>
curl https://<your-app>.fly.dev/health
```

`/health` lists configured agents, skills, schedules and key presence. It doesn't prove a live Discord connection. Check `fly logs -a <your-app>` for each bot. Force Roma's report: `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`.

---

## Sharing

```text
git clone https://github.com/reisift/Real-Estate-AI-Operator.git
```

Or `python scripts/pack.py` for a zip with no `.env`.
