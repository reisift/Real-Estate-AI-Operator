# How to create the Slack app

Use this if your team chats in **Slack** instead of Discord. On Discord, each employee is a separate bot. On Slack, **one app** posts as all five employees, each with its own name and icon, so it reads like five teammates. About 10 minutes.

You need a Slack workspace where you can install apps. On a company workspace, an admin may have to approve it; Slack tells you when you install.

---

## 1. Create the app from the manifest

1. Go to [api.slack.com/apps](https://api.slack.com/apps) → **Create New App** → **From a manifest**.
2. Pick your workspace → **Next**.
3. Choose the **YAML** tab, delete what's there, and paste this:

   ```yaml
   display_information:
     name: AI Team
     description: Atlas, Diggs, Reed, Roma and Quinn, your real estate AI operators
     background_color: "#1f2937"
   features:
     bot_user:
       display_name: AI Team
       always_online: true
   oauth_config:
     scopes:
       bot:
         - channels:history
         - channels:read
         - chat:write
         - chat:write.customize
         - files:write
         - reactions:write
         - groups:history
         - groups:read
         - users:read
   settings:
     event_subscriptions:
       bot_events:
         - message.channels
         - message.groups
     interactivity:
       is_enabled: false
     org_deploy_enabled: false
     socket_mode_enabled: true
     token_rotation_enabled: false
   ```

4. **Next** → **Create**.

What the scopes allow: reading messages in channels the app is invited to (`*:history`, `*:read`), posting (`chat:write`), posting under each employee's name and icon (`chat:write.customize`), uploading Roma's spreadsheet (`files:write`), putting a fist bump on your message (`reactions:write`), and showing your name to the employees (`users:read`). **Socket Mode** means the app connects out to Slack, so you don't need a public web address.

## 2. Get the two tokens

Both go in `.env`. Never paste them into chat.

1. **App token:** left menu **Basic Information** → scroll to **App-Level Tokens** → **Generate Token and Scopes**. Name it `socket`, **Add Scope** → `connections:write` → **Generate**. Copy the token (starts with `xapp-`) into `.env` after `SLACK_APP_TOKEN=`.
2. **Bot token:** left menu **Install App** → **Install to Workspace** → **Allow**. Copy the **Bot User OAuth Token** (starts with `xoxb-`) into `.env` after `SLACK_BOT_TOKEN=`.
3. In `.env`, set `CHAT_PLATFORM=slack`.

If you change scopes later, Slack asks you to **reinstall** the app. The bot token stays the same.

## 3. Make the channels and invite the app

Same layout as Discord: one team channel where all five work, plus **a separate channel for each employee**. That's six channels:

| Channel | Who answers | What it's for |
|---|---|---|
| `#ai-team` (or `#general`) | **All five** | Name an owner (`atlas, …`), or the lead takes a new assignment. `Have Roma …` asks for help without changing owners. Ask for a group discussion to hear from the team. |
| `#atlas` | Atlas only | One-on-one with Atlas. Ask for Doors to Deal by county. |
| `#diggs` | Diggs only | One-on-one with Diggs. Property record lookups. |
| `#reed` | Reed only | One-on-one with Reed. Prospecting conversations. |
| `#roma` | Roma only | One-on-one with Roma. Her daily KPI report posts here. |
| `#quinn` | Quinn only | One-on-one with Quinn. |

Create each one: in the sidebar, **+** next to **Channels** → **Create a channel** → type the name → **Create**. Repeat until all six exist.

**Invite the app to every one of them.** In each of the six channels, type `/invite @AI Team` and send it. The app only hears channels it's in, so a missed invite means that employee stays silent there. Public or private channels both work.

Different names? Put each employee's channel in `channel:` in `agents/<name>/agent.yaml`, and in the schedule's `channel:` too if that employee has one.

Newer Slack workspaces name the default channel `#all-<your-workspace>` instead of `#general`. To use a different name for the team chat, put it in `channels.yaml` under `team: channels:` ([`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md)).

## 4. Check it

1. Start the team: `python -m app.gateway` (your AI can run it). You should see `[slack] connected as ...`.
2. Type `hello world` in the team chat. Atlas, Diggs, Reed, Roma and Quinn introduce themselves in order.
3. Ask something in `#diggs`.

How it behaves:

- The default text delay is four seconds. Short fragments can be joined. Distinct questions stay separate, and repeating an open question doesn't create another job.
- Write in the channel and they answer in the channel. Write inside a thread and they answer in that thread.
- Slack shows an **APP** tag next to each employee's name. That's normal for apps posting under custom names.
- Icons come from `icon:` in each `agents/<name>/agent.yaml`. To use the portraits in [`avatars/`](../avatars/), upload each PNG as a custom emoji named `atlas`, `diggs`, `reed`, `roma` or `quinn` (workspace name → **Customize** → **Add emoji**). Set each agent's `icon:` to the matching emoji, e.g. `":reed:"`.
- Roma's report can @mention you on alerts. Put your **Slack member ID** (your profile → **⋮** → **Copy member ID**) in `Skills/sales/lead-management-kpi-qa/config.json` under `discord.mention_user_id` (shared by both platforms), then reinstall the skill: `python scripts/install_skill.py lead-management-kpi-qa roma`.

## 5. Cloud

The tokens go to Fly with everything else in `.env`: [`HOW_TO_DEPLOY_TO_THE_CLOUD.md`](HOW_TO_DEPLOY_TO_THE_CLOUD.md) step 3. Stop the team on your computer once the cloud is running. Two copies connected at once means every message gets answered twice.

Not working? [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) → Slack.
