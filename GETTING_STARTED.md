# Real Estate AI Operator Bootcamp — Getting Started

**AI agents:** read root [`CLAUDE.md`](CLAUDE.md) first. This file is the human walkthrough.

---

## What you're building

An **AI employee team** that works for you, the real estate operator. There are five employees, each a folder with its own identity and instructions, and each a separate Discord bot:

| Employee | Role | Today |
|----------|------|-------|
| **Atlas** | Analysis | Blank slate — chats via Anthropic |
| **Diggs** | Research | Chats + **looks up property records in your DataSift account** |
| **Roma** | Sales Assistant | Chats + **posts the Lead Management KPI and QA report in `#roma` every morning at 8:54** |
| **Quinn** | Operations | Blank slate |
| **Candyman** | Dispositions | Blank slate |

You grow them by adding **skills** one at a time (see [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md)), not by stuffing one giant prompt.

---

## What "done" looks like

| Milestone | You can… |
|-----------|----------|
| **Hello World** | Type `hello world` in `#general` → Atlas → Diggs → Roma → Quinn → Candyman introduce themselves |
| **Chat** | Talk to any agent in its own channel; it remembers the recent conversation |
| **First skill** | `look up 606 W Yukon St` in `#diggs` → Diggs pulls the DataSift record and summarizes it |
| **Scheduled skill** | 8:54 AM ET every day, Roma posts her summary, the dashboard and the flagged-records CSV in `#roma` (force it: `python scripts/run_schedule_now.py roma lead-management-kpi-qa`) |
| **Cloud** | Same thing running on Fly with Supabase as the task bus |

---

## Accounts you need

| Tool | Why |
|------|-----|
| **Cursor** | Build and run with Claude |
| **Anthropic API key** ([platform.claude.com](https://platform.claude.com)) | Every agent reply; default and fallback model |
| **OpenRouter API key** ([openrouter.ai](https://openrouter.ai/keys)) | Cheaper per-skill models picked by A/B test ([`reference/models.md`](reference/models.md)). Optional: without it skills run on Claude. |
| **Discord** server + five bot apps ([developer portal](https://discord.com/developers/applications)) | How you talk to the team |
| **DataSift** Open API key | Diggs's record lookup, Roma's daily report |
| **Supabase** + **Fly.io** (optional) | Cloud task bus + hosting |

Where each key goes: [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md).

---

## First session

1. Open this folder in Cursor.
2. `copy .env.example .env`, then paste your keys and tokens into `.env`. `.env` never leaves your machine (`.gitignore`, `.dockerignore` and `pack.ps1` all skip it).
3. Set up the five Discord bots — [`README.md`](README.md) → Discord setup.
4. `pip install -r requirements.txt`
5. `python -m app.discord_gateway` (runs the bots, the dispatcher and the scheduler in one process)
6. In Discord: `hello world` in `#general`, then `look up <an address you have in DataSift>` in `#diggs`.
7. Roma's report: `python scripts/run_schedule_now.py roma lead-management-kpi-qa` posts it in `#roma` now (the pull takes about 9 minutes). After that it runs on its own at 8:54 AM ET while the gateway or Fly worker is up.

Or paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md) into the Cursor Agent and let it walk you through.

---

## Doc index

| File | Purpose |
|------|---------|
| **GETTING_STARTED.md** (this) | What / outcome / accounts / first steps |
| **README.md** | Local run, Discord setup, Fly + Supabase |
| **API_KEYS_AND_SECRETS.md** | Where secrets go |
| **reference/** | DataSift rules (always check https://developers.datasift.ai/) and `models.md` (which model each skill runs on) |
| **HOW_TO_ADD_A_SKILL.md** | Create a skill and add it to an agent (and schedule it) |
| **ADDING_A_TEAM_MEMBER.md** | Add an employee, Hello World order, schedules |
| **TEAM.md** | Org chart every agent reads |
