# How to create the Discord bots

Using Slack instead? Follow [`HOW_TO_CREATE_THE_SLACK_APP.md`](HOW_TO_CREATE_THE_SLACK_APP.md).

Each employee is its own Discord bot, so it posts with its own name and picture. You make four: **Atlas, Diggs, Roma, Quinn**. About 15 minutes. Do one bot completely, then repeat for the others.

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
   | Text | Send Messages, Send Messages in Threads, Embed Links, Attach Files, Read Message History, Use External Emojis, Send Voice Messages |
   | Voice | Connect, Speak, Use Voice Activity |

   Shortcut: the permissions number for that set is `70643726273536`. For Roma, also tick **Create Public Threads** (`70678086011904`) so her daily spreadsheet goes into a thread under the report.
3. Copy the **Generated URL** at the bottom, open it in your browser, pick your server → **Authorize**.

**Read Message History** matters: the employees read the recent conversation before replying. **Attach Files** is how Roma posts her CSV.

## 3. Make the channels

Create these text channels in your server:

| Channel | Who's in it | What it's for |
|---|---|---|
| `#general` | **All five bots** (required) | Team room. Untagged message → all five answer. `@Diggs` or "diggs, …" → only Diggs. `hello world` → all five introduce themselves. |
| `#atlas`, `#diggs`, `#reed`, `#roma`, `#quinn` | That one bot | One-on-one with that employee. |

Invite every bot into `#general`. If a channel is private, open its settings → **Permissions** → add the bot(s).

Different team chat name, or a channel shared by a few employees (like `#marketing`): [`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md).

In `.env`, keep `CHAT_PLATFORM=discord` (the default).

## 4. Check it

1. Start the team: `python -m app.gateway` (your AI can run it).
2. All five bots should show **online** in the member list.
3. Type `hello world` in `#general`. All four introduce themselves in order.

Employees wait for 4 seconds of quiet before answering, so you can send a few messages in a row and they're read as one.

Not working? [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) → Discord.

## 5. Voice

Follow [`HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](HOW_TO_GIVE_AN_AGENT_A_VOICE.md). Short version:

1. In `.env`, set `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` (the voice's ID on ElevenLabs). One key covers every employee. A per-agent line is only when that employee should sound different.
2. A voice channel named after the employee is the room that employee sits in and listens. One gateway runs all of them.
3. You join that channel and talk. They answer out loud. The text channel gets what was heard and what was said only while training mode is on.

`join me on voice` in a text channel moves him to the voice channel you are already in. `leave voice` in that text channel disconnects him. In `#general`, name him: `reed, leave voice`.

They do not call you, and they do not text you. A phone number is a later pipe into the same ear and mouth.
