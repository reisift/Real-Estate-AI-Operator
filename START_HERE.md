# Start here

You're setting up five AI employees — **Atlas, Diggs, Reed, Roma, Quinn** — that work in your **DataSift** account and talk to you in **Discord** (first choice) or **Slack**. You don't need to code. Your AI assistant does the technical work while you paste keys and approve steps.

**The short version:** install the tools (step 1), get this folder (step 2), then **paste the starter prompt into your AI** (step 3). The AI walks you through everything after that. Already have this folder open in Claude or Cursor? Go straight to [step 3](#3-paste-the-starter-prompt).

---

## 1. Tools (about 10 minutes)

| If you… | Use | Guide |
|---|---|---|
| Don't know, or already use VS Code | **VS Code + Claude Code** (recommended) | [`guides/SETUP_VS_CODE.md`](guides/SETUP_VS_CODE.md) |
| Prefer the Claude app | **Claude desktop → Code tab** | [`guides/SETUP_CLAUDE_DESKTOP.md`](guides/SETUP_CLAUDE_DESKTOP.md) |
| Already use Cursor | **Cursor** | [`guides/SETUP_CURSOR.md`](guides/SETUP_CURSOR.md) |

Also install **before** you start (bring these to an in-person session too):

1. **Python 3.12 to 3.15** — [python.org/downloads](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH**.
2. **Git** — [git-scm.com](https://git-scm.com/) / [downloads](https://git-scm.com/downloads). Defaults are fine. Clone and push through your IDE. You do **not** need the GitHub CLI (`gh`).
3. **Fly CLI** — when you deploy: [fly.io/docs/hands-on/install-flyctl](https://fly.io/docs/hands-on/install-flyctl/).

Close and reopen the terminal after installing. Bring a laptop.

---

## 2. Get the project

Repo: [`reisift/Real-Estate-AI-Operator`](https://github.com/reisift/Real-Estate-AI-Operator).

In **VS Code or Cursor**: Command Palette → **Git: Clone** → paste `https://github.com/reisift/Real-Estate-AI-Operator.git` → pick a folder → **Open**.

That folder should contain `START_HERE.md`, `AGENTS.md`, and `STARTER_PROMPT.md`.

---

## 3. Paste the starter prompt

1. Open this folder in your IDE so Explorer shows the files.
2. Open the Claude (or Cursor Agent) chat.
3. Copy this, paste it into the chat, and press Enter:

```text
Read STARTER_PROMPT.md and follow the prompt in its box as if I pasted it.
Check what I already have first. Then start at the first thing that isn't done, one step at a time.
```

The AI checks what you already have, shows you a short list, and starts at the first thing that isn't done. You can paste it again any time. The full prompt it follows is in [`STARTER_PROMPT.md`](STARTER_PROMPT.md).

Agents always know DataSift from [`brain/datasift/`](brain/datasift/). After [`brain/interview.md`](brain/interview.md) fills your pages, they also know *your* company.

The AI sets up your `.env`, Discord (or Slack), and your first messages in chat. If you stop partway, tell it “continue my setup.”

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
| **Supabase** + **Fly** | 24/7 in the cloud (~$15–20/mo on Fly) | Yes for class cloud path (create before an in-person event) |

Your **Claude plan** pays for the coding assistant. The **Anthropic API key** pays for Atlas / Diggs / Roma / Quinn. You need both.

---

## Done when (setup)

| Milestone | You can… |
|---|---|
| **DataSift pitch** | `how cool is DataSift` in `#general` → all five weigh in from `brain/datasift/` |
| **Hello World** | `hello world` in `#general` → all five introduce themselves |
| **Your brain** | Interview fills root `brain/` pages (your company) |
| **Chat** | Talk in an agent channel, or `@` someone in `#general` |
| **Live skills** | Diggs looks up an address; Roma's report runs (or `run_schedule_now`) |
| **Your repo** | Private GitHub repo; every push is lint-checked |
| **Cloud** | Same team on Fly; push to `main` deploys |

| Employee | Already installed |
|---|---|
| Atlas | `doors-to-deal`, and the market pieces: weather, counts, unique buyers, value band, Demand Score, farm rank, buy box, closed-deal overlay, leads overlay |
| Diggs | `datasift-record-lookup` (read-only) |
| Roma | `lead-management-kpi-qa` daily at 8:54 AM ET → `#roma`; Friday 3:00 PM ET LM hygiene and 3:05 PM ET Acq hygiene (read-only) |
| Quinn | Daily business brief at 8:00 AM ET in `#quinn` (read-only). Records presets, SiftMap presets, tags, custom lists, task presets, SiftLine, custom fields, statuses, and sequences. Preview first. Saves only after you say yes. |

Those skills are already mapped. You do not install them. Atlas, Diggs, and Roma stay read-only. Quinn can save those account objects after you say yes.

---

## Discord `#general`

Invite **all five** bots to `#general`.

- Untagged job → one owner, the team lead (Atlas as shipped). `Discuss ...` → the whole room answers.
- `@Diggs` or "diggs, …" → only Diggs answers.
- `Atlas, ask Roma and Diggs for advice on ...` → Atlas asks both privately and posts one combined answer.
- `how cool is DataSift` → all five pitch from `brain/datasift/`.
- `hello world` / `meet the team` → all five introduce themselves in order.

Voice is optional and not part of this setup. Text chat is the whole team. If you want them to talk out loud, that is a Discord voice channel later: [`guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md`](guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md). Slack does not have that room.

A few messages inside 4 seconds count as one. Another message in that window resets the 4 seconds.

---

## After the bots are online (do it in this order)

Build against **your DataSift API** first. Extra vendor APIs are optional later. The catalog is [`SiftStack/`](SiftStack/MANIFEST.md). You can read it. A skill there is not installed until it is ported, A/B tested, and installed. Do not install a chain as a skill.

0. **Know the pieces** — agent → skill → script; apps ≠ skills: [`guides/HOW_THE_PIECES_FIT.md`](guides/HOW_THE_PIECES_FIT.md).

1. **In `#general`:** `how cool is DataSift` (team pitch), then `hello world`.

2. **Make the brain yours** — walk [`brain/interview.md`](brain/interview.md) so they know your company too (DataSift pack stays).

3. **Make it yours** — report times, time zone, Fly app name: [`guides/MAKE_IT_YOURS.md`](guides/MAKE_IT_YOURS.md).  
   Own GitHub + Actions: [`guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md).

4. **Test the skills that already shipped**  
   - Optional: in `#diggs`, look up an address you know is in your DataSift account. Type it only there.  
   - Roma: `python scripts/run_schedule_now.py roma lead-management-kpi-qa` (or wait for its scheduled time). `python scripts/setup_schedules.py` lists every report.

5. **Build one skill of your own** and assign it to an agent (DataSift-first).  
   Tell your AI: “Create a skill for Quinn that … following `guides/HOW_TO_CREATE_A_SKILL.md`.” Then add it with `guides/HOW_TO_ADD_A_SKILL.md`.

6. **More skills**, then **apps** later (SMS / scrapers) — person approves every text send. The phone is `SiftStack/apps/SiftPhone`. After Supabase and Fly are connected, ask the AI to set it up. The steps are in that folder's `SETUP.md`.

Stuck? [`guides/TROUBLESHOOTING.md`](guides/TROUBLESHOOTING.md), or paste the error and say “fix this, following AGENTS.md.”
