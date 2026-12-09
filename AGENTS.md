# AGENTS.md — Real Estate AI Operator

You are helping a **real estate operator** build an AI employee team. This file is the project entry point for any coding agent. Don't invent a different architecture.

**Humans who just opened this folder:** start with [`START_HERE.md`](START_HERE.md). Then paste [`STARTER_PROMPT.md`](STARTER_PROMPT.md).

**Your first setup move:** after the IDE is open and you can talk to the operator, run the [`brain/interview.md`](brain/interview.md) so `brain/` pages get filled. Empty "Not filled in." templates are skipped by the runner.

---

## What exists right now

| Employee | Role | Live skills |
|----------|------|-------------|
| **Atlas** | Analysis | none |
| **Diggs** | Research | `datasift-record-lookup` (read-only DataSift record lookup) |
| **Roma** | Sales Assistant | `lead-management-kpi-qa` (read-only Lead Management KPI + STAB'M QA, 8:54 AM ET → `#roma`) |
| **Quinn** | Operations | none |

- Chat: **Discord first**, Slack second (`CHAT_PLATFORM`; rooms in `channels.yaml`).
- `#general` (team room): all four bots. Untagged → Atlas (lead). `@Name` or "diggs, …" → that agent. `hello world` → full intro chain.
- Agents chat on **Anthropic**. After a skill tool runs, the skill's A/B-picked model writes the reply.
- **DataSift** is the core API (`DATASIFT_API_KEY`; also set `REISIFT_API_KEY` to the same value for catalog skills).
- Operator facts: `brain/` (from the interview).
- **DataSift-first:** new skills use the DataSift API as the primary data path. Optional vendor APIs are documented in the skill, not required to run.
- Catalog skill bodies are **not** in this repo. Instructors promote them into `Skills/` over time. Local-only notes for Tyler/Ty: `internal/` (gitignored).
- Not wired: SMS send, dialer, county scraper.

**How it runs:** `app/gateway.py` → Discord or Slack gateway → `app/inbox.py` + `app/channels.py` → task bus → `app/dispatcher.py` → `app/runner.py` → `app/chat.py`. Scheduler runs inside the dispatcher from each `agent.yaml` `schedules:`.

**Layers:** agent (employee) owns skills; a skill is `SKILL.md` + tool adapter + Python script; bolt-on **apps** (SMS / dialer / scrapers) are separate machines, not skills. Teach operators this before they build: [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md).

System prompt per agent: `agent.yaml` + root `TEAM.md` + filled `brain/` pages + `agents/<name>/CLAUDE.md` + installed `SKILL.md`. (Each employee's persona file is still named `CLAUDE.md` inside their folder.)

---

## Doc map

| File | When |
|------|------|
| **`AGENTS.md` (this file)** | Always first for the AI |
| `START_HERE.md` | Human tutorial — point them here |
| `STARTER_PROMPT.md` | Paste into the AI to walk setup |
| `README.md` | Product / technical overview |
| `guides/HOW_THE_PIECES_FIT.md` | Agent / skill / script / app — explain before they build |
| `brain/interview.md` | First setup interview |
| `scripts/catalog_doctor.py` | Which `.env` names are set (never prints values) |
| `guides/README.md` | One guide per task — follow that guide when asked |
| `guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md` | Private GitHub repo + Actions lint + Fly deploy |
| `guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md` | Supabase + Fly |
| `TEAM.md` | Org chart injected into every agent |
| `internal/` (gitignored) | Tyler + Ty plan / not-added — do not commit |

---

## Hard rules

- Don't give an agent a capability in its persona or intro that it doesn't have.
- New/changed skills: A/B with `scripts/ab_test_skill.py <skill> --apply`, then `scripts/install_skill.py <skill> <agent>`. Never copy skill folders by hand. Rules: `reference/models.md`.
- DataSift: `reference/datasift-api.md` + https://developers.datasift.ai/ — don't invent endpoints.
- Secrets in `.env` / Fly only. Never commit or print them. Operator pastes keys into `.env` themselves.
- Before every commit: `ruff check .` and `python scripts/check.py`. Push to `main` deploys when Actions + Fly are connected.
- Beginners: OS-specific commands, one step at a time, say when something needs their approval.
- Web never runs agents — only `/health` and task inspection.
