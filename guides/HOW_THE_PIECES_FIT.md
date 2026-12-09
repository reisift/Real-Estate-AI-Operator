# How the pieces fit

Read this once before you add skills or hire someone. Four words get mixed up: **agent**, **skill**, **script**, **app**. They are different layers.

```text
You (Discord / Slack)
        │
        ▼
   Agent  =  the employee (Atlas, Diggs, Roma, Quinn)
        │  chats, decides, calls tools
        ▼
   Skill  =  one job that employee owns
        │  SKILL.md (when / how) + tool wiring in app/skills.py
        ▼
   Script =  plain Python that does the work
        │  hits DataSift / Gmail / Calendar / etc.
        ▼
   Result back to the agent → reply in chat
```

**Apps** sit beside that stack. They are not skills. They are separate machines (SMS send, dialer, scrapers) on the same Fly project. Agents may draft for them; a person still approves sends.

---

## Agent (the employee)

An **agent** is one AI employee: Diggs, Roma, Atlas, Quinn.

| What | Where |
|---|---|
| Identity, channel, Hello World intro, schedules | `agents/<name>/agent.yaml` |
| Persona + rules | `agents/<name>/CLAUDE.md` |
| Installed skills | `agents/<name>/.claude/skills/` (written by `install_skill.py`, never by hand) |

What an agent does:

- Talks to you in its channel, and in `#general` with the rest of the team unless you name or `@` one person.
- Reads `TEAM.md` + `brain/datasift/` (always) + filled operator `brain/` pages from the interview.
- Decides whether a message needs a **skill** tool, then calls it.
- Calls **`update_brain`** when a skill or the operator teaches a lasting company/operator fact (persists in `kv_state` for Fly; skips one-off seller dossiers).
- Writes the chat reply (Anthropic for normal chat; after a skill runs, that skill’s A/B-picked model writes the summary).

An agent with **zero skills** can still chat. Diggs without `datasift-record-lookup` can talk about research; he just cannot look up a record until the skill is installed.

Hire a new employee only when the job needs its own owner: [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md). Smaller jobs stay skills under someone who already exists.

---

## Skill (one job)

A **skill** is one concrete job: look up a DataSift record, run the morning KPI QA, sweep Gmail, build a morning brief.

| Piece | Job |
|---|---|
| `Skills/<skill>/SKILL.md` | When to use it, inputs, secrets, reply format. Injected into the owner’s system prompt. |
| `Skills/<skill>/scripts/*.py` | Does the work (see Script below). |
| `app/skills.py` adapter | Turns the skill into a **tool** the agent can call. |
| `install_skill.py` | Copies the skill into `agents/<owner>/.claude/skills/`. Only installed skills are live. |
| Optional `schedules:` in `agent.yaml` | Runs the skill on a clock without you asking. |

Rules of thumb:

- **One skill → one agent.** Diggs owns lookup; Roma owns the morning report. Move with [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md).
- **DataSift-first.** Property, market, comps, lists, and pipeline data come from the DataSift API. Optional vendor APIs (Zillow, etc.) are opt-in in `SKILL.md`, not required to run. See [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md).
- Chat without a tool is not a skill. A skill always has a tool (and almost always a script).

Two shapes you already have:

| Skill | Shape |
|---|---|
| Diggs `datasift-record-lookup` | **On demand.** You ask → agent calls tool → script returns JSON → model summarizes. |
| Roma `lead-management-kpi-qa` | **Scheduled report.** Script does all math + dashboard; model only writes a short top summary. |

---

## Script (Python that does the work)

The **script** is the skill’s hands. Plain Python under `Skills/<skill>/scripts/`.

It should:

- Expose one function the adapter calls (`build_dossier(address)`, `run_safely()`, …).
- Keep a CLI so you can run it without Discord: `python Skills/.../scripts/foo.py …`
- Read secrets from the environment. Never hardcode or print them.
- Prefer shared clients in `clients/` (e.g. DataSift) over copying HTTP code into every skill.
- For counts, KPIs, and audits: do **all** of the math in the script. The model must not retype numbers.

Flow inside a skill call:

1. Agent picks the tool from the installed skill list.
2. `app/skills.py` loads the script and runs the function.
3. Script talks to APIs / files and returns a dict.
4. Runner feeds that result back; the skill’s model writes the chat reply.

If the script fails cleanly (auth, missing key), return a failure dict so the agent can say “it didn’t run” instead of inventing data.

---

## App (bolt-on machine — not a skill)

An **app** here means a separate process you might add later — not a skill folder:

| App | What it is |
|---|---|
| SMS | Sends texts after a **person** approves. Skills may draft the copy; this machine sends. |
| Dialer | Parked. Softphone may replace it later. |
| Bots / scrapers | County pulls, captcha, headless browsers. No agent in the loop. |

Apps are **not** installed onto Diggs or Roma. They get their own `requirements.txt` and their own machine on the **same** Fly project as the team (`worker` / `chat` already run there). Keys live in the Apps section of `.env`. Build them only after skill installs are solid.

### Name collision: “Fly app”

In Fly docs, **app** means your cloud project name (`fly apps create …`). That is the hosting box for the whole team. Bolt-on **apps** (SMS, scrapers) are extra machines *inside* that one Fly app — not a second Fly project, and not skills.

---

## Quick compare

| | Agent | Skill | Script | App (bolt-on) |
|---|---|---|---|---|
| **Is** | Employee you talk to | One job that employee owns | Python that executes the job | Separate send/scrape machine |
| **Lives** | `agents/<name>/` | `Skills/<skill>/` + install under the agent | `Skills/<skill>/scripts/` | Its own process / machine on the same Fly project |
| **Talks in Discord?** | Yes | No (agent does) | No | No |
| **Calls APIs?** | Via skills | Via its script | Yes | Yes (its own process) |
| **You add one when…** | Role needs its own owner | Someone needs a new capability | Always, as part of a skill | You need SMS / scrape / dial outside chat |

---

## Example walkthrough

1. You: `@Diggs look up 123 Main St` in `#general`.
2. **Agent** Diggs sees the message, decides this needs `datasift-record-lookup`.
3. Diggs calls the **skill** tool.
4. The **script** `lookup.py` hits DataSift with `DATASIFT_API_KEY` and returns property JSON.
5. Diggs’s skill model summarizes that JSON into a chat reply.
6. You read the answer in Discord.

Roma’s morning report skips step 1: the **schedule** in `agent.yaml` fires the skill; same skill → script → post to `#roma`.

If later a skill drafts SMS copy, that draft is still a skill. The **SMS app** is what would send it after you approve — different layer.

---

## What to read next

| Goal | Guide |
|---|---|
| Build / install a skill | [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md) |
| Run a skill on a clock | [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md) |
| Hire a fifth employee | [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md) |
| Keys by layer (Core / Chat / Skills / Apps) | [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) |
