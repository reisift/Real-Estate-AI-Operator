# AI Agent Team — Real Estate AI Operator Bootcamp

**Start with:** root [`CLAUDE.md`](CLAUDE.md) · then [`GETTING_STARTED.md`](GETTING_STARTED.md) · [`API_KEYS_AND_SECRETS.md`](API_KEYS_AND_SECRETS.md) · [`reference/datasift-api.md`](reference/datasift-api.md) · [`ADDING_A_TEAM_MEMBER.md`](ADDING_A_TEAM_MEMBER.md)

**How to use this file**

1. **Fastest path:** open this bootcamp folder → paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md) into Cursor. Connect Supabase + Fly + Slack. In `#ai-team` type **`good morning`** or **`hello world`** → bot says Hello World → Atlas→Diggs→Roma→Quinn talk in the thread (no skills, no Anthropic required). Fallback: `POST /demo/meet-the-team`.
2. Then use **[`AFTER_HELLO_WORLD.md`](AFTER_HELLO_WORLD.md)** and this file to add real `Skills/` and production habits.
3. As you build, **edit this same MD** — fill checkboxes, paste URLs. When the lab runs end-to-end, this file *is* your bootcamp deliverable.
4. Do **not** treat this as read-only docs. It’s a living build log + student workbook.

**Status:** `[ ]` Draft scaffold · `[ ]` Hello World live · `[ ]` Bootcamp-ready deliverable  

**Operator / student:** __________________  
**Bootcamp cohort:** Skills mapped onto 4 AI employees (see §2–§3)

---

## 0. What you’re building (mental model)

| Piece | Job |
|-------|-----|
| **Web (Fly)** | Receives Slack / SMS / webhooks. Validates fast. **Enqueues** a row in `tasks`. Never runs the LLM loop. |
| **Worker (Fly)** | Claims `pending` tasks (`claim_task` / `FOR UPDATE SKIP LOCKED`). Runs **Claude Agent SDK** with cwd = that agent’s folder. |
| **Supabase Postgres** | `tasks` = queue **and** agent-to-agent bus. `events` = audit. `thread_id` = memory spine for one job chain. |
| **Agent folder** | Identity + routing + skills. Where instructions live (see §1). |
| **Channels** | How humans talk in. Slack first; SMS/Discord/WhatsApp optional adapters into the **same** enqueue API. |

**Rule of thumb:** *Skills* are capabilities. *Agents* are employees with a job. Humans talk to people (“hey Atlas…”). Agents talk to each other by **creating tasks**, not by calling each other’s code.

```
Human (Slack / SMS / …)
        ↓
   Fly web  →  Supabase tasks (thread_id)
        ↓
   Fly worker claims → opens agents/<name>/
        ↓
   CLAUDE.md + TEAM.md + agent.yaml → picks skill → SKILL.md
        ↓
   Need a peer? enqueue(target=diggs, thread_id=same)
   Need a human? reply on same channel/thread (ask back)
        ↓
   result + events  →  reply to human + optional next agent
```

---

## 1. Framework — where instructions live & how a command becomes a skill run

This is the part most people miss. The agent does **not** magically “know” everything. It walks a fixed folder contract every run.

### 1.1 Folder structure (example team)

```
your-agent-platform/
├── TEAM.md                          # ★ Master team architecture (ALL agents read this)
├── CLAUDE.md                        # Optional root: platform rules for Cursor builders
├── app/                             # FastAPI web + dispatcher (no agent judgment here)
├── Skills/                          # Shared skill packs (source of truth)
│   ├── market-analysis/SKILL.md
│   ├── buy-box/SKILL.md
│   ├── siftmap-data/SKILL.md
│   ├── filters-and-fields/SKILL.md
│   ├── skip-trace/SKILL.md
│   ├── deep-prospecting/SKILL.md
│   ├── buyer-finder/SKILL.md
│   ├── deep-dive/SKILL.md
│   ├── underwrite/SKILL.md
│   ├── comping/SKILL.md
│   ├── rehab-estimate/SKILL.md
│   ├── offer-summary/SKILL.md
│   ├── qa-checklist/SKILL.md
│   ├── kpi-digest/SKILL.md
│   ├── sop-lookup/SKILL.md
│   └── training-manual/SKILL.md
├── agents/
│   ├── atlas/                       # Analysis employee
│   │   ├── agent.yaml               # Routing: name, channels, task_types → skill hints
│   │   ├── CLAUDE.md                # Persona, ask-back rules, which Skills/ it may use
│   │   ├── TEAM.md                  # Symlink or copy of root TEAM.md (must be in cwd)
│   │   └── .claude/skills/          # Symlink → ../../../Skills (SDK discovery path)
│   ├── diggs/
│   ├── roma/
│   └── quinn/
├── supabase/schema.sql
├── Dockerfile
├── fly.toml
└── AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md  # THIS FILE
```

**Skill layout note:** keep canonical skills in root `Skills/`. Each agent’s `.claude/skills` is a **symlink** (or Dockerfile copy) so the Claude Agent SDK finds `SKILL.md` under `<cwd>/.claude/skills/<skill-name>/`. Runner must pass `setting_sources=["project"]` and `skills="all"` (off by default).

### 1.2 What each instruction file is for

| File | Lives where | Who reads it | Purpose |
|------|-------------|--------------|---------|
| **`TEAM.md`** | Repo root (+ in each agent cwd) | Every agent, every run | Org chart: who exists, what each skill does, who owns it, how to hand off |
| **`agents/<name>/CLAUDE.md`** | Agent folder | That agent only | Persona, boundaries, ask-back rules, “always load TEAM.md”, channel voice |
| **`agents/<name>/agent.yaml`** | Agent folder | Platform router + agent | `task_types`, Slack/SMS channel ids, optional prompt templates per task type |
| **`Skills/<skill>/SKILL.md`** | Shared Skills/ | Agent when it selects that skill | Step-by-step playbook, inputs required, outputs, when to ask human, scripts to run |
| **`tasks` row (Postgres)** | Supabase | Worker injects into run | The *command*: `task_type`, `payload`, `thread_id`, reply channel |
| **`events` rows** | Supabase | Humans + later agents | Audit / memory crumbs: enqueued, claimed, asked_human, handed_off, done |

### 1.3 Lifecycle — command → skill → ask-back → peer handoff

```
1. INGRESS     Human: "Atlas, run market analysis for Hillsborough"
               Slack (or SMS) → POST /slack/events (or /webhooks/sms)
               Web maps channel/mention → target_agent=atlas
               Enqueue task_type=market_analysis, payload={text, place, …}, thread_id=T

2. CLAIM       Worker claim_task(p_agent='atlas')
               cwd = agents/atlas/
               SDK loads CLAUDE.md + .claude/skills/* + TEAM.md

3. ORIENT      Agent reads:
               - This task’s payload (what was asked)
               - TEAM.md (who can help if I’m missing pieces)
               - agent.yaml task_type → which skill family to open

4. SELECT      Opens Skills/market-analysis/SKILL.md (example)
               Follows steps. If a required input is missing → ASK BACK (step 5).
               If work belongs to another employee → HANDOFF (step 6).

5. ASK BACK    Incomplete / ambiguous / needs approval:
               Post question on the SAME channel + thread (Slack ts / SMS reply).
               Optionally set task status waiting_human; do NOT invent critical facts.
               Human replies → new message same thread_id → agent resumes.

6. HANDOFF     e.g. Atlas needs owner phones Diggs owns:
               enqueue(target_agent='diggs', task_type='skip_trace',
                       thread_id=T, source='agent:atlas',
                       payload={…context Atlas already gathered…})
               Atlas may wait or finish its slice; Diggs claims next.
               Same thread_id = shared memory spine for the whole job.

7. COMPLETE    Write result JSON, log events, reply to human with summary.
               Never dump raw API keys / full PII dumps into public channels.
```

### 1.4 Memory (what “remembering” means here)

| Layer | Mechanism | Use |
|-------|-----------|-----|
| **Thread memory** | `tasks.thread_id` shared across handoffs | One human ask → multi-agent story; `SELECT * FROM tasks WHERE thread_id = T` |
| **Audit memory** | `events` table | Who claimed, asked, handed off, failed |
| **Channel memory** | Slack thread_ts / SMS conversation id stored on the task | Replies land where the human is looking |
| **Long-term playbooks** | `SKILL.md`, SOPs under Quinn, account docs | Durable knowledge — not chat history |
| **Optional ticket** | `tickets` / `messages` tables | Support-style cases with email verification, etc. |

Agents should **read prior tasks on the same `thread_id`** before redoing work Diggs already finished. Put that rule in every `CLAUDE.md`.

### 1.5 Ask-back rules (put in every CLAUDE.md)

- If a skill lists **required inputs** and any are missing → ask the human; don’t guess.
- If the action is irreversible / high-risk → ask for confirmation.
- Prefer one short clarifying question over a long interrogation.
- Always reply on the **same ingress thread** (Slack thread or SMS conversation).
- After the human answers, continue the **same `thread_id`**.

---

## 2. Master team architecture (`TEAM.md`)

Every agent loads this. When you add a skill or a fifth agent, **update `TEAM.md` first** — that’s how Diggs learns Atlas suddenly can do a new map layer.

### 2.1 Example `TEAM.md` (paste into repo root; keep updated)

```markdown
# Team architecture — Real Estate AI Operator Bootcamp

## Employees

| Agent | Role | Slack channel | Owns skills |
|-------|------|---------------|-------------|
| Atlas | Analysis | #atlas-analysis | market-analysis, buy-box, siftmap-data, filters-and-fields |
| Diggs | Research | #diggs-research | skip-trace, deep-prospecting, buyer-finder, deep-dive |
| Roma  | Sales Assistant | #roma-sales | underwrite, comping, rehab-estimate, offer-summary |
| Quinn | Operations | #quinn-ops | qa-checklist, kpi-digest, sop-lookup, training-manual |

## Skill directory (who to call)

| Skill | Owner | When to hand off to them |
|-------|-------|---------------------------|
| market-analysis | Atlas | Need market / zip / county framing |
| buy-box | Atlas | Need investor criteria encoded |
| siftmap-data | Atlas | Need map layers / saved geo filters |
| filters-and-fields | Atlas | Need DataSift filters / custom fields |
| skip-trace | Diggs | Need phones / emails / owner contact |
| deep-prospecting | Diggs | Need multi-step farm / absentee packs |
| buyer-finder | Diggs | Need buyer list for a property |
| deep-dive | Diggs | Need LLC / entity investigation |
| underwrite | Roma | Need offer range / UW packet |
| comping | Roma | Need comps rationalized |
| rehab-estimate | Roma | Need rehab $ bands |
| offer-summary | Roma | Need short sales-ready summary |
| qa-checklist | Quinn | Need QA pass on a batch |
| kpi-digest | Quinn | Need KPI snapshot |
| sop-lookup | Quinn | Need SOP / process answer |
| training-manual | Quinn | Need training draft (human publishes) |

## Handoff protocol

1. Never pretend you have a skill you don’t own — enqueue the owner.
2. Reuse thread_id. source = agent:<your_name>. hop += 1 (platform enforces MAX_HOPS).
3. Payload must include: what you already know, what you need back, reply channel.
4. Do not enqueue yourself. Prefer one clear peer task over a chain of vague ones.
5. When your peer finishes, read their task.result on this thread_id before continuing.
```

**Checkbox:** `[ ]` Root `TEAM.md` created · `[ ]` Copied/linked into each agent cwd · `[ ]` Updated whenever skills change

---

## 3. The four agents — example skills mapped

Skills below are **examples** for the course. Folder names = `Skills/<name>/`. Task types in `agent.yaml` usually use underscores (`market_analysis`) while folders use kebab-case (`market-analysis`).

### 3.1 Atlas — Analysis Agent

**Owns (bootcamp track):** Market Research · Records / SiftMap / Filters / Custom Fields · Buy Box · SiftMap new data

| Skill folder | Example `SKILL.md` job | Human says | May hand off to |
|--------------|------------------------|------------|-----------------|
| `market-analysis` | Market stats, trends, zip/county brief | “Atlas, run market analysis for Hillsborough” | Diggs if owner-level research needed |
| `buy-box` | Capture/apply buy-box rules | “Atlas, update buy box: cash &lt;250k, 3/2+, B/C” | Quinn if SOP must change |
| `siftmap-data` | Layers, saved map filters, geo scopes | “Atlas, SiftMap tax delinquent + absentee in 33606” | — |
| `filters-and-fields` | Filter presets + custom fields pack | “Atlas, install standard filter + field pack” | Quinn for QA after |

**Channels:** Slack `#atlas-analysis` · optional SMS alias `atlas`  
**Task types:** `market_analysis`, `buy_box`, `siftmap_data`, `filters_and_fields`

---

### 3.2 Diggs — Research Agent

**Owns (bootcamp track):** Deep Prospecting · Skip Tracing · Deep Dives · Buyer Finder

| Skill folder | Example `SKILL.md` job | Human says | May hand off to |
|--------------|------------------------|------------|-----------------|
| `datasift-record-lookup` **(live)** | Read-only CRM record pull — owner, phones, status, pipeline, notes, activity | “Diggs, pull the DataSift record for 123 Main St” | Roma for UW once the record is pulled |
| `skip-trace` | Phones/emails/owners from list or address | “Diggs, skip trace today’s 25 leads” | Quinn for QA on bad numbers |
| `deep-prospecting` | Multi-step prospect research packs | “Diggs, deep prospect top absentee owners in this farm” | Atlas for market context; Roma if deal-ready |
| `county-records` | Playwright against county recorder/appraiser UIs when there’s no API | “Diggs, pull county records for 123 Main, Hillsborough” | Roma after data is clean |
| `buyer-finder` | Rank likely buyers | “Diggs, find buyers for this East Tampa 3/2” | Roma for UW before outreach |
| `deep-dive` | LLC / entity / linked assets | “Diggs, deep dive Acme Holdings LLC” | Roma if underwriting the asset |

**Browser note:** County / portal work is a **Playwright skill** on Diggs (worker with Chromium), not a separate cloud desktop. Prefer APIs (e.g. DataSift) when available.

**Channels:** `#diggs-research` · SMS alias `diggs`  
**Task types:** `record_lookup` (live), `skip_trace`, `deep_prospecting`, `buyer_finder`, `deep_dive`

---

### 3.3 Roma — Sales Assistant Agent

**Owns (bootcamp track):** Underwriting · Comping · Rehab estimations  
**Ships with Bobby underwriter methodology** in `agents/roma/brain/` (no skills installed yet).

| Skill folder | Example `SKILL.md` job | Human says | May hand off to |
|--------------|------------------------|------------|-----------------|
| `comping` | Neighborhood-first comps / ARV | “Roma, comps for 123 Main” | — |
| `rehab-estimate` | Rehab + CapEx matrix | “Roma, rehab estimate 123 Main” | — |
| *(task)* `quick_screen` / `underwrite` | Full Bobby-style pipeline | “Roma, underwrite 123 Main St” | Diggs for the CRM record pull |

**Channels:** `#roma-sales` · SMS alias `roma`  
**Task types:** `quick_screen`, `underwrite`, `offer_summary`

---

### 3.4 Quinn — Operations Agent

**Owns (bootcamp track):** SOP & training manuals · QA · KPIs

| Skill folder | Example `SKILL.md` job | Human says | May hand off to |
|--------------|------------------------|------------|-----------------|
| `qa-checklist` | QA pass on a batch / build | “Quinn, QA today’s skip-trace batch” | Diggs to re-run bad rows |
| `kpi-digest` | Format / post KPI snapshot | “Quinn, yesterday’s KPIs” | — |
| `sop-lookup` | Answer from SOPs | “Quinn, SOP for first-touch SMS?” | — |
| `training-manual` | Draft training section (human publishes) | “Quinn, draft training: filter preset hygiene” | Atlas/Diggs/Roma for subject-matter review task |

**Channels:** `#quinn-ops` · SMS alias `quinn`  
**Task types:** `qa_checklist`, `kpi_digest`, `sop_lookup`, `training_manual`

---

### 3.5 Example skill stub (`Skills/market-analysis/SKILL.md`)

Builders expand these stubs into real playbooks; structure stays the same:

```markdown
# Skill: market-analysis
Owner: Atlas
Required inputs: place (city/county/zip), goal (brief | full)
Optional: buy_box_id, comparables_window

## Steps
1. Confirm place + goal. If missing → ask_back on thread.
2. Gather market stats (define your data sources here).
3. Write a short brief: demand, price bands, risks, next filter ideas.
4. If caller needs owner contact lists → handoff Diggs deep-prospecting or skip-trace
   with thread_id + this brief in payload.
5. Return result: { summary, metrics[], recommended_filters[] }

## Ask-back triggers
- Place ambiguous (“Tampa” vs county vs zip)
- Goal unclear (marketing fluff vs filter-ready)

## Do not
- Skip-trace yourself (that’s Diggs)
- Invent comps for underwriting (that’s Roma)
```

**Checkbox:** `[ ]` All 16 example skill folders exist with `SKILL.md` stubs · `[ ]` Each agent CLAUDE.md lists only its owned skills · `[ ]` TEAM.md skill table matches folders

---

## 4. Agent-to-agent tasks (making it a real team)

### 4.1 Pattern

```
Atlas task (thread T) — market analysis done
  └─ enqueue(
       target_agent='diggs',
       task_type='deep_prospecting',
       thread_id=T,
       source='agent:atlas',
       payload={ place, brief, what_i_need: 'top 10 absentee packs' },
       slack_channel / sms_from = original human reply target
     )
Diggs task (thread T) — result written
  └─ Atlas or Roma may enqueue next hop, same T
Human sees one Slack/SMS thread; DB shows the full chain.
```

### 4.2 Platform rules (enforce in `enqueue`)

- Reuse **`thread_id`**
- **`source='agent:<name>'`**
- **`hop`** increments; reject if `hop > MAX_HOPS` (e.g. 10)
- No self-enqueue
- Peer payload includes **context already gathered** (don’t make Diggs re-ask the human what Atlas knows)
- On peer `done`, downstream agent **reads `tasks` for this thread** before acting

### 4.3 Worked example

Human → Atlas: *“Build a plan for 33606 tax-delinquent absentees.”*

1. Atlas runs `siftmap-data` + `market-analysis`  
2. Atlas handoff → Diggs `deep-prospecting` + `skip-trace`  
3. Diggs handoff → Roma `underwrite` on the top 3 addresses  
4. Roma handoff → Quinn `qa-checklist` before anyone dials  
5. Quinn asks human (ask-back): “OK to start outreach on these 3?”  

All one `thread_id`. That’s the product demo for the course.

---

## 5. Human channels — Slack or Discord, SMS optional

Same bus. Different **adapters** on the web process. Prefer channels where identity is tied to a workspace, not a random phone number.

### 5.1 Recommendation

| Channel | When | Security / ops notes |
|---------|------|----------------------|
| **Slack** | Day-1 desk | Workspace SSO, channels, audit, threaded ask-back. Events URL `/slack/events`. |
| **Discord** | Day-1 desk, same Hello World | One bot, Message Content Intent, gateway process. API: https://docs.discord.com/developers/reference |
| **SMS / text** | Power users who want “text my agent” | Use a **vendor number** (Twilio etc.) + **allowlist** of phone numbers → agent. Do **not** open a public inbox that any stranger can text commands into. |
| **WhatsApp** | International teams already on WA Business | Business API + allowlisted senders; treat like SMS. |

**Course rule:** ship Slack or Discord. Same bus, same Atlas → Diggs → Roma → Quinn handoff. Add SMS only with an allowlist. Don’t teach “any phone can wake Roma.”

### 5.2 Slack bot (initial path — build this)

1. [api.slack.com/apps](https://api.slack.com/apps) → Create app → Bot scopes: `chat:write`, `app_mentions:read`, `channels:history`, `channels:read` (+ private as needed).  
2. Install → `SLACK_BOT_TOKEN` (`xoxb-…`) + `SLACK_SIGNING_SECRET`.  
3. Event URL (after Fly deploy): `https://your-app.fly.dev/slack/events`  
4. Bot events: start with `app_mention` (less noise than all channel messages).  
5. Create `#atlas-analysis`, `#diggs-research`, `#roma-sales`, `#quinn-ops`, `#ai-team` — invite the bot.  
6. Map channel → agent in `agent.yaml` / router. Mentions in `#ai-team` can triage or ask which employee.

**Ask-back:** worker posts clarifying questions **in the Slack thread** (`thread_ts`). Human reply with same thread → enqueue resume task with same `thread_id`.

**Checkbox:** `[ ]` Slack app · `[ ]` Events verified · `[ ]` Four channels · `[ ]` Mention → task → threaded reply

### 5.2b Discord bot (same Hello World, other desk)

One bot for the team. The worker posts with the Discord REST API. A gateway process reads the channel. Reference: https://docs.discord.com/developers/reference

1. [discord.com/developers/applications](https://discord.com/developers/applications) → four applications: Atlas, Diggs, Roma, Quinn. Copy each bot token.
2. Enable **Message Content Intent** on every bot.
3. Invite each bot (scope `bot`) with the OAuth permission set in README.md → Discord Hello World. Create channel `ai-team`.
4. `fly secrets set DISCORD_BOT_TOKEN_ATLAS=... DISCORD_BOT_TOKEN_DIGGS=... DISCORD_BOT_TOKEN_ROMA=... DISCORD_BOT_TOKEN_QUINN=... DISCORD_AI_TEAM_CHANNEL=ai-team` then `fly scale count discord=1`.
5. Type `good morning` in that channel. Replies attach to your message.

**Checkbox:** `[ ]` Bot token on Fly · `[ ]` Message Content Intent · `[ ]` `discord` process running · `[ ]` Hello World chain in `#ai-team`

### 5.3 SMS / text adapter (optional module)

```
Twilio (or similar) number
    → POST /webhooks/sms  (signature validate)
    → allowlist: from_number ∈ APPROVED_PHONES
    → parse: "atlas: market analysis for 33606"  OR  default agent per number
    → enqueue same as Slack (store sms_from, sms_message_sid for reply)
    → on ask-back / done: Twilio reply to that number
```

| Secret / config | Purpose |
|-----------------|--------|
| `TWILIO_ACCOUNT_SID` / `TWILIO_AUTH_TOKEN` / `TWILIO_FROM_NUMBER` | Send/receive |
| `SMS_ALLOWLIST` | Comma-separated E.164 numbers that may command agents |
| `SMS_DEFAULT_AGENT` | Optional default if message doesn’t name Atlas/Diggs/Roma/Quinn |

**Security callouts for the course:**

- Random public SMS to the agent number = **hostile ingress**. Allowlist or don’t ship SMS.  
- Prefer Slack for anything that can move money, change CRM, or export PII.  
- Log SMS ingress in `events` like Slack.  
- Same TEAM.md / skills / handoffs — SMS must not become a second brain.

**Checkbox (optional):** `[ ]` Twilio number · `[ ]` Allowlist set · `[ ]` Signature verify · `[ ]` Text → task → text reply · `[ ]` Ask-back over SMS works

### 5.4 Discord / WhatsApp (later)

Same pattern as SMS: verify signatures, **allowlist** guild/users or WA senders, map to `target_agent`, enqueue, reply on same conversation id. Document adapters in this MD when you add them; don’t fork agent logic.

---

## 6. Course outcomes

By the end, a teammate can:

- [ ] Explain where `TEAM.md`, `CLAUDE.md`, `agent.yaml`, and `SKILL.md` live and how a run loads them  
- [ ] Set up Claude API key + Cursor  
- [ ] Create Supabase + Fly and connect **MCP** for both  
- [ ] Scaffold platform + four agents + example skills via the setup prompt  
- [ ] Wire **Slack** end-to-end (mention → skill → ask-back → reply)  
- [ ] Demonstrate one **agent→agent** handoff on a shared `thread_id`  
- [ ] (Optional) Add allowlisted **SMS**  
- [ ] Update **this MD** into the finished handout  

---

## 7. Module A — Claude setup

### A1. API key

1. **[https://platform.claude.com](https://platform.claude.com)** → API Keys → Create.  
2. Store offline; set `ANTHROPIC_API_KEY` in `.env` locally and as a Fly secret in prod.  
3. Set spend guards: `DAILY_USD_CAP`, per-task `AGENT_MAX_BUDGET_USD`.

**Checkbox:** `[ ]` Key created · `[ ]` Not in git

### A2. Cursor IDE

1. Install Cursor → open the agent-platform folder.  
2. Use Claude for scaffolding.  
3. Enable Supabase MCP + Fly MCP (§9–§10).

**Checkbox:** `[ ]` Cursor open on repo

---

## 8. Module B — Scaffold checklist

After the initial prompt (§12):

- [ ] `TEAM.md` at root with all four employees + skill directory  
- [ ] `agents/{atlas,diggs,roma,quinn}/` each with `agent.yaml`, `CLAUDE.md`, `TEAM.md`, `.claude/skills` → `Skills/`  
- [ ] `Skills/<sixteen example skills>/SKILL.md` stubs  
- [ ] `app/` web enqueue + worker claim + SDK runner (`setting_sources=["project"]`, `skills="all"`)  
- [ ] Handoff helper: `enqueue(..., source=agent:…, thread_id=…, hop=…)`  
- [ ] Slack route + optional SMS route stubs  
- [ ] `supabase/schema.sql` seeds four agents  

---

## 9. Module C — Supabase

1. Create project at [supabase.com](https://supabase.com).  
2. Run `supabase/schema.sql` (tasks, agents, events, `claim_task`, seed atlas/diggs/roma/quinn).  
3. Copy DB **URI** → `DATABASE_URL`.  
4. Connect **Supabase MCP** in Cursor; test list tables.

**Project ref:** `________________`  
**Checkbox:** `[ ]` Schema · `[ ]` Four agent rows · `[ ]` MCP green

---

## 10. Module D — Fly.io

1. [fly.io](https://fly.io) + `flyctl` + `fly auth login`.  
2. `fly.toml`: processes **web** + **worker**.  
3. Secrets: `ANTHROPIC_API_KEY`, `DATABASE_URL`, `SLACK_*`, `WEBHOOK_SHARED_SECRET`, optional Twilio/SMS allowlist.  
4. `fly deploy` → `fly scale count web=1 worker=1` → `GET /health`.  
5. Connect **Fly MCP**; test logs.

**Fly URL:** `https://________________.fly.dev`  
**Checkbox:** `[ ]` Deployed · `[ ]` MCP green

---

## 11. Module E — Prove the framework

Run these demos and paste links/screenshots into the changelog:

| Demo | Passes when |
|------|-------------|
| Slack → Atlas skill | Mention in `#atlas-analysis` runs `market-analysis`, threaded reply |
| Ask-back | Atlas asks for missing zip; human answers; run continues same `thread_id` |
| Handoff | Atlas enqueues Diggs; both rows share `thread_id`; human gets combined outcome |
| Memory | Second message “continue” loads prior task results on that thread |
| (Optional) SMS | Allowlisted phone texts `atlas: …` and gets a reply |

---

## 12. Initial scaffolding prompt (paste into Cursor Agent)

**Prefer this bootcamp folder:** use `STARTER_PROMPT.md` first. Use the prompt below only if you’re rebuilding from an empty repo.

```text
Follow AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md and scaffold the AI employee team.
You may copy patterns from this Hello World lab (bus, meet-the-team demo, four agents).

Architecture:
- FastAPI web (enqueue only) + worker (claim + Claude Agent SDK).
- Supabase Postgres bus: tasks, agents, events, claim_task; thread_id + hop for handoffs.
- Fly: fly.toml web+worker, Dockerfile, start.sh, .env.example.
- Root TEAM.md = master org chart + skill directory (all agents must load it).
- Four agents: atlas, diggs, roma, quinn — each with agent.yaml, CLAUDE.md,
  copy/symlink of TEAM.md, and .claude/skills → ../../Skills (or ../../../Skills).
- Create Skills/ with the example skill folders from §3 of the course doc;
  each has a SKILL.md stub (required inputs, steps, ask-back, handoff hints).
- CLAUDE.md for each agent: persona, owned skills only, ask-back rules,
  “read TEAM.md”, “handoff via enqueue don’t fake peer skills”, “read prior tasks on thread_id”.
- Slack: /slack/events with signature verify + app_mention → enqueue.
- Stub /webhooks/sms with Twilio signature + SMS_ALLOWLIST (disabled until secrets set).
- Runner: setting_sources=["project"], skills="all", permission_mode appropriate for unattended.
- Enforce MAX_HOPS; source=agent:<name> on handoffs; no self-enqueue.
- Do not commit secrets.

After scaffold: pause for my keys. Then Supabase MCP apply schema; Fly MCP secrets + deploy.
Update checkboxes and URLs in AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md as we go.
```

---

## 13. Security & cost

| Guardrail | Why |
|-----------|-----|
| Web never runs the agent loop | Timeouts + blast radius |
| Secrets only in Fly / `.env` | No keys in git |
| Slack (or allowlisted SMS) only | No open “text the agent from anywhere” |
| Per-task + daily USD caps | Runaway Claude spend |
| Ask-back on missing inputs | Don’t invent critical facts |
| Handoffs via bus, not shared god-prompt | Clear ownership as skills grow |
| Update TEAM.md when skills change | Peers discover new capabilities |

---

## 14. Bootcamp skill → agent map

| Bootcamp skill | Agent | Example skill folders |
|-------------|-------|------------------------|
| Market Research | Atlas | `market-analysis` |
| Records / SiftMap / Filters / Custom Fields | Atlas | `siftmap-data`, `filters-and-fields` |
| Deep Prospecting | Diggs | `deep-prospecting` |
| Underwriting / Comping / Rehab | Roma | `underwrite`, `comping`, `rehab-estimate` |
| Buyer Finder | Diggs → optional Roma | `buyer-finder` → `underwrite` |
| SOP / Training | Quinn | `sop-lookup`, `training-manual` |
| QA / KPIs | Quinn | `qa-checklist`, `kpi-digest` |

---

## 15. Deliverable definition

Course-ready when:

1. [ ] Fly URL + Supabase project ref filled  
2. [ ] All four agents respond on Slack  
3. [ ] One recorded ask-back + one recorded handoff (same `thread_id`)  
4. [ ] `TEAM.md` + 16 skill stubs present  
5. [ ] Second teammate can reproduce from **only this file**  
6. [ ] (Optional) Allowlisted SMS documented  

### Secrets inventory (names only)

| Name | Used by |
|------|---------|
| `ANTHROPIC_API_KEY` | Worker |
| `DATABASE_URL` | Web + worker |
| `SLACK_BOT_TOKEN` / `SLACK_SIGNING_SECRET` | Web (+ worker posts) |
| `WEBHOOK_SHARED_SECRET` | Web |
| `TWILIO_*` / `SMS_ALLOWLIST` | Web (optional SMS) |

---

## 16. Changelog

| Date | Who | Change |
|------|-----|--------|
| 2026-11-05 | Bootcamp | Initial draft: four agents + setup path |
| 2026-11-05 | Bootcamp | Framework: instruction locations, Skills/ layout, TEAM.md, memory, handoffs, Slack-first + SMS/Discord/WA notes |
| 2026-11-05 | Bootcamp | Hello World lab + STARTER_PROMPT (meet-the-team handoff, no skills) |
| 2026-11-05 | Bootcamp | Rebranded as Real Estate AI Operator Bootcamp; removed external-platform verbiage |

---

*Keep editing until the checkboxes are the certificate of completion.*
