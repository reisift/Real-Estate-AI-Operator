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
| `ANTHROPIC_API_KEY` | Sonnet 5.5 for agent chat, voice replies, routing, A/B baseline and skill fallback | From [platform.claude.com](https://platform.claude.com) → API Keys |
| `OPENROUTER_API_KEY` | A/B-selected written skill replies ([model rules](../reference/models.md)) | Skill results and conversation context can go to OpenRouter and the routed provider. Leave blank for Anthropic-only replies. Required for OpenRouter benchmarks. |
| `DATASIFT_API_KEY` | Shared account reads and authorized specialist operations | One DataSift Open API key. The application restricts which installed skills may write. |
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

Only older catalog scripts use SMARTSKIP_EMAIL and SMARTSKIP_PASSWORD. Diggs uses the SmartSkip API key.

For [Multi Skip Trace and Score](SKIP_TRACE_PROVIDERS.md), configure SKIP_TRACE_OPERATORS and only the services you use. The rates are operator-supplied estimates in USD. Set SMARTSKIP_USD_PER_SEARCH, DIRECTSKIP_USD_PER_SEARCH or TRESTLE_USD_PER_PHONE with the corresponding key. Leave them blank to keep those paid steps off.

Phone scores use one key: `TRESTLE_API_KEY`. There is no separate free Trestle key.

Optional vendor keys (only when a skill you install asks for them — property facts come from DataSift, not a second address vendor): `OPENWEBNINJA_API_KEY`, `TRESTLE_API_KEY`, `SMARTSKIP_KEY`, `DIRECTSKIP_API_KEY`, `TRACERFY_API_KEY`, `ENFORMION_AP_NAME`, `ENFORMION_AP_PASSWORD`, `SERPAPI_KEY`, `SERPER_API_KEY`.

## Apps (optional, not wired)

Each app gets its own URL and agent key on the employee `.env`, named `<APP>_URL` and `<APP>_API_KEY`. The skill imports `clients/<app>.py`. Build path: [`HOW_TO_CREATE_AN_APP.md`](HOW_TO_CREATE_AN_APP.md).

`TWILIO_ACCOUNT_SID` and `TWILIO_AUTH_TOKEN` are the text integration we show. A person approves every send. County-pull keys (`FIRECRAWL_API_KEY`, `SCRAPFLY_KEY`, `CAPTCHA_API_KEY`) stay blank until a student is pulling their own county site.

Do not add Smarty, Instantly, ZeroBounce, Ancestry, Dropbox, or a Tennessee notice login. Address and property facts are DataSift. Each county's notice source is that operator's scraper app, not a shared subscription.

## Settings (not secret)

`AGENT_MODEL` is pinned to `claude-sonnet-5-5` in `app/config.py`. Old `AGENT_MODEL` and `OPENROUTER_DATA_COLLECTION` environment values are ignored. OpenRouter requests require a [Zero Data Retention endpoint](https://openrouter.ai/docs/guides/features/zdr), no provider data collection and support for the requested parameters. Provider safety exceptions and your own logging settings still matter. If no provider qualifies, Sonnet gets the completed tool results.

| Env var | Default | What it does |
|---------|---------|--------------|
| `CHAT_DEBOUNCE_SECONDS` | `4` | Text grouping delay. A pending repeat doesn't push the first question back. |
| `CHAT_HISTORY_MESSAGES` | `20` | Recent delivered turns per operator and channel or thread. Outstanding assignments are tracked separately. |
| `CHAT_MAX_TOKENS` | `1200` | Chat reply target. Sonnet shares its output limit between thinking and text, so the app adds 4,096 tokens of headroom (512 for voice). |
| `OPENROUTER_REASONING_TOKENS` | `1500` | Extra output headroom for skill models that reason before answering |
| `CHAT_MAX_TOOL_ROUNDS` | `4` | Tool calls allowed per message |

---

## DataSift key

1. In DataSift, create or copy an **Open API key**.
2. Paste it into `.env` after `DATASIFT_API_KEY=`.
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
