# Real Estate AI Operator Bootcamp — API keys & secrets

**Rule:** never commit secrets to git. Everything reads from **environment variables**: local `.env` (gitignored) or **Fly secrets** in production.

---

## Where things live

| Place | What belongs there | What does **not** |
|-------|--------------------|-------------------|
| **Fly secrets** / **`.env`** | API keys, bot tokens, `DATABASE_URL` | Business data |
| **Supabase Postgres** | Tasks and events (the task bus) | API keys |
| **Skill folders** | `SKILL.md` + scripts that read `os.environ[...]` | Hardcoded keys |

---

## Every secret in use

| Env var | Used by | Notes |
|---------|---------|-------|
| `ANTHROPIC_API_KEY` | Every agent reply; default + fallback model | From [platform.claude.com](https://platform.claude.com) → API Keys |
| `OPENROUTER_API_KEY` | Skill-level models picked by A/B test ([`reference/models.md`](../reference/models.md)) | From [openrouter.ai/keys](https://openrouter.ai/keys) |
| `DISCORD_BOT_TOKEN_ATLAS` | Atlas bot (Discord only) | One Discord app per employee, Message Content Intent on: [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md) |
| `DISCORD_BOT_TOKEN_DIGGS` | Diggs bot | |
| `DISCORD_BOT_TOKEN_ROMA` | Roma bot | |
| `DISCORD_BOT_TOKEN_QUINN` | Quinn bot | |
| `SLACK_BOT_TOKEN` | Slack only: posting and reading as the team app | `xoxb-…` from **Install App**: [`HOW_TO_CREATE_THE_SLACK_APP.md`](HOW_TO_CREATE_THE_SLACK_APP.md) |
| `SLACK_APP_TOKEN` | Slack only: the Socket Mode connection | `xapp-…` App-Level Token with `connections:write` |
| `DATASIFT_API_KEY` | Every DataSift skill (Diggs `datasift-record-lookup`, Roma `lead-management-kpi-qa`) | DataSift Open API key. `REISIFT_API_KEY` is read only as a legacy fallback. |
| `DATABASE_URL` | Cloud task bus | Supabase Database URI. Omit locally. |

## Settings (not secret)

| Env var | Default | What it does |
|---------|---------|--------------|
| `MEMORY_BUS` | `0` | `1` = in-process task bus (local). Also on automatically when `DATABASE_URL` is unset. |
| `CHAT_PLATFORM` | `discord` | `discord` or `slack`. Channel names live in [`channels.yaml`](../channels.yaml), not here ([`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md)) |
| `CHAT_DEBOUNCE_SECONDS` | `4` | Quiet period before an agent answers a burst of messages |
| `CHAT_HISTORY_MESSAGES` | `20` | Earlier channel messages each agent sees |
| `AGENT_MODEL` | `claude-sonnet-4-6` | Fallback when an `agent.yaml` has no `model` |
| `CHAT_MAX_TOKENS` | `1200` | Max reply length per Anthropic call |
| `CHAT_MAX_TOOL_ROUNDS` | `4` | Tool calls allowed per message (agents with skills) |

---

## DataSift key

1. In DataSift, create or copy an **Open API key**.
2. Paste it into `.env` after `DATASIFT_API_KEY=`. Cloud: send it to Fly with [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) step 3.
3. Header format and endpoints: [`reference/datasift-api.md`](../reference/datasift-api.md) and https://developers.datasift.ai/ (always check the portal for fresh info).

One key for the whole team. New DataSift skills for any agent reuse `DATASIFT_API_KEY` — don't create per-agent copies.

---

## Adding a skill that needs a new key

1. Name the env var in that skill's `SKILL.md` under **Required secret(s)**.
2. Add a row to the table above (name only, never the value).
3. Add an empty line for it in `.env.example`.
4. Set it in `.env`, and on Fly without printing it ([`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md) step 10).
5. The script reads `os.environ["NEW_KEY"]`.

---

## Local `.env`

```bash
MEMORY_BUS=1
ANTHROPIC_API_KEY=
CHAT_PLATFORM=discord          # or slack
DISCORD_BOT_TOKEN_ATLAS=       # Discord: one per employee
DISCORD_BOT_TOKEN_DIGGS=
DISCORD_BOT_TOKEN_ROMA=
DISCORD_BOT_TOKEN_QUINN=
SLACK_BOT_TOKEN=               # Slack: these two instead
SLACK_APP_TOKEN=
DATASIFT_API_KEY=
OPENROUTER_API_KEY=
```

## Fly secrets

Send everything in `.env` to Fly in one go, without typing or printing a key: [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) step 3. It skips `MEMORY_BUS` and sets it to `0` on Fly. Check with `fly secrets list -a <your-app>`, which shows names only.

The `worker` process needs Anthropic, DataSift, the chat tokens (to post replies), and the DB. The `chat` process needs `CHAT_PLATFORM`, the chat tokens, and the DB. Setting all secrets app-wide covers both.
