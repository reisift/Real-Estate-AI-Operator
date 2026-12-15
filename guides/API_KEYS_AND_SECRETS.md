# API keys & secrets

**Rule:** never commit secrets to git. Everything reads from **environment variables**: local `.env` (gitignored) or **Fly secrets** in production. Never paste a key into chat.

Check which names are filled in, without printing values:

```text
python scripts/catalog_doctor.py
```

---

## Where things live

| Place | What belongs there | What does **not** |
|-------|--------------------|-------------------|
| **Fly secrets** / **`.env`** | API keys, bot tokens, `DATABASE_URL` | Business data |
| **Supabase Postgres** | Tasks and events (the task bus) | API keys |
| **Skill folders** | `SKILL.md` + scripts that read `os.environ[...]` | Hardcoded keys |
| **`brain/`** | Company facts the agents may read | Keys |

`.env.example` is split into **Core**, **Communication**, **Skills**, and **Apps**. Fill Core and Communication to boot. Leave Skills and Apps blank until you need them.

---

## Core

| Env var | Used by | Notes |
|---------|---------|-------|
| `ANTHROPIC_API_KEY` | Every agent reply; default + fallback model | From [platform.claude.com](https://platform.claude.com) → API Keys |
| `OPENROUTER_API_KEY` | Skill-level models picked by A/B test ([`reference/models.md`](../reference/models.md)) | Optional for Hello World; create before class cloud / A/B work |
| `OPENROUTER_DATA_COLLECTION` | OpenRouter provider policy | Default `deny` (only providers that don't store/train on prompts). Set `allow` only if you must. |
| `DATASIFT_API_KEY` | Diggs `datasift-record-lookup`, Roma `lead-management-kpi-qa` | DataSift Open API key |
| `REISIFT_API_KEY` | Some older skill scripts still read this name | Same Open API key. Put it in both names |
| `DATABASE_URL` | Cloud task bus | Supabase URI. Omit locally |
| `MEMORY_BUS` | Local vs cloud bus | `1` locally; Fly sets `0` |

## Communication

| Env var | Used by | Notes |
|---------|---------|-------|
| `CHAT_PLATFORM` | Gateway | `discord` (first) or `slack` |
| `DISCORD_BOT_TOKEN_ATLAS` … `_QUINN`, plus `_REED` | Discord bots | One Discord app per employee |
| `SLACK_BOT_TOKEN` | Slack posting | `xoxb-…` |
| `SLACK_APP_TOKEN` | Slack Socket Mode | `xapp-…` with `connections:write` |
| `ELEVENLABS_API_KEY` | The voice on an agent that already lives in this repo | [elevenlabs.io](https://elevenlabs.io) → API keys. Restrict it: Text to Speech Access, Speech to Text Access, Voices Read. ElevenAgents stays No Access. Steps: [`HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](HOW_TO_GIVE_AN_AGENT_A_VOICE.md). Optional. Text chat works without it |
| `ELEVENLABS_VOICE_ID` | Default voice for every employee | Voices → the voice → ID |
| `ELEVENLABS_VOICE_ID_REED` | Reed's own voice | Optional. Empty means he uses the default. Set it for a different premade or a voice you trained. Same pattern later: `_ATLAS`, `_DIGGS`, `_ROMA`, `_QUINN` |

## Skills (optional)

| Env var | Used by | Notes |
|---------|---------|-------|
| `GOOGLE_PERSONAL_CLIENT_ID` | One-off email from the operator's Gmail | Google Cloud OAuth client id. Scope `gmail.send` |
| `GOOGLE_PERSONAL_CLIENT_SECRET` | Same | OAuth client secret |
| `GOOGLE_PERSONAL_REFRESH_TOKEN` | Same | From a one-time browser sign-in |

Never send email without a human OK. One message, from their mailbox. Not a campaign product.

Phone scores use one key: `TRESTLE_API_KEY`. There is no separate free Trestle key.

Optional vendor keys (only when a skill you install asks for them — property facts come from DataSift, not a second address vendor): `OPENWEBNINJA_API_KEY`, `TRESTLE_API_KEY`, `SMARTSKIP_EMAIL`, `SMARTSKIP_PASSWORD`, `TRACERFY_API_KEY`, `ENFORMION_AP_NAME`, `ENFORMION_AP_PASSWORD`, `SERPAPI_KEY`, `SERPER_API_KEY`.

## Apps (optional, not wired)

`TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` are the text integration we show. A person approves every send. County-pull keys (`FIRECRAWL_API_KEY`, `SCRAPFLY_KEY`, `CAPTCHA_API_KEY`) stay blank until a student is pulling their own county site.

Do not add Smarty, Instantly, ZeroBounce, Ancestry, Dropbox, or a Tennessee notice login. Address and property facts are DataSift. Each county's notice source is that operator's scraper app, not a shared subscription.

## Settings (not secret)

| Env var | Default | What it does |
|---------|---------|--------------|
| `CHAT_DEBOUNCE_SECONDS` | `4` | Quiet period before an agent answers a burst |
| `CHAT_HISTORY_MESSAGES` | `20` | Earlier channel messages each agent sees |
| `AGENT_MODEL` | `claude-sonnet-4-6` | Fallback when an `agent.yaml` has no `model` |
| `CHAT_MAX_TOKENS` | `1200` | Max reply length per Anthropic call |
| `CHAT_MAX_TOOL_ROUNDS` | `4` | Tool calls allowed per message |

---

## DataSift key

1. In DataSift, create or copy an **Open API key**.
2. Paste it into `.env` after `DATASIFT_API_KEY=` and again after `REISIFT_API_KEY=`.
3. Cloud: send it to Fly with [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) step 3.
4. Docs: [`reference/datasift-api.md`](../reference/datasift-api.md) and https://developers.datasift.ai/

One key for the whole team. Do not create per-agent copies.

---

## Adding a skill that needs a new key

1. Name the env var in that skill's `SKILL.md` under **Required secret(s)**.
2. Add a row to this file (name only).
3. Add an empty line in `.env.example` under Skills.
4. Set it in `.env`, and on Fly without printing it.
5. The script reads `os.environ["NEW_KEY"]`.

---

## Fly secrets

Send everything in `.env` to Fly in one go, without typing or printing a key: [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) step 3. It skips `MEMORY_BUS` and sets it to `0` on Fly. Check with `fly secrets list -a <your-app>`, which shows names only.

The `worker` process needs Anthropic, DataSift, the chat tokens, and the DB. The `chat` process needs `CHAT_PLATFORM`, the chat tokens, and the DB. Setting all secrets app-wide covers both.
