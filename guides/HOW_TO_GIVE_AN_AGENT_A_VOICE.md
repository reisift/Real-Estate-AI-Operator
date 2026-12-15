# How to give an agent a voice

Voice is not a model skill and it does not go through the A/B test. One ElevenLabs key covers every employee. One gateway speaks for all of them.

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

8. Check names only: `python scripts/catalog_doctor.py`. It must not print the values. An empty per-agent line shows as `default`.

On Fly, the gateway is already the app's `chat` machine. It connects to Discord as soon as the bot tokens are set. Voice stays quiet until `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID` are in the Fly secrets. Same names as `.env`. No second app.

## 2. Discord voice

The bots and channels are already in [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md). Voice needs **Connect** and **Speak**, which that invite already includes.

The machine that runs `python -m app.gateway` needs **ffmpeg** on its PATH. The Fly image installs it. On your own computer, install ffmpeg and reopen the terminal so `ffmpeg -version` works. Run the gateway in one place. Your computer and the Fly `chat` machine both answering means every message is answered twice.

1. Start the team: `python -m app.gateway`. Every employee with a bot token comes up on that one process.
2. A voice channel named after the employee is that employee's room. `Reed` for Reed, `Atlas` for Atlas, and the same for the others. They join their own room when the gateway starts and listen.
3. You sit in that channel and talk. They hear you while you are still talking. A breath gets a small reaction (`mm-hmm`, `yeah`, `uh-huh`, `okay`). They answer when the thought is finished, a little over a second of quiet. They do not answer a sentence you are still in.

If the key or the voice id is blank, they still sit in the channel. The first time you talk, that employee posts once in the matching text channel and tells you to fill `ELEVENLABS_API_KEY` and `ELEVENLABS_VOICE_ID`. They cannot say it out loud until those are set.

Say training mode or roleplay to practice. While that is on, the text channel with the same name gets a `Heard:` line and the reply. Leave training and the voice conversation stops writing there. Outside training they still answer out loud. They just do not fill the text channel with it.

`join me on voice`, typed in that employee's text channel while you are in some other voice channel, moves them to the one you are in. `leave voice` in that same text channel disconnects them and they stay out. In `#general`, name them: `reed, leave voice`. A gateway restart sits them back in the channel with their name.

A phone call later does not get its own brain. Twilio would hand them the same spoken text, and they would answer through the same mouth.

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
