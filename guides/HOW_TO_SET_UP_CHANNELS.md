# How to set up channels (Discord or Slack)

Which employee works in which channel. One file, [`channels.yaml`](../channels.yaml), works the same on Discord and Slack. Easiest: tell your AI what you want, e.g. "Rename the team chat to ai-team" or "Add a #marketing channel where Atlas and Quinn work, following guides/HOW_TO_SET_UP_CHANNELS.md."

---

## The three kinds of channel

| Kind | Set in | Who answers | `hello world` |
|---|---|---|---|
| **Team chat**: everyone's here (`#general`) | `channels.yaml` → `team:` | `@Diggs` or "diggs, …" → only Diggs. Otherwise the whole room, `lead` speaks first. Invite all Discord bots. | Everyone introduces themselves |
| **Own channel**: one-on-one | `agents/<name>/agent.yaml` → `channel:` (default: the employee's name) | That employee | Just them |
| **Shared channel**: a few employees | `channels.yaml` → `shared:` | The one you name if they're listed, else the first one listed | The listed employees, in order |

Any channel not in this map is ignored, so the employees never butt into other conversations.

Employees can still pass work to each other from any channel. If Quinn gets a property question in `#marketing`, she hands it to Diggs, and Diggs answers in `#marketing`.

`channels.yaml` as shipped:

```yaml
team:
  channels: [general, ai-team]
  lead: atlas

shared:
  # marketing: [atlas, quinn]
```

Channel names are lowercase, without `#`.

---

## Rename the team chat

Put your channel's name in `team: channels:`. You can list more than one; they all act as the team chat.

```yaml
team:
  channels: [ai-team]
  lead: atlas
```

Change `lead` to change who speaks first when nobody is named in the team chat. A shared channel still answers with the first employee listed on that channel, unless the message names someone on the list.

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
5. **Test it:** `hello world` in `#marketing` gets Quinn and Atlas's intros. "atlas, what do you think?" gets Atlas. Anything else gets Quinn.

**Discord only:** the first listed employee who has a bot token is the one listening in that channel, so that bot must be able to see it.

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
