# How to add an agent (a new employee)

How to add a new AI employee next to Atlas, Diggs, Roma, and Quinn. The example below hires **Casey**. Easiest way: tell your AI "Add a new employee named `<name>`, role `<role>`, following guides/HOW_TO_ADD_AN_AGENT.md." It does steps 1, 2 and 5. You do the Discord part (step 3).

Add a person when a job is big enough to deserve its own owner. Smaller capabilities are **skills** under an existing employee — see [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md).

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
discord_channel: "#casey"
role: Acquisitions Agent
job_for_operator: >
  One sentence on what Casey will do for the operator.
introduction: >
  Casey (Acquisitions). Right now I'm a clean slate you can talk to.
next_teammate: null          # who speaks after Casey in Hello World (null = last)
model: claude-sonnet-4-6     # Casey's chat/routing model (Anthropic). Skills pick their own.
schedules: []                # optional: guides/HOW_TO_SCHEDULE_A_SKILL.md
```

`CLAUDE.md`: copy a blank-slate agent's file (e.g. `agents/quinn/CLAUDE.md`) and change the name and role.

## 2. Platform touchpoints

| File | Change |
|------|--------|
| `app/config.py` | Add the name to `DISCORD_AGENTS` (that's what reads `DISCORD_BOT_TOKEN_CASEY`) |
| `app/hello.py` | Add the name to `CHAIN` where Casey should speak in Hello World |
| `agents/<previous>/agent.yaml` | Point the previous speaker's `next_teammate` at `casey`, and set Casey's `next_teammate` to whoever followed them. The last intro line ("Casey, you're up.") is in each `introduction`, so update that text too. |
| `TEAM.md` | Add a row to **Employees** |
| `.env.example` + [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) | Add `DISCORD_BOT_TOKEN_CASEY` |
| `supabase/schema.sql` | Add Casey to the `agents` seed |

`app/registry.py` auto-loads `agents/*/agent.yaml`; the dispatcher claims by agent name and the scheduler reads `schedules:`. No other code changes are needed.

## 3. Discord

1. Create the bot exactly like the first four: [`HOW_TO_CREATE_THE_DISCORD_BOTS.md`](HOW_TO_CREATE_THE_DISCORD_BOTS.md) steps 1–2 (Message Content Intent on, same permissions). If Casey will post scheduled reports with files and you want them threaded, add **Create Public Threads**.
2. Create `#casey` and invite the bot. Invite it to `#general` too for Hello World.
3. Paste the token into `.env` after `DISCORD_BOT_TOKEN_CASEY=`.
4. Cloud only: send it to Fly without printing it (this restarts the machines):
   - Windows: `Select-String -Path .env -Pattern '^DISCORD_BOT_TOKEN_CASEY=' | ForEach-Object { $_.Line } | fly secrets import -a <your-app>`
   - Mac: `grep '^DISCORD_BOT_TOKEN_CASEY=' .env | fly secrets import -a <your-app>`

## 4. Hello World

`hello world` / `meet the team` in `#general` walks `CHAIN` in `app/hello.py`. Each agent posts its own `introduction` from `agent.yaml`. No LLM call, so it works before any skill exists. Keep each intro to one or two sentences: name, role, what they do today, then hand to `next_teammate`.

## 5. Give Casey a job

A new employee starts as a blank slate who can chat. Teach them skills: [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md). Have one run on its own every day: [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md).

## 6. Go live and prove it

Restart `python -m app.discord_gateway`. In the cloud, `git push` (with [auto-deploy](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md)) or `fly deploy --ha=false -a <your-app>`. Then:

- [ ] `GET /health` lists `casey`, its tools, and the bot under `discord_bots`
- [ ] A message in `#casey` gets a reply
- [ ] `hello world` in `#general` includes Casey in the right spot
- [ ] If scheduled: `run_schedule_now.py casey <skill>` posts in the schedule's channel
