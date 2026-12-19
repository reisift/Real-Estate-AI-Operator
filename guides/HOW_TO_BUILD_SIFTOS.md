# How to build SiftOS

SiftOS is the screen your AI team lives in. One day it will be the first place you land in DataSift: a platform agent, **Shihan**, talks with you, hands work to the right employee, and helps you build your own agents. Your team (Atlas, Diggs, Reed, Roma, Quinn) sits under it.

Today SiftOS is a read-only dashboard. It shows your team, their skills, their brain, their schedules, what is running, what is waiting on the DataSift API, and what it all costs. You still talk to the team in Discord or Slack. This guide shows how it's built so you can add to it.

## 1. Open it

On your computer, start the web server. You only need this window open while you look.

Windows (PowerShell) or Mac (Terminal), from this folder:

```
python -m uvicorn app.main:app --port 8080
```

Then open http://localhost:8080/os in your browser.

In the cloud, SiftOS is closed until you give it a key:

1. Make up a long random value, for example from a password manager.
2. Put it in `.env` as `SIFTOS_TOKEN=...` and in Fly: `fly secrets set SIFTOS_TOKEN=...` (Fly asks for your approval).
3. Open `https://<your-app>.fly.dev/os?key=<that value>`.

Without the key the page loads but shows no data. Anyone who has the key can see your team's open asks, so treat it like a password.

## 2. The sidebar, and why each item is there

We looked at how AI agent workspaces lay out their sidebars in 2026 (Microsoft Copilot Studio, Salesforce Agentforce Studio, Trinity, OrchKernel, agent-taskbay and others). Almost all of them share the same parts:

| Common part | What it's for | In SiftOS | Reads |
|---|---|---|---|
| Brand + collapse | Where you are; icons-only when narrow | DataSift logo + **OS** tag, collapse button | — |
| New chat with the main agent | One place to ask for anything | **Ask Shihan** (explains Shihan is coming) | — |
| Search (Ctrl K) | Jump to any agent, skill or page | **Search** | everything below |
| Home | Today at a glance | **Home**: counts, the team, model cost | all of it |
| Inbox, with a badge | What needs you: approvals, questions, errors | **Inbox**: Needs you · In flight · Queued | task bus, DataSift rate queue |
| Agent roster, with status dots | Who exists and who is working | **AI Team**: one row per employee, dot lights while working | `agents/*/agent.yaml`, task bus |
| Skills / tools | What each agent can do | **Skills** | installed `SKILL.md` files |
| Knowledge / company brain | What the agents know | **Brain**: core, lanes, shelf | `brain/` |
| Workflows / schedules | Work that runs on its own | **Schedules** | `schedules:` in each `agent.yaml` |
| Usage / costs | What it costs | **Costs** | finished tasks on the bus |
| Connections / settings | Which accounts are linked | **Connections**: which keys are set, never the values | `.env` / Fly secrets |
| Help | How it works | **How SiftOS is built** | — |

The Inbox is the one every product puts near the top: it's where agents ask you for things. In SiftOS, **Needs you** (and the badge next to Inbox) lists every conversation from the last 3 days whose latest turn ended on you:

- **Needs \<input\>**: the employee stopped to ask for something it can't guess, like an address or a board.
- **Which job?**: you said "change that" with more than one job running.
- **Failed**: the task stopped with an error.

It leaves the list the moment you reply in that chat thread. You answer in Discord or Slack; the page only reads. `bus.needs_you()` builds the list from the task bus.

## 3. The design

SiftOS uses the same design as the SiftStack apps (SiftPhone, SiftDeep, SiftFTM), so it looks like DataSift. If you build a page, use these names instead of new colors.

| Token | Value | Used for |
|---|---|---|
| `--navy` | `#181f48` | Sidebar |
| `--blue` | `#316aff` | Active item, primary button, links |
| `--blue-subtle` | `#ebf4ff` | Notices, blue pills |
| `--sidebar-accent` | `#88deff` | Badges, the OS tag, "working" dot |
| `--bg-soft` | `#f7f8fb` | Page background |
| `--line` | `#e1e5ed` | Card and table borders |
| `--text` / `--text-secondary` | `#1a1d29` / `#494f5e` | Body text |
| `--ok` / `--danger` | `#1f9d55` / `#d14343` | Connected / problem |
| `--font` | Manrope 400–700 | Everything |

Layout: a 244px sidebar (72px collapsed), a 72px header, nav rows 38px tall, 8px corners on cards. The styles are in `app/static/siftos/siftos.css`.

## 4. How it's wired

```
app/siftos.py               builds one picture of the team (read-only)
app/main.py   /os           the page
              /os/api/state that picture as JSON (this computer, or ?key=SIFTOS_TOKEN)
app/static/siftos/          index.html, siftos.css, siftos.js (no build step)
scripts/test_siftos.py      checks it stays read-only and closed without a key
```

Three rules keep it safe:

1. **It only reads.** The web server never runs an agent (see `AGENTS.md`). Nothing on this screen can spend property usage, post a note or change a record.
2. **No secrets.** Connections shows whether a key is set, never its value.
3. **Phones are masked.** Any ask text goes through `privacy.mask_text` first.

## 5. Add your own page

Example: a **Markets** page that lists the counties in your brain.

1. In `app/siftos.py`, add what the page needs to the dictionary `state()` returns. Read files or the bus only. Never call DataSift from here.
2. In `app/static/siftos/siftos.js`, add an entry to `PAGES` with a `title`, a `subtitle` and a `render` function that returns HTML. Pass every value through `esc()`.
3. In `app/static/siftos/index.html`, add a sidebar row: `<a class="nav-item" href="#/markets" data-view="markets">…</a>`.
4. Add a check to `scripts/test_siftos.py` for the new field.
5. Run `python -m ruff check .` and `python scripts/check.py`, then open http://localhost:8080/os#/markets.

Ask your AI: "Add a Markets page to SiftOS following guides/HOW_TO_BUILD_SIFTOS.md."

## 6. What comes next

These are planned, not built. Don't tell an employee it can do them yet.

1. **Answer from the Inbox.** Needs you already lists the asks. Next is an Answer box on each one that posts your reply into the same thread, which is the same path as the Ask Shihan step below.
2. **Ask Shihan.** A chat box that puts your message on the task bus, the same way a Discord message does. The web server still never runs the agent; the dispatcher does. This changes the "web never runs agents" rule to "web only enqueues", so it needs Tyler's sign-off first.
3. **Shihan builds agents with you.** It drafts a new employee's `agent.yaml`, `CLAUDE.md` and lane pages, then hands skills to the normal path: A/B test, then `scripts/install_skill.py`. Nothing skips the test.
