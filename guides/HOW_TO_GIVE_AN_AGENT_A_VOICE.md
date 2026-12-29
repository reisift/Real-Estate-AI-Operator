# How to give an agent a voice

One ElevenLabs key covers the team. ElevenLabs transcribes and speaks. Claude Sonnet 5.5 handles the live conversation. Every employee has a separate Discord bot, and **nobody joins a voice channel until invited**.

The employee already lives in this repo. ElevenLabs is the voice and the ear on that employee. The key and a voice ID are the whole ElevenLabs setup. Do not create an agent in the ElevenLabs app. Their "create an agent" screen picks a model and a prompt because that product is a second brain that runs inside ElevenLabs, with no Discord team and no pages from this repo. We are not using it.

| What | Where it lives |
|---|---|
| Who the employee is, what they know, how a turn goes | This repo |
| Which voice speaks, and which ear hears | ElevenLabs, via the API key |
| Discord voice, and later a Twilio number | This repo. The number would carry audio in and back. ElevenLabs would still only hear and speak |

---

## 1. Create the key

You paste it. Nothing in chat should ask you to paste it here.

1. [elevenlabs.io](https://elevenlabs.io) → your profile → **API keys** → **Create API key**. Name it `AI Operator`. **Expire After** can stay **Never**.
2. Turn **Restrict Key** on. Set only these rows. Every other row stays **No Access**.

   | Row | Set | Why |
   |---|---|---|
   | Text to Speech | **Access** | The employee speaks in a Discord voice channel |
   | Speech to Text | **Access** | The employee hears you in that channel |
   | Voices | **Read** | Use a voice that already exists. This key does not train or create voices |
   | ElevenAgents | **No Access** | That is their hosted agent, with its own model and prompt. Leave it off |

3. Leave **Restrict by IP address** off. Your computer and the Fly app both change addresses.
4. Leave **Auto-disable if leaked** on.
5. Create the key and copy it once.
6. **Voices** in the left menu → click a voice → **ID**, and copy it. That ID is which voice speaks. A premade that fits a laid-back male American voice is **Roger**: `CwhRBWXzGAHq8TQ4Fs17`. Put the default on `ELEVENLABS_VOICE_ID` only.
7. In this folder's `.env`:

```text
ELEVENLABS_API_KEY=
ELEVENLABS_VOICE_ID=
ELEVENLABS_VOICE_ID_ATLAS=
ELEVENLABS_VOICE_ID_DIGGS=
ELEVENLABS_VOICE_ID_REED=
ELEVENLABS_VOICE_ID_ROMA=
ELEVENLABS_VOICE_ID_QUINN=
```

`ELEVENLABS_VOICE_ID` is the default voice for every employee. Leave a per-agent line empty unless that employee should sound different. That line is another premade, or one you trained in the ElevenLabs voice lab. The API key cannot train a voice. It can only use a voice that already exists.

8. Install the voice add-on on your computer, in the same `.venv` as the team, then restart the team. Fly installs it for you.

   ```text
   pip install -r requirements-voice.txt
   python scripts/verify_setup.py --voice
   ```

   You want `Voice (optional): ready`. If it isn't, text chat keeps working; see [Troubleshooting](TROUBLESHOOTING.md#installing). On Windows computers with an ARM chip, the add-on has no ready-made files yet, so use voice from Fly.
9. Check names only: `python scripts/catalog_doctor.py`. It must not print the values. An empty per-agent line shows as `default`.

On Fly, the gateway is already the app's `chat` machine. It connects to Discord as soon as the bot tokens are set. Voice stays quiet until `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` are in the Fly secrets. Same names as `.env`. No second app.

## 2. Discord voice

The bots and channels are already in [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md). Voice needs **Connect** and **Speak**, which that invite already includes.

1. Start the team with `python -m app.gateway` locally **or** run it on Fly. Don't run both. Online bots are available for text; they aren't listening to a room yet.
2. Join any Discord voice channel the bots can access. Send the invitation **as its own text message** where you want results. The bots join the voice room you're in, whatever it's called.
   - In `#atlas`: `Hey join me in voice`, `Can you join my voice channel?` or `Hop in VC`.
   - In `#general`: `Roma, join me on voice`, `Atlas and Roma, jump into voice chat` or `Everyone, join me in voice`. Names and Discord mentions both work. Without a name or group, only the text channel's lead joins.
   - Type `voice commands` for instructions without starting a call. Each invited bot confirms when connected. If voice isn't configured, it stays in text.
3. Say “Atlas, check this property.” Then “Have Roma run comps and Diggs check our record.” Atlas owns the answer. Specialists can do written work without being in voice. “Roma, what do you think?” switches the speaker if she's invited. Invite everyone from the **same text channel or thread** if you want one shared conversation.
4. Type `Atlas, leave voice` or `Everyone, leave voice` in the inviting channel. Repeating an invitation from the same text channel to the same connected voice room keeps your session. To move an employee, join the new voice room and invite them there. A move does not carry over unplayed audio.

### Choose what goes in chat

Normal answers are spoken only. To change that, say one of these commands out loud or type it in the channel or thread you invited the team from:

- `chat copies on` also posts the team's spoken replies there.
- `chat copies off` or `voice only` stops those copies.
- `chat copies status` checks the setting without changing it.

The confirmation comes back the way you asked. The setting follows you across teammates invited from the same channel or thread. It resets to off when you leave the voice room or the last matching invitation ends. Other people and threads have their own setting.

Typed questions still get written answers. Reports, files and completed background work still go to the inviting channel or thread, even if you disconnect. Turning copies off doesn't erase conversation history or cancel work.

### During the conversation

- If a bot joins and stays silent, check the mic summary after it leaves. A loudest level below the threshold means the listener never started. The default minimum is 275, adjustable with `VOICE_RMS_THRESHOLD` before starting the gateway. Higher values reject more background sound and can miss quiet voices.
- If your speakers feed the reply back into your microphone, try headphones. Bots in one gateway compare incoming audio with up to 0.8 seconds of recent output in the same room. The comparison is in memory only. It can miss distorted echoes or sound coming from another device.
- One bot listens for the room, tracking each human separately. One speaks at a time. A breath doesn't trigger a filler response. The listener waits about 1.15 seconds of quiet to finalize speech; an unfinished phrase can carry into the next turn.
- Speak to interrupt. “Wait, which dates?” gets the answer first. If you repeat “How far back are you looking?” before the answer, it stays one question. A slow answer can get a brief acknowledgment. “Say that again” repeats an answer without a new lookup. “Run it again” requests another run; charges and writes aren't replayed automatically.
- “Atlas, stop talking” silences Atlas. “Everyone stop” quiets the room. **Stopping speech doesn't cancel work.** Someone else speaking doesn't inherit your private text thread.
- If a bot restarts, invite it again. Another invited bot can take over listening. PostgreSQL keeps accepted assignments. Local memory mode does not survive a process restart.
- Say `training mode` or `roleplay` to practice, then `stop training` to return. Practice has no lookup, write or delegation tools. Give the situation in practice, or check the record in an operator turn first.

Only invite agents where it is appropriate to share the spoken answer with everyone in the room. Familiar assistant wake words and unrelated Loom requests are filtered, but mute your mic for a side conversation.

## 3. Slack

Slack text uses the same gateway when `CHAT_PLATFORM=slack`. A Slack huddle is not a voice channel this gateway can join. Slack's API can see that a person is in a huddle. It has no method for a bot to start a huddle, join one, or send and receive the audio. The spoken room on Slack is not available. Use a Discord voice channel, or later a phone number. ElevenLabs is still only the voice and the ear.

## 4. What Reed knows while you practice

Voice does not make him a caller. Training mode is the practice. Before a practice turn he reads the sales shelf:

- [`brain/sales/index.md`](../brain/sales/index.md)
- [`brain/sales/operator-places.md`](../brain/sales/operator-places.md)
- the conversation pages under `brain/sales/conversations/`

Play the homeowner after you say training mode, or hand him a situation and ask for the next line. He does not text, call, or change the DataSift record. The other employees practice as themselves. They do not use Reed's sales door.

## 5. A phone later

A Twilio number would call into the employee here. ElevenLabs would turn the caller's voice into text and the reply into audio. The model and the decision to stop stay in this repo. Do not paste a phone number into `.env` yet. If the key was already created with ElevenAgents turned on, leave it. Nothing in this repo calls that product.
