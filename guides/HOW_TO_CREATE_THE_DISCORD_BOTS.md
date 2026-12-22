# How to create the Discord bots

Using Slack instead? Follow [`HOW_TO_CREATE_THE_SLACK_APP.md`](HOW_TO_CREATE_THE_SLACK_APP.md).

Each employee is its own Discord bot, so it posts with its own name and picture. You make five: **Atlas, Diggs, Reed, Roma, Quinn**. About 15 minutes. Do one bot completely, then repeat for the others.

You need a Discord server you own. To make one: Discord → the **+** at the bottom of the server list → **Create My Own**.

---

## 1. Create the bot (repeat for each employee)

1. Go to the [Discord Developer Portal](https://discord.com/developers/applications) → **New Application**. Name it `Atlas` → **Create**.
2. Left menu → **Bot**:
   - **Reset Token** → **Copy**. Paste it into `.env` after `DISCORD_BOT_TOKEN_ATLAS=`. The token is only shown once; if you lose it, reset it again.
   - Scroll to **Privileged Gateway Intents** and turn on **Message Content Intent** → **Save Changes**. Without this, the bot comes online but never replies.
3. Left menu → **Installation**: under Installation Contexts, tick **Guild Install** (and User Install), and set **Install Link** to **None** → **Save**.
4. **General Information** → upload that employee's picture from [`avatars/`](../avatars/): `atlas.png`, `diggs.png`, `reed.png`, `roma.png`, or `quinn.png`.

## 2. Invite it to your server

1. Left menu → **OAuth2** → **URL Generator** → tick the scope **`bot`**.
2. Tick these permissions (the same set on all five bots):

   | Group | Permissions |
   |---|---|
   | General | View Channels, Change Nickname |
   | Text | Send Messages, Send Messages in Threads, Embed Links, Attach Files, Read Message History, Add Reactions, Use External Emojis, Send Voice Messages |
   | Voice | Connect, Speak, Use Voice Activity |

   Shortcut: the permissions number for all five bots is `70643726273600`. Reports post as a reply in the original channel or thread. They don't need **Create Public Threads**.
3. Copy the **Generated URL** at the bottom, open it in your browser, pick your server → **Authorize**.

**Read Message History** matters: the employees read the recent conversation before replying. **Attach Files** is how a skill posts a file when it has one.

## 3. Make the channels

Create these text channels in your server:

| Channel | Who's in it | What it's for |
|---|---|---|
| `#general` | **All five bots** (required) | An unnamed job goes to the lead. `@Diggs` or "diggs, …" → Diggs owns the answer. Ask for a discussion for multiple opinions. `hello world` → all five introduce themselves. |
| `#atlas`, `#diggs`, `#reed`, `#roma`, `#quinn` | That one bot | One-on-one with that employee. |

Invite every bot into `#general`. If a channel is private, open its settings → **Permissions** → add the bot(s).

Different team chat name, or a channel shared by a few employees (like `#marketing`): [`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md).

In `.env`, keep `CHAT_PLATFORM=discord` (the default).

## 4. Check it

1. Start the team: `python -m app.gateway` (your AI can run it).
2. All five bots should show **online** in the member list.
3. Type `hello world` in `#general`. All five introduce themselves in order.

The default text delay is four seconds. Related fragments can be combined, but distinct questions stay separate. Repeating a pending question doesn't restart the clock.

Not working? [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) → Discord.

## 5. Voice

Follow [`HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](HOW_TO_GIVE_AN_AGENT_A_VOICE.md). Short version:

1. In `.env`, set `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` (the voice's ID on ElevenLabs). One key covers every employee. A per-agent line is only when that employee should sound different.
2. Join a voice channel and type `join me on voice` in `#reed`, or `Reed and Roma, join me on voice` in `#general`. No bot enters voice on startup.
3. Speak to one employee at a time. Replies stay in voice by default. Say or type `chat copies on` or `chat copies off` for this call. Reports and files still land in the inviting text channel or thread.
4. Type `Reed, leave voice` or `Everyone, leave voice` there to disconnect.

They do not call you, and they do not text you. A phone number is a later pipe into the same ear and mouth.
