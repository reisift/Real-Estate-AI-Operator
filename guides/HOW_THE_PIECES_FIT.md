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

A **playbook** is how an agent combines skills and apps into one workflow. An **app** is one function the agent calls. The schedule stays on the agent. A person still approves a send.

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
- Reads `TEAM.md` + the `brain/datasift/` course pages (always) + filled operator `brain/` pages from the interview.
- Looks up DataSift help articles and customer stories in `brain/datasift/features/` and `brain/datasift/case-studies/` when a question needs one.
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
| `Skills/<category>/<skill>/SKILL.md` | When to use it, inputs, secrets, reply format. Injected into the owner’s system prompt. Categories in `Skills/README.md`. |
| `Skills/<category>/<skill>/scripts/*.py` | Does the work (see Script below). |
| `app/skills.py` adapter | Turns the skill into a **tool** the agent can call. |
| `install_skill.py` | Copies the skill into `agents/<owner>/.claude/skills/`. Only installed skills are live. |
| Optional `schedules:` in `agent.yaml` | Runs the skill on a clock without you asking. |

Rules of thumb:

- **One skill → one agent** for specialist jobs (Diggs owns deep lookup; Roma owns the morning report). Move with [`HOW_TO_MOVE_A_SKILL.md`](HOW_TO_MOVE_A_SKILL.md). **Shared:** `datasift-account` is installed on every employee so the whole team can read/preview the Sift account.
- **DataSift-first.** Property, market, comps, lists, and pipeline data come from the DataSift API. Optional vendor APIs (Zillow, etc.) are opt-in in `SKILL.md`, not required to run. See [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md).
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

## App (one function an agent can call)

An **app** is a bolt-on tool with one stated function. The agent calls it to execute. The app does not decide the day, the preset, or the strategy. A playbook is what the agent uses to combine apps and skills into a workflow. The schedule lives on the agent who owns that work.

| App | Function |
|---|---|
| SiftPhone | The phone. Twilio for the call, and later one text and a reply on that same account. Folder is `SiftStack/apps/SiftPhone` |
| Smarter Contact | Not split out yet. Create a campaign. Reply on a campaign thread |
| SiftFTM | The first-to-market page. Each pull, how many records were pulled, how many were added. Folder is `SiftStack/apps/SiftFTM` |

SiftPhone is its own Fly app. SiftFTM is its own Fly app. The employee image is Python, so neither one is a process on that app. Follow `SiftStack/apps/SiftPhone/SETUP.md` and `SiftStack/apps/SiftFTM/SETUP.md`. Keys live in `.env`. A person still approves a send. Build an app only after its function is one sentence a user can bolt on.

### Name collision: “Fly app”

In Fly docs, **app** means your cloud project name (`fly apps create …`). The employees share one of those. SiftPhone is a second one, with its own name. SiftFTM is a third. None of those is a skill.

---

## Quick compare

| | Agent | Skill | Script | App (bolt-on) |
|---|---|---|---|---|
| **Is** | Employee you talk to | One job that employee owns | Python that executes the job | One function the agent calls |
| **Lives** | `agents/<name>/` | `Skills/<skill>/` + install under the agent | `Skills/<skill>/scripts/` | Its own process. SiftPhone is its own Fly app |
| **Talks in Discord?** | Yes | No (agent does) | No | No |
| **Calls APIs?** | Via skills and apps | Via its script | Yes | Yes (its own process) |
| **You add one when…** | Role needs its own owner | Someone needs a new capability | Always, as part of a skill | A user should be able to bolt on that one function |

---

## Example walkthrough

1. You: `@Diggs look up 123 Main St` in `#general`.
2. **Agent** Diggs sees the message, decides this needs `datasift-record-lookup`.
3. Diggs calls the **skill** tool.
4. The **script** `lookup.py` hits DataSift with `DATASIFT_API_KEY` and returns property JSON.
5. Diggs’s skill model summarizes that JSON into a chat reply.
6. You read the answer in Discord.

Roma’s morning report skips step 1: the **schedule** in `agent.yaml` fires the skill; same skill → script → post to `#roma`.

A playbook tells the agent which of those to run together. The marketing agent's schedule is what fires it. The app only executes the function the playbook named.

---

## What to read next

| Goal | Guide |
|---|---|
| Create a skill | [`HOW_TO_CREATE_A_SKILL.md`](HOW_TO_CREATE_A_SKILL.md) |
| Add a skill to an employee | [`HOW_TO_ADD_A_SKILL.md`](HOW_TO_ADD_A_SKILL.md) |
| Remove a skill from an employee | [`HOW_TO_REMOVE_A_SKILL.md`](HOW_TO_REMOVE_A_SKILL.md) |
| Run a skill on a clock | [`HOW_TO_SCHEDULE_A_SKILL.md`](HOW_TO_SCHEDULE_A_SKILL.md) |
| Hire another employee | [`HOW_TO_ADD_AN_AGENT.md`](HOW_TO_ADD_AN_AGENT.md) |
| Keys by layer (Core / Chat / Skills / Apps) | [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) |
