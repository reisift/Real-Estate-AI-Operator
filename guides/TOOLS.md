# The tools, in plain English

Every product this project uses: what it is, what it does here, and roughly what it costs. Prices are approximate as of December 2026 and change often, so check each site.

---

## The big picture

```text
You type in Discord or Slack
   → your AI employees (this code) read the message
   → they think using Claude (Anthropic API key) or a cheaper model (OpenRouter)
   → they pull data from DataSift
   → they reply in the same chat

Where the code runs:  your computer (to start)  or  Fly.io (24/7 in the cloud)
Where the to-do list lives:  memory (on your computer)  or  Supabase (in the cloud)

How you build and change it:  an AI coding assistant (Claude Code or Cursor) that edits these files for you
```

---

## Things the AI employees use

### DataSift
**What:** your CRM, where your leads, properties, owners, tasks and boards live.
**Here:** Diggs looks up property records. Roma runs the daily Lead Management KPI and QA report. Both are **read-only**, so nothing in your account gets changed. New skills should use DataSift as the **primary** data source (market, comps, lists, pipelines); other vendor APIs are optional extras.
**Account:** your DataSift account → create an **Open API key**. That's `DATASIFT_API_KEY`.
**Docs:** [developers.datasift.ai](https://developers.datasift.ai/)

### Discord
**What:** a free chat app, like Slack.
**Here:** it's the office. Each employee is a separate Discord **bot** with its own channel (`#atlas`, `#diggs`, `#reed`, `#roma`, `#quinn`), and they all share `#general`.
**Account:** free. You create a server, then make five bot "applications" in the [Developer Portal](https://discord.com/developers/applications). Each bot gives you a token (`DISCORD_BOT_TOKEN_ATLAS`, and so on).
**Cost:** free. Hearing an employee in a voice channel is [`HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](HOW_TO_GIVE_AN_AGENT_A_VOICE.md) (ElevenLabs speaks; the bot joins). That is optional.

### Slack (instead of Discord)
**What:** the chat app many businesses already use for work.
**Here:** same office, different building. One Slack **app** called AI Team posts as each employee with their own name and icon, in the same channels. Pick Slack or Discord during setup (`CHAT_PLATFORM`), not both.
**Account:** a workspace where you can add apps (your company's, or a free one at [slack.com](https://slack.com)). You create the app from a pasted manifest and copy two tokens: [`HOW_TO_CREATE_THE_SLACK_APP.md`](HOW_TO_CREATE_THE_SLACK_APP.md).
**Cost:** the free Slack plan works; it only keeps 90 days of history.

### Anthropic API (Claude)
**What:** the company that makes Claude. The **API** is how a program (not a person) talks to Claude.
**Here:** every employee thinks and writes with Claude. This is the default brain and the backup brain.
**Account:** [platform.claude.com](https://platform.claude.com) → API Keys. That's `ANTHROPIC_API_KEY`. You prepay credits.
**Cost:** pay per use. A chat reply is usually 1–5 cents. $10 of credit lasts a long time while you're testing.

> **The API key is not your Claude subscription.** Your Claude Pro or Max plan is for *you* chatting with Claude, including Claude Code. The API key is for the *bots*. They're billed separately, and you need both.

### OpenRouter (optional)
**What:** one account that gives you access to hundreds of AI models from many companies.
**Here:** after a skill runs, a cheaper model writes the reply, picked by an A/B test against Claude. Today that saves 96–97% on the skill step ([`reference/cost-savings.md`](../reference/cost-savings.md)). Without this key, everything runs on Claude and still works. Skill calls default to providers that don't store or train on prompts (`OPENROUTER_DATA_COLLECTION=deny`).
**Account:** [openrouter.ai/keys](https://openrouter.ai/keys). That's `OPENROUTER_API_KEY`. When you create the key, **don't set an expiry**, or the savings stop when it runs out.
**Cost:** pay per use, usually fractions of a cent per reply.

### Google (optional, for skills you build)
**What:** Gmail and Google Calendar via a personal OAuth client.
**Here:** good first custom skills — inbox sweep, morning brief. Env names: `GOOGLE_PERSONAL_CLIENT_ID`, `GOOGLE_PERSONAL_CLIENT_SECRET`, `GOOGLE_PERSONAL_REFRESH_TOKEN`. Read-only until a human OK's any send.
**Account:** Google Cloud OAuth client + a one-time browser refresh token.

### Artificial Analysis
**What:** a free website that ranks AI models on quality, speed and price.
**Here:** it's where we look up the candidate model for each new skill before A/B testing it ([`reference/models.md`](../reference/models.md)). Nothing to install or sign up for.
**Site:** [artificialanalysis.ai](https://artificialanalysis.ai/models)

---

## Where it runs (cloud, optional)

On your computer, the whole team runs from one terminal window. It stops when you close that window or your computer sleeps. To run it 24/7, you need these two:

### Supabase
**What:** a hosted database (Postgres).
**Here:** the team's shared to-do list. Every chat message becomes a "task" row that a worker picks up, so nothing gets lost if a machine restarts. It also remembers that Roma already posted today's report.
**Setup:** create a project, then run `supabase/schema.sql` once. Your AI can do this for you through the Supabase connection (MCP) your setup guide adds.
**Cost:** the free tier is plenty.

### Fly.io
**What:** a hosting company that runs your code on its servers.
**Here:** it runs three small machines: `web` (a health-check page), `worker` (the employees and the daily schedule) and `chat` (Discord or Slack gateway, from `CHAT_PLATFORM`).
**Setup:** [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md). Install the `fly` command (see [`START_HERE.md`](../START_HERE.md)), run `fly auth login`, then deploy. Your keys go into **Fly secrets**, never into the code. One Fly app for the whole team — add machines later for SMS/scrapers; do not create a second Fly project.
**Cost:** about $15–20 a month for the three machines. Needs a credit card.

---

## The AI coding assistant (how you build it)

You don't write code. You tell an AI assistant what you want, and it reads and edits the files in this folder and runs the commands. Pick one ([`START_HERE.md`](../START_HERE.md) → Tools):

| Tool | What it is | Cost |
|---|---|---|
| **VS Code + Claude Code extension** (recommended) | Free code editor from Microsoft, with Anthropic's Claude Code built into a side panel. | VS Code is free. Claude Code needs Claude Pro (about $20/mo) or higher. |
| **Claude desktop app → Code tab** | The Claude app you may already have. The **Code** tab is Claude Code with no editor around it. | Claude Pro or higher |
| **Cursor** | A code editor with AI built in, based on VS Code. | Free tier; Pro about $20/mo |

All three read `AGENTS.md` in this folder (`CLAUDE.md` points there). That file tells the AI how this project works and what not to break.

### MCP: plugging the AI into your accounts
**What:** MCP (Model Context Protocol) lets your AI coding assistant use outside services directly. With Supabase connected, you can say "run the schema on my Supabase project" and it does it. You don't copy and paste SQL.
**Here:** this folder ships with Supabase and Fly already listed in `.mcp.json`, which every form of Claude Code reads. Cursor users paste the same two lines into Cursor's settings ([`SETUP_CURSOR.md`](SETUP_CURSOR.md)). Each person signs in with their **own** account the first time, through a browser window. No keys are stored in these files.
- **Supabase MCP:** creates tables, runs SQL, checks logs.
- **Fly MCP:** checks app status, logs and machines. Deploying still uses the `fly` command in the terminal, which your AI runs for you.

---

## The pieces inside this folder

Full map: [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md).

| Thing | What it is |
|---|---|
| **Python** | The programming language this project is written in. You install it once. |
| **`.env`** | A file on your computer that holds your keys. It never gets shared or uploaded. You make it from `.env.example`. |
| **Agent** (`agents/<name>/`) | One employee: name, role, personality, channel. |
| **Skill** (`Skills/<name>/`) | One job an employee knows how to do. Built from `SKILL.md` + a tool adapter + a Python script. [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md), then [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md) |
| **Script** | Plain Python under `Skills/<skill>/scripts/` that does the work (usually DataSift). |
| **App** | One function, not a skill. The phone is `SiftStack/apps/SiftPhone`. SMS and the county scraper are still one folder each. |
| **Schedule** | A skill that runs on its own at a set time, like Roma's report every morning. Set in `agents/<name>/agent.yaml`. |
| **`brain/`** | Your company facts (from the interview). Agents read filled pages and save a fact an authorized operator explicitly asks to keep via `update_brain`. Their own conclusions go through `propose_lesson` for review (saved in the cloud key/value store). |
| **`AGENTS.md`** | Instructions for the AI coding assistant. Each agent also has `agents/<name>/CLAUDE.md` (that employee's job description). |
