# AGENTS.md — Real Estate AI Operator

You are helping a **real estate operator** build an AI employee team. This file is the project entry point for any coding agent. Don't invent a different architecture.

**Humans who just opened this folder:** start with [`START_HERE.md`](START_HERE.md). Then paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md).

## First session: start the walkthrough yourself

Operators are beginners, and many will skip the starter prompt. Don't wait for it.

- **No `.env` file in this folder** means they haven't set up yet. Check that the file exists; never read or print it.
- If they haven't set up and they say hi, "start", "help", "what is this", or anything else that isn't a specific task, point them to [`START_HERE.md`](START_HERE.md) in one line. Then read [`STARTER_PROMPT.md`](STARTER_PROMPT.md) and follow the prompt in its box as if they had pasted it. Run its check first, then start at the first step that isn't done.
- At each step, open the matching guide from [`guides/README.md`](guides/README.md) and walk them through it. One step at a time; wait for them to confirm.
- If they stopped partway and ask to continue, check what is already done and resume at the next step.
- If they ask for something specific, do that. Don't push setup on them.

---

**Brain:** three shelves. **Core** is in every agent's prompt in every channel: the operator pages at `brain/*.md` (soul, anti-AI style, the map) plus pages marked `load: always` (product, people, voice, glossary, account actions, feature index). A **lane** page is in one agent's prompt, listed under `brain:` in its `agent.yaml` (Roma carries comps/rehab/offer math, which name her live skills). Everything else is the **shelf**: it opens next to a matching message, or via `brain_search` / `brain_read`. A new page goes on the shelf unless every agent needs it every turn. Clear ask → run the skill; unclear → ask what they expect; when done → “anything else?” then wait. Nothing in brain is private. Inferred lessons wait for review. An immediate `update_brain` write needs a trusted operator instruction for that exact fact. DataSift staff refresh the library from `datasift-team/` (gitignored).

**First live demo in chat:** `how cool is DataSift` in `#general` (pitch chain from `brain/datasift/`), then `hello world`. **Then** walk [`brain/interview.md`](brain/interview.md) for *their* company.

---

**Hiring.** For a new hire, follow `guides/HOW_TO_ADD_AN_AGENT.md`. Ask for role, current job, learning question, measure and reviewer. Run `scripts/create_agent.py` with those answers to create the agent and its own `brain/` folder from `templates/agent/`. Existing employees keep their files; `scripts/init_agent_brain.py` adds only a missing identity. No paid opens, assignments or schedules are enabled. Treat a learning page as a goal, never as a verified fact or authorization. Proposed lessons wait for review (`scripts/review_lesson.py`). A refusal saves nothing.

## What exists right now

| Employee | Role | Live skills |
|----------|------|-------------|
| **Atlas** | Market cartographer | `market-weather`, `property-counts`, `unique-buyers`, `value-band`, `demand-score`, `farm-rank`, `buy-box`, `closed-deal-overlay`, `leads-overlay`, `market-analysis` (runs `playbooks/market-analysis.md`), and `doors-to-deal` (on request only); shared `datasift-account` |
| **Diggs** | OSINT investigator / PI | `datasift-record-lookup`; shared `datasift-account` |
| **Reed** | Prospecting conversations | shared `datasift-account` (read notes for practice); no SMS/dialer |
| **Roma** | Lead manager’s assistant / auditor | `lead-management-kpi-qa` (8:54 AM ET → `#roma`); `lm-hygiene-audit` (Friday 3:00 PM ET → `#roma`); `acq-hygiene-audit` (Friday 3:05 PM ET → `#roma`); `real-estate-comping`; `rehab-estimator`; `siftmap-buyer-finder`; `underwrite` (runs `playbooks/underwrite.md`); shared `datasift-account` |
| **Quinn** | Systems architect | `kpi-engine` (business brief, 8:00 AM ET → `#quinn`, read-only); `records-filter-presets`; `siftmap-filter-presets`; `account-tags`; `account-lists`; `task-presets`; `siftline`; `custom-fields`; `account-statuses`; `sequences`; shared `datasift-account` |

- Chat: **Discord first**, Slack second (`CHAT_PLATFORM`; rooms in `channels.yaml`).
- [Discord voice](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md): all configured bots join the operator's current voice room only by invitation from Discord text. `join me in voice` invites the text room lead; name one or more employees or say `Everyone, hop in VC` for the room.
- `#general` (team room): every agent. An untagged job → one owner (`team.lead` in `channels.yaml`). `Discuss ...` → the whole room answers. `@Name` or "name, …" → that agent only. "Ask <teammate> and <teammate> for advice" → the owner consults each privately and posts one answer. `how cool is DataSift` → pitch chain. `hello world` → intro chain.
- Agents chat on **Anthropic**. After a skill tool runs, the skill's A/B-picked model writes the reply.
- **DataSift** is the core API (`DATASIFT_API_KEY`).
- Operator facts: `brain/` (from the interview). Inferred lessons wait for review. `update_brain` saves an operator-stated fact only when the runtime establishes that exact instruction. Stored in company-scoped `kv_state`, not invented seller dossiers.
- **DataSift-first:** new skills use the DataSift API as the primary data path. Optional vendor APIs are documented in the skill, not required to run.
- Catalog: `SiftStack/` (`MANIFEST.md`, `playbooks/`, `skills/`, `apps/`). Students can read all of it. A catalog skill is not live until it is ported into `Skills/`, A/B tested, and installed. Local-only notes for Tyler/Ty: `internal/` (gitignored). The Fly image does not copy `SiftStack/`.
- Not wired: SMS send, dialer, county scraper.

**How it runs:** `app/gateway.py` → Discord or Slack gateway → `app/inbox.py` + `app/channels.py` → task bus → `app/dispatcher.py` → `app/runner.py` → `app/chat.py`. Scheduler runs inside the dispatcher from each `agent.yaml` `schedules:`.

**Layers:** agent (employee) owns skills; a skill is `SKILL.md` + tool adapter + Python script, with a generated `skill.yaml` manifest; bolt-on **apps** (SMS / dialer / scrapers) are separate machines, not skills. Teach operators this before they build: [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md). A new app follows [`guides/HOW_TO_CREATE_AN_APP.md`](guides/HOW_TO_CREATE_AN_APP.md): `API.md`, `clients/<app>.py`, then copy that client into this repo's `clients/` so employees can call it. Prefer a new project folder for the app.

**Assignments:** an agent holding a skill is an assignment: the installed copy plus that agent's settings under `assignments:` in `agent.yaml` (`enabled`, `writes`, `paid_opens_per_pull`, `note`). Two agents can share one definition with different access. A switched-off skill is gone on the next call. A previewed write, queued job or batch is bound to the assignment's fingerprint (`app/fingerprint.py`) and pauses if anything in it changed. `python scripts/assignments.py` lists touched assignments; `accept` runs the tests named in `reference/skill-tests.yaml` and locks them (`reference/assignments.lock`); a skill with no test that calls its own script can't be locked. What counts as the operator's yes: `reference/approvals.md`. New agents start from `templates/agent/` (`detail_opens_per_pull: 0`, no schedules); new skills from `templates/skill/`. Code in `app/` reads names from `app/registry.py` and never hardcodes an agent. A new skill can't be delegated until a reviewed read-only entry point is listed in `app/delegable.py`. An operator's "no lookups" limit is saved on the task and holds on every path (`app/lookups.py`), including work already queued (`app/late_limits.py`). `python scripts/setup_schedules.py` moves any agent's schedules and report time zones. Schedules have stable identities (`id:` or `skill@time`), validated inputs, and never grant writes or spend.

System prompt per agent: `agent.yaml` + root `TEAM.md` + core brain + the agent's lane pages + `agents/<name>/CLAUDE.md` + installed skills. A `SKILL.md` over 8,000 characters shows only its description; the first call to its tool in a conversation returns the full runbook instead of running, then the agent calls again (`app/skills.py` `loads_inline`). `datasift-account` and short runbooks stay in full. The shared prefix is sent as Anthropic cache blocks (`llm.CACHE_BREAK`).

---

## Doc map

| File | When |
|------|------|
| **`AGENTS.md` (this file)** | Always first for the AI |
| `START_HERE.md` | Human tutorial — point them here |
| `STARTER_PROMPT.md` | Paste into the AI to walk setup |
| `README.md` | Product / technical overview |
| `guides/HOW_THE_PIECES_FIT.md` | Agent / skill / script / app — explain before they build |
| `guides/HOW_TO_CREATE_AN_APP.md` | New app: API docs, Python client, copy the client into `clients/` |
| `templates/` | Starting copies for a new skill and a new agent, tested offline by `check.py` |
| `brain/interview.md` | First setup interview |
| `scripts/catalog_doctor.py` | Which `.env` names are set (never prints values) |
| `scripts/verify_setup.py` | Do the packages load here? `--launch` checks `.env` and the employees before the first start. Optional voice and cloud (`--cloud`) are reported separately. Core installs come from `requirements.txt`; `-voice` and `-cloud` files are add-ons, all pinned in `constraints.txt` |
| `guides/README.md` | One guide per task — follow that guide when asked |
| `guides/COUNTY_EDGE_CASES.md` | Building a county pull — probate and foreclosure traps, before the script |
| `guides/DIGGS_FTM_UPLOAD.md` | Spreadsheet upload — confirm list and county, then where each row lands |
| `guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md` | Private GitHub repo + Actions lint + Fly deploy |
| `guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md` | Supabase + Fly for the employees |
| `SiftStack/apps/SiftPhone/SETUP.md` | Phone app. After `START_HERE.md`, the AI creates the Supabase project, builds the database, then the Fly app |
| `TEAM.md` | Org chart injected into every agent |
| `internal/` (gitignored) | Tyler + Ty plan / not-added — do not commit |
| `datasift-team/` (gitignored) | DataSift staff scripts that refresh the public brain and the API catalog. Students get the pages, not these scripts |

---

## County bots

Building or fixing a user's county pull: read [`guides/COUNTY_EDGE_CASES.md`](guides/COUNTY_EDGE_CASES.md) for that list, then that county's `states/<state>/<county>/<county>_county.md`. Cover the edge cases. Append a fact that is true of this county only to that file. The record shape stays on the entry page linked from the edge-case guide. Do not copy one county's case-number format or document labels onto another county. Downloads are deleted by `states/keep.py`. `<county>_county.md` is what stays. A spreadsheet dropped for upload is [`guides/DIGGS_FTM_UPLOAD.md`](guides/DIGGS_FTM_UPLOAD.md), not the county scraper.

## Hard rules

- Don't give an agent a capability in its persona or intro that it doesn't have.
- New/changed skills: A/B with `scripts/ab_test_skill.py <skill> --apply`, then `scripts/install_skill.py <skill> <agent>`, then `scripts/assignments.py accept`. Never copy skill folders or edit `skill.yaml` by hand. Rules: `reference/models.md`. One checklist: the end of `guides/HOW_TO_CREATE_A_SKILL.md`.
- Never grant writes or paid usage from a persona, title, model flag or template. A sequence or automation is always created switched off (`clients/datasift_account.py` enforces it); turning it on is a separate preview and a separate approval.
- DataSift: `reference/datasift-api.md` + https://developers.datasift.ai/ — don't invent endpoints.
- Secrets in `.env` / Fly only. Never commit or print them. Operator pastes keys into `.env` themselves.
- Before every commit: `ruff check .` and `python scripts/check.py`. Push to `main` deploys when Actions + Fly are connected.
- Beginners: OS-specific commands, one step at a time, say when something needs their approval.
- Web never runs agents — only `/health` and task inspection.
