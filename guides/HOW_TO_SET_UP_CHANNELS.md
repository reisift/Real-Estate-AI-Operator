# How to set up channels (Discord or Slack)

Which employee works in which channel. One file, [`channels.yaml`](../channels.yaml), works the same on Discord and Slack. Easiest: tell your AI what you want, e.g. "Rename the team chat to ai-team" or "Add a #marketing channel where Atlas and Quinn work, following guides/HOW_TO_SET_UP_CHANNELS.md."

---

## The three kinds of channel

| Kind | Set in | Who answers | `hello world` |
|---|---|---|---|
| **Team chat**: everyone's here (`#general`) | `channels.yaml` → `team:` | Name an employee to give them a job. An unaddressed new job goes to the lead. Ask for a discussion to hear the group. | Everyone introduces themselves |
| **Own channel**: one-on-one | `agents/<name>/agent.yaml` → `channel:` (default: the employee's name) | That employee | Just them |
| **Shared channel**: a few employees | `channels.yaml` → `shared:` | The one you name if they're listed, else the first one listed | The listed employees, in order |

Any channel not in this map is ignored, so the employees never butt into other conversations.

### One owner or a group discussion?

- `Atlas, analyze 17 Sample Shore.` Then `Have Roma run comps and Diggs check our record.` Atlas keeps the assignment. Roma and Diggs return findings privately. Atlas posts the combined answer, including any gaps, in the original conversation. They can help without being present in the channel.
- `Atlas, ask Roma and Diggs for advice on ...` works the same way for opinions, with any employees on your team. Each one answers privately and Atlas posts one combined answer that names anyone who didn't reply. If you change your mind (`Actually, just Roma.` or `Leave Diggs out.`), only the people left are asked. Add `no lookups` or `no account access` to keep that request off your live data. The limit stays on through corrections, reruns and any work already queued for it. You can add it after asking (`No lookups for that report.`). If it isn't clear which request you mean, the work waits up to 10 minutes for your answer and then stays off live data. Reads that already ran can't be undone. To look something up afterwards, send a new request. Asking a teammate `what to check` or `how to` handle something gets advice. Say `have Roma run ...` or `ask Roma how many ...` when you want live data. Words you quote or paste never add or drop a teammate. Delegated work can't change the account or spend, and a newly built skill needs a reviewed read-only entry first ([`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md)).
- `Roma, what do you think?` addresses Roma directly in a room she's in. `Atlas, hand this to Roma`, in any wording, gives her the job along with the results Atlas already has. She answers in the same channel, and you can reply to her there. A change to your account always comes back as a preview first; answer it with a plain yes. If her bot can't post in that channel, Atlas can relay the answer.
- `Discuss the pros and cons of that market` in the team chat gets a group discussion without running skills. `hello world` and `how cool is DataSift` still use the team introductions and pitch chains.
- A question about an active job takes priority over the report. Name the market or address if more than one job could match. Repeating an unanswered question doesn't restart it. An intentional `say that again` replays an answer; `run it again` asks for new work.

Conversation history is scoped to the operator and channel or thread. A private `#atlas` conversation doesn't follow you into `#general`. To keep a voice conversation linked, join a Discord voice channel and type `Atlas and Roma, join me on voice` in the text channel or thread where you want results. See [voice controls](HOW_TO_GIVE_AN_AGENT_A_VOICE.md).

`channels.yaml` as shipped:

```yaml
team:
  channels: [general, ai-team]
  lead: atlas

shared:
  # marketing: [atlas, quinn]
```

Channel names are lowercase, without `#`. Leave `lead` empty to use whoever opens the introductions.

---

## Rename the team chat

Put your channel's name in `team: channels:`. You can list more than one; they all act as the team chat.

```yaml
team:
  channels: [ai-team]
  lead: atlas
```

Change `lead` to change who owns new, unnamed jobs in the team chat. The default in a shared channel is the first employee listed. A follow-up can stay with the employee you were already talking to.

## Change an employee's own channel

In `agents/<name>/agent.yaml`:

```yaml
channel: "#roma-reports"
```

Scheduled reports post in `schedules: channel:`. Update that line too if it pointed at the old name.

## Add a shared channel (example: #marketing with Atlas and Quinn)

1. **Create the channel** in Discord or Slack.
2. **Give the employees access:**
   - **Discord:** a public channel is visible to every bot, and only the listed employees answer. For a private channel: channel settings → **Permissions** → **Add members or roles** → add the bots that work there.
   - **Slack:** type `/invite @AI Team` in the channel. One app covers every employee.
3. **Add it to `channels.yaml`.** The first one listed answers by default:

   ```yaml
   shared:
     marketing: [quinn, atlas]
   ```

4. **Check and restart:** run `python scripts/check.py`, which catches typos like an employee that doesn't exist or a channel listed twice. Then restart `python -m app.gateway`, or commit and `git push` if auto-deploy is on ([`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)).
5. **Test it:** `hello world` in `#marketing` gets Quinn and Atlas's intros. "atlas, what do you think?" gets Atlas. An unnamed new assignment goes to Quinn.

**Discord only:** give each listed bot permission to see and post in the channel. Several bots can receive the same text event; the task queue accepts its ID once. An invitation is handled once per named bot.

## Post a scheduled report in another channel

In the employee's `agent.yaml`, set the schedule's `channel:` to any channel the employee can post in, for example `channel: marketing`. More: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md).

## Remove a shared channel

Delete its line from `channels.yaml` and restart (or push). The employees stop answering there. Their old messages stay.

---

## Rules `check.py` enforces

- Every employee listed in a channel exists in `agents/`.
- A channel is only one kind: you can't make `#general` both the team chat and a shared channel, or give two employees the same own channel.
- `team.lead` is a real employee and the team chat has at least one channel.

GitHub runs the same check on every push, so a broken `channels.yaml` never deploys.
