# How to add an agent (a new employee)

How to add a new AI employee next to Atlas, Diggs, Reed, Roma, and Quinn. The example below hires **Casey**. Easiest way: tell your AI "Add a new employee named `<name>`, role `<role>`, following guides/HOW_TO_ADD_AN_AGENT.md." It does steps 1, 2 and 5. You do the chat part (step 3: a new bot on Discord, or just a channel on Slack).

Add a person when a job is big enough to deserve its own owner. Smaller capabilities are **skills** under an existing employee. Create one with [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md), put an existing one on them with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Layers: [`HOW_THE_PIECES_FIT.md`](HOW_THE_PIECES_FIT.md).

---

## 1. Create the agent folder

```text
agents/<name>/
  agent.yaml          # identity, Hello World intro, schedules
  CLAUDE.md           # persona + rules (injected into the system prompt)
  .claude/skills/     # installed skills (created by scripts/install_skill.py, never by hand)
```

`agent.yaml`:

```yaml
name: casey
display_name: Casey
channel: "#casey"            # own channel (guides/HOW_TO_SET_UP_CHANNELS.md)
icon: ":handshake:"          # Slack only: the emoji Casey posts with
role: Acquisitions Agent
job_for_operator: >
  One sentence on what Casey will do for the operator.
introduction: >
  Casey (Acquisitions). Right now I'm a clean slate you can talk to.
next_teammate: null          # who speaks after Casey in Hello World (null = last)
model: claude-sonnet-5-5     # Chat, voice and routing use Anthropic. Skills pick their own.
schedules: []                # optional: guides/HOW_TO_SCHEDULE_A_SKILL.md
```

Keep `model` aligned with `AGENT_MODEL` in `app/config.py`. Copying an old manifest won't switch an employee back to an older model or route their conversations through OpenRouter.

`CLAUDE.md`: copy a blank-slate agent's file (e.g. `agents/quinn/CLAUDE.md`) and change the name and role.

## 2. Platform touchpoints

| File | Change |
|------|--------|
| `app/hello.py` | Add the name to `CHAIN` where Casey should speak in Hello World |
| `agents/<previous>/agent.yaml` | Point the previous speaker's `next_teammate` at `casey`, and set Casey's `next_teammate` to whoever followed them. The last intro line ("Casey, you're up.") is in each `introduction`, so update that text too. |
| `TEAM.md` | Add a row to **Employees** |
| `.env.example` + [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) | Discord only: add `DISCORD_BOT_TOKEN_CASEY` |
| `channels.yaml` | Optional: add Casey to any shared channel ([`HOW_TO_SET_UP_CHANNELS.md`](HOW_TO_SET_UP_CHANNELS.md)) |
| `supabase/schema.sql` | Add Casey to the `agents` seed |

`app/registry.py` auto-loads `agents/*/agent.yaml`. The folder name must match `name:`, and on Discord it also names the token (`agents/casey` reads `DISCORD_BOT_TOKEN_CASEY`). Casey joins the team chat automatically. No code changes are needed. `python scripts/check.py` confirms it's all wired.

Casey already has the shared agent logic. Text, voice, and the team room all pass through `app/scope.py` before a model answers, so an off-topic line gets a question instead of a lecture. Voice halt commands in `app/discord_gateway.py` include every folder under `agents/`. Do not paste either rule into `CLAUDE.md`.

## 3. Chat

**Slack:** create `#casey` and type `/invite @AI Team` in it. That's it. The one app already posts as every employee.

**Discord:**

1. Create the bot exactly like the first five: [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md) steps 1–2 (Message Content Intent on, same permissions). Files go to the original channel or thread.
2. Create `#casey` and invite the bot. Invite it to `#general` too for Hello World.
3. Paste the token into `.env` after `DISCORD_BOT_TOKEN_CASEY=`.
4. Cloud only: send it to Fly without printing it (this restarts the machines):
   - Windows: `Select-String -Path .env -Pattern '^DISCORD_BOT_TOKEN_CASEY=' | ForEach-Object { $_.Line } | fly secrets import -a <your-app>`
   - Mac: `grep '^DISCORD_BOT_TOKEN_CASEY=' .env | fly secrets import -a <your-app>`

## 4. Hello World

`hello world` / `meet the team` in the team chat walks `CHAIN` in `app/hello.py`. Each agent posts its own `introduction` from `agent.yaml`. No LLM call, so it works before any skill exists. Keep each intro to one or two sentences: name, role, what they do today, then hand to `next_teammate`.

## 5. Give Casey a job

A new employee starts as a blank slate who can chat. Build a skill with [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md), then put it on them with [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Take one off with [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md). Have one run on its own every day: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md).

## 6. Go live and prove it

Restart `python -m app.gateway`. In the cloud, `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)) or `fly deploy --ha=false -a <your-app>`. Then:

- [ ] `python scripts/check.py` passes
- [ ] `GET /health` lists `casey` and its tools (Discord: the bot under `discord_bots`)
- [ ] A message in `#casey` gets a reply
- [ ] `hello world` in the team chat includes Casey in the right spot
- [ ] If scheduled: `run_schedule_now.py casey <skill>` posts in the schedule's channel
