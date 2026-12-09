# Start here

You're setting up four AI employees — **Atlas, Diggs, Roma, Quinn** — that work in your **DataSift** account and talk to you in **Discord** (first choice) or **Slack**. You don't need to code. Your AI assistant does the technical work while you paste keys and approve steps.

---

## 1. Tools (about 10 minutes)

| If you… | Use | Guide |
|---|---|---|
| Don't know, or already use VS Code | **VS Code + Claude Code** (recommended) | [`guides/SETUP_VS_CODE.md`](guides/SETUP_VS_CODE.md) |
| Prefer the Claude app | **Claude desktop → Code tab** | [`guides/SETUP_CLAUDE_DESKTOP.md`](guides/SETUP_CLAUDE_DESKTOP.md) |
| Already use Cursor | **Cursor** | [`guides/SETUP_CURSOR.md`](guides/SETUP_CURSOR.md) |

Also install **before** you start (bring these to an in-person session too):

1. **Python 3.12+** — [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH**.
2. **Git** — [git-scm.com](https://git-scm.com/) / [downloads](https://git-scm.com/downloads). Defaults are fine. Clone and push through your IDE. You do **not** need the GitHub CLI (`gh`).
3. **Fly CLI** — when you deploy: [fly.io/docs/hands-on/install-flyctl](https://fly.io/docs/hands-on/install-flyctl/).

Close and reopen the terminal after installing. Bring a laptop.

---

## 2. Get the project

Repo: [`reisift/AI-Operator`](https://github.com/reisift/AI-Operator) (private — ask for an invite).

In **VS Code or Cursor**: Command Palette → **Git: Clone** → paste `https://github.com/reisift/AI-Operator.git` → pick a folder → **Open**. Sign in to GitHub when asked.

That folder should contain `START_HERE.md`, `AGENTS.md`, and `STARTER_PROMPT.md`.

---

## 3. Open the AI and start the interview

1. Open this folder in your IDE so Explorer shows the files.
2. Make sure Claude (or Cursor Agent) can see the project.
3. Paste the prompt in [`STARTER_PROMPT.md`](STARTER_PROMPT.md).

**First job after the AI says hello:** walk [`brain/interview.md`](brain/interview.md). Fill in the business, you, voice, roles, and bio pages. Empty templates stay skipped until then. The agents read those pages so they know who you are.

Then the AI continues setup: `.env`, Discord (or Slack), Hello World.

---

## Accounts

| Account | For | Required? |
|---|---|---|
| **GitHub** | Your private copy + automatic checks / deploy | Yes |
| **DataSift** Open API key | The data the team works on | Yes |
| **Discord** server you own (or Slack workspace) | Where you talk to them | One of them |
| **Anthropic API key** ([platform.claude.com](https://platform.claude.com)) | Employee replies in chat | Yes |
| **Claude Pro** (or Cursor) | The coding assistant helping you | Yes |
| **OpenRouter** | Cheaper models for skills / A/B | Yes for class (create before an in-person event) |
| **Supabase** + **Fly** | 24/7 in the cloud (~$10–15/mo on Fly) | Yes for class cloud path (create before an in-person event) |

Your **Claude plan** pays for the coding assistant. The **Anthropic API key** pays for Atlas / Diggs / Roma / Quinn. You need both.

---

## Done when (setup)

| Milestone | You can… |
|---|---|
| **Brain** | `brain/` filled from the interview |
| **Hello World** | `hello world` in `#general` → all four introduce themselves |
| **Chat** | Talk in an agent channel, or `@` someone in `#general` |
| **Live skills** | Diggs looks up an address; Roma's report runs (or `run_schedule_now`) |
| **Your repo** | Private GitHub repo; every push is lint-checked |
| **Cloud** | Same team on Fly; push to `main` deploys |

| Employee | Already installed |
|---|---|
| Atlas | none — ready for skills you add |
| Diggs | `datasift-record-lookup` (read-only) |
| Roma | `lead-management-kpi-qa` daily at 8:54 AM ET → `#roma` (read-only) |
| Quinn | none — ready for skills you add |

Those two skills are already mapped. You do not install them. Nothing they do changes your DataSift data.

---

## Discord `#general`

Invite **all four** bots to `#general`.

- Untagged message → **Atlas** (the lead) answers for the team.
- `@Diggs` or "diggs, …" → Diggs answers.
- `hello world` / `meet the team` → all four introduce themselves in order.

Same idea as a shop floor: name who you want, or talk to the room lead.

---

## After Hello World (do it in this order)

Build against **your DataSift API** first. Extra vendor APIs are optional later. Catalog skills are released by your instructors over time — they are not a dump in this repo.

0. **Know the pieces** — agent (employee) → skill (one job) → Python script (does the work); apps (SMS / scrapers) are separate machines, not skills: [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md).

1. **Make it yours** — time zone, test address, Fly app name: [`guides/MAKE_IT_YOURS.md`](guides/MAKE_IT_YOURS.md).  
   Own GitHub + Actions (lint, then Fly when connected): [`guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md).

2. **Test the skills that already shipped**  
   - Diggs: look up an address that is in your DataSift account.  
   - Roma: `python scripts/run_schedule_now.py roma lead-management-kpi-qa` (or wait for 8:54).

3. **Build one skill of your own** and assign it to an agent.  
   Prefer DataSift (market, comps, lists, reports). Optional: with the Google keys in `.env.example`, an **inbox sweep** or **morning brief** (read-only; never send mail without a human OK).  
   Tell your AI: “Create a skill for Quinn that … following `guides/HOW_TO_ADD_A_SKILL.md`.”  
   That guide covers A/B (`ab_test_skill.py --apply`) and install (`install_skill.py`). Prove it in Discord/Slack before you move on.

4. **More skills** — keep building against DataSift, or install a skill your instructor hands you. Do not duplicate Roma’s 8:54 report.

5. **Apps (later)** — SMS, dialer (parked), county scrapers are separate machines on the same Fly app, not skills. Build them only after skill install is solid. A person approves every text send.

Stuck? [`guides/TROUBLESHOOTING.md`](guides/TROUBLESHOOTING.md), or paste the error and say “fix this, following AGENTS.md.”
