# Troubleshooting

First move for anything: paste the error into your AI assistant and say "fix this, following AGENTS.md." Below are the common ones and what they mean. You do not need the GitHub CLI.

---

## Installing

| You see | Fix |
|---|---|
| `python is not recognized` / `command not found: python` | Python isn't installed or isn't on your PATH. Reinstall from python.org and tick **Add python.exe to PATH** (Windows). On Mac, try `python3` instead of `python`. Close and reopen the terminal afterwards. |
| `fly is not recognized` / `command not found: fly` | Close and reopen the terminal after installing the Fly CLI. Still missing? Rerun the install from [`START_HERE.md`](../START_HERE.md). |
| `.venv\Scripts\activate cannot be loaded because running scripts is disabled` (Windows) | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, answer `Y`, then try again. |
| `pip install` fails building a package | Your Python is too old. Check with `python --version` (needs 3.12 or newer). |

## Discord

| You see | Fix |
|---|---|
| Bot shows offline | The gateway isn't running (`python -m app.gateway`), or that bot's token in `.env` is wrong. Reset the token in the Developer Portal and paste it again. |
| Bot is online but never replies | Turn on **Message Content Intent** for that bot (Developer Portal → Bot), and make sure the bot was invited to that channel with **Read Message History**. |
| Only some employees introduce themselves on `hello world` | The missing ones have no token in `.env`, or weren't invited to the team chat. |
| Nobody answers in a channel | Check `channels.yaml` and the employee's `channel:` ([channel guide](HOW_TO_SET_UP_CHANNELS.md)). Give each listed bot permission to view and send. For a thread also allow sending in threads. |
| Bot online but missing from voice | Bots wait for invitations. Enter a voice room and type `Atlas, join me on voice` in the text channel. If a bot restarted, invite it again. |
| Want to change which spoken replies appear in chat? | Say `chat copies on`, `chat copies off` or `chat copies status`. You can also type it in the inviting channel or thread while in voice. Each new conversation starts with copies off. |
| A voice answer stopped | Say `say that again` to hear it without rerunning a lookup. Check the inviting channel for reports and files. `Stop talking` cuts speech, not the job. A new room doesn't pick up queued audio after a move. |
| A skill file doesn't show up | That bot needs **Attach Files** in the channel. |
| `PrivilegedIntentsRequired` / "requesting privileged intents" in the terminal | Message Content Intent is off on one of the bots. Turn it on in the Developer Portal → Bot. |

## Slack

| You see | Fix |
|---|---|
| `missing SLACK_BOT_TOKEN and SLACK_APP_TOKEN — sleeping` | Paste both tokens into `.env` ([`HOW_TO_CREATE_THE_SLACK_APP.md`](HOW_TO_CREATE_THE_SLACK_APP.md) step 2) and restart. |
| `invalid_auth` / `not_authed` | A token is wrong or was regenerated. `xoxb-` goes in `SLACK_BOT_TOKEN`, `xapp-` in `SLACK_APP_TOKEN`. |
| Connected, but nobody answers | The app isn't in that channel: type `/invite @AI Team` there. Also check the channel is in `channels.yaml` or someone's `channel:`. |
| `not_in_channel` / `channel_not_found` when posting | Invite the app to the channel. A scheduled report's `channel:` must be a channel the app is in. |
| `missing_scope` | Scopes changed in the manifest: **Install App** → **Reinstall to Workspace**. |
| Every message answered twice | Two copies are connected (your computer and Fly). Stop one. |
| Posts show as "AI Team" instead of the employee | `chat:write.customize` is missing. Add it under **OAuth & Permissions** and reinstall. |

## Keys

| You see | Fix |
|---|---|
| `401` / `authentication_error` from Anthropic | Wrong `ANTHROPIC_API_KEY`, or no credits left at platform.claude.com → Billing. |
| Replies work, but `/health` shows `openrouter_key: false`, or skills cost the same as Claude | `OPENROUTER_API_KEY` is missing or expired. Make a new key with **no expiry**. Locally, put it in `.env`. On Fly, push it again (README → Fly). |
| Diggs says DataSift rejected the request | Wrong or revoked `DATASIFT_API_KEY`. Make a new Open API key in DataSift. |

## Cloud (Supabase + Fly)

| You see | Fix |
|---|---|
| `fly deploy`: app not found / not authorized | The app name in `fly.toml` (or after `-a`) isn't one you created, or it's still `your-app-name`. Change `app =` in `fly.toml` to yours ([`MAKE_IT_YOURS.md`](MAKE_IT_YOURS.md)) and run `fly apps create <your-name>`. |
| Worker logs: missing `tasks`, `conversation_id` or `available_at` | The schema is missing or outdated. Review the [shared-work upgrade](HOW_TO_DEPLOY_TO_THE_CLOUD.md#existing-installations-shared-work-upgrade) before starting new workers. |
| Roma's report never posts on Fly | Check that the worker machine is running (`fly status`), that `/health` lists Roma's schedule, and that the `kv_state` table exists (it's in `schema.sql`). |
| Supabase or Fly MCP shows "needs auth" or "failed" | Sign in again: `/mcp` → Authenticate (Claude Code), or Settings → Tools & MCP (Cursor). Then restart the editor. |
| The AI can't see your Supabase project | You picked the wrong organization when signing in. Disconnect and sign in again, choosing the org your project is in. |

## GitHub

| You see | Fix |
|---|---|
| Red X on **Lint and project check** | Open the run and read the failed step. `scripts/check.py` says exactly what to run, e.g. `python scripts/install_skill.py <skill> <agent>` when an installed skill doesn't match `Skills/`. Run `ruff check .` and `python scripts/check.py` locally until both pass, then push again. |
| **Deploy to Fly** says "No FLY_API_TOKEN secret" | Auto-deploy isn't connected yet: [`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md) step 3. |
| **Deploy to Fly** fails with `unauthorized` | The deploy token is for a different app, or it expired. Rerun step 3's first command. |
| `remote origin already exists` when adding your repo | Rename the class repo remote first: `git remote rename origin upstream`, then `git remote add origin https://github.com/<you>/<repo>.git` ([`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)). |
| `git push` asks for a password | Sign in to GitHub from the IDE (VS Code / Cursor account menu), or use a [Personal Access Token](https://github.com/settings/tokens) as the password over HTTPS. |

## Checking what's live

- **On your computer:** the gateway logs connections and errors.
- **On Fly:** `/health` shows configuration, not live connections. In `fly logs -a <your-app>`, look for an individual `connected; voice by invitation` per bot. Compare `loop_lag_ms`, `gateway_rtt_ms` and `audio_depth` when speech stalls. Check the `chat` VM's memory and restart count if several disappear together.
- **Run Roma's report now instead of waiting:** `python scripts/run_schedule_now.py roma lead-management-kpi-qa`. It takes a few minutes on a large account.
