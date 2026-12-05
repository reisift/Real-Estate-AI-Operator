# Real Estate AI Operator Bootcamp — Adding a team member

How to add a new AI employee next to Atlas, Diggs, Roma, Quinn, and Candyman.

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
schedules: []                # optional, see section 5
```

`CLAUDE.md`: copy a blank-slate agent's file (e.g. `agents/quinn/CLAUDE.md`) and change the name and role.

## 2. Platform touchpoints

| File | Change |
|------|--------|
| `app/config.py` | Add the name to `DISCORD_AGENTS` (that's what reads `DISCORD_BOT_TOKEN_CASEY`) |
| `app/hello.py` | Add the name to `CHAIN` where Casey should speak in Hello World |
| `agents/<previous>/agent.yaml` | Point the previous speaker's `next_teammate` at `casey`, and set Casey's `next_teammate` to whoever followed them. The last intro line ("Casey, you're up.") is in each `introduction`, so update that text too. |
| `TEAM.md` | Add a row to **Employees** |
| `.env.example` + `API_KEYS_AND_SECRETS.md` | Add `DISCORD_BOT_TOKEN_CASEY` |
| `supabase/schema.sql` | Add Casey to the `agents` seed |

`app/registry.py` auto-loads `agents/*/agent.yaml`; the dispatcher claims by agent name and the scheduler reads `schedules:`. No other code changes are needed.

## 3. Discord

1. New application "Casey" in the [developer portal](https://discord.com/developers/applications). Bot → Reset Token, **Message Content Intent** on.
2. Invite it with the same permissions as the others (see `README.md`, integer `70643726273536`). If Casey will post scheduled reports with files and you want them threaded, add **Create Public Threads** (integer `70678086011904`); without it the file posts right under the report.
3. Create `#casey` and invite the bot. Invite it to `#general` too for Hello World.
4. Set `DISCORD_BOT_TOKEN_CASEY` in `.env`, and on Fly:
   `fly secrets set DISCORD_BOT_TOKEN_CASEY=... -a re-ai-operator-bootcamp` (restarts the machines).

## 4. Hello World

`hello world` / `meet the team` in `#general` walks `CHAIN` in `app/hello.py`. Each agent posts its own `introduction` from `agent.yaml`. No LLM call, so it works before any skill exists. Keep each intro to one or two sentences: name, role, what they do today, then hand to `next_teammate`.

## 5. Scheduled skills (optional)

When one of Casey's skills should run on its own at a time of day, add it to `schedules:`:

```yaml
schedules:
  - skill: some-skill            # folder name under agents/casey/.claude/skills/
    at: "07:30"                  # 24h clock
    timezone: America/New_York   # default
    days: [mon, tue, wed, thu, fri]   # default every day
    channel: casey               # Discord channel name or id to post in
```

- The dispatcher's scheduler (`app/scheduler.py`) checks every 20 seconds and fires each schedule **once per day** (claimed in the `kv_state` table, so several workers never double-post). If the worker was down at the time, it still fires within 2 hours.
- Only **active** skills fire: installed with `scripts/install_skill.py` and routed (`model.primary` in `SKILL.md`). Inactive ones log a warning and are skipped.
- A scheduled run calls the skill's tool directly, then the skill's model writes the agent's summary. Long runs go on their own thread so chat keeps working.
- See every schedule: `python scripts/run_schedule_now.py --list`. Fire one now: `python scripts/run_schedule_now.py casey some-skill`.

## 6. Prove it

- [ ] `GET /health` lists `casey`, its tools, and the bot under `discord_bots`
- [ ] A message in `#casey` gets a reply
- [ ] `hello world` in `#general` includes Casey in the right spot
- [ ] If scheduled: `run_schedule_now.py casey <skill>` posts in the schedule's channel
