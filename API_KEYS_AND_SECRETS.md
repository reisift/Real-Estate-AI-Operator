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
| `OPENROUTER_API_KEY` | Skill-level models picked by A/B test ([`reference/models.md`](reference/models.md)) | From [openrouter.ai/keys](https://openrouter.ai/keys) |
| `DISCORD_BOT_TOKEN_ATLAS` | Atlas bot | One Discord app per employee, Message Content Intent on |
| `DISCORD_BOT_TOKEN_DIGGS` | Diggs bot | |
| `DISCORD_BOT_TOKEN_ROMA` | Roma bot | |
| `DISCORD_BOT_TOKEN_QUINN` | Quinn bot | |
| `DISCORD_BOT_TOKEN_CANDYMAN` | Candyman bot | |
| `DATASIFT_API_KEY` | Every DataSift skill (Diggs `datasift-record-lookup`, Roma `lead-management-kpi-qa`) | DataSift Open API key. `REISIFT_API_KEY` is read only as a legacy fallback. |
| `DATABASE_URL` | Cloud task bus | Supabase Database URI. Omit locally. |

## Settings (not secret)

| Env var | Default | What it does |
|---------|---------|--------------|
| `MEMORY_BUS` | `0` | `1` = in-process task bus (local). Also on automatically when `DATABASE_URL` is unset. |
| `DISCORD_GENERAL_CHANNEL` | `general` | Shared room name |
| `DISCORD_AI_TEAM_CHANNEL` | `ai-team` | Second shared room name |
| `DISCORD_DEBOUNCE_SECONDS` | `4` | Quiet period before an agent answers a burst of messages |
| `DISCORD_HISTORY_MESSAGES` | `20` | Earlier channel messages each agent sees |
| `AGENT_MODEL` | `claude-sonnet-4-6` | Fallback when an `agent.yaml` has no `model` |
| `CHAT_MAX_TOKENS` | `1200` | Max reply length per Anthropic call |
| `CHAT_MAX_TOOL_ROUNDS` | `4` | Tool calls allowed per message (agents with skills) |

---

## DataSift key

1. In DataSift, create or copy an **Open API key**.
2. Local: `DATASIFT_API_KEY=...` in `.env`. Prod: `fly secrets set DATASIFT_API_KEY=... -a re-ai-operator-bootcamp`.
3. Header format and endpoints: [`reference/datasift-api.md`](reference/datasift-api.md) and https://developers.datasift.ai/ (always check the portal for fresh info).

One key for the whole team. New DataSift skills for any agent reuse `DATASIFT_API_KEY` — don't create per-agent copies.

---

## Adding a skill that needs a new key

1. Name the env var in that skill's `SKILL.md` under **Required secret(s)**.
2. Add a row to the table above (name only, never the value).
3. Add an empty line for it in `.env.example`.
4. Set it in `.env` and `fly secrets set NEW_KEY=...`.
5. The script reads `os.environ["NEW_KEY"]`.

---

## Local `.env`

```bash
MEMORY_BUS=1
ANTHROPIC_API_KEY=
DISCORD_BOT_TOKEN_ATLAS=
DISCORD_BOT_TOKEN_DIGGS=
DISCORD_BOT_TOKEN_ROMA=
DISCORD_BOT_TOKEN_QUINN=
DISCORD_BOT_TOKEN_CANDYMAN=
DATASIFT_API_KEY=
```

## Fly secrets

```bash
fly secrets set \
  DATABASE_URL="postgresql://..." \
  MEMORY_BUS=0 \
  ANTHROPIC_API_KEY="sk-ant-..." \
  DATASIFT_API_KEY="..." \
  DISCORD_BOT_TOKEN_ATLAS="..." \
  DISCORD_BOT_TOKEN_DIGGS="..." \
  DISCORD_BOT_TOKEN_ROMA="..." \
  DISCORD_BOT_TOKEN_QUINN="..." \
  DISCORD_BOT_TOKEN_CANDYMAN="..." \
  -a re-ai-operator-bootcamp
```

The `worker` process needs Anthropic, DataSift, Discord tokens (to post replies), and the DB. The `discord` process needs the Discord tokens and the DB. Setting all secrets app-wide covers both.
