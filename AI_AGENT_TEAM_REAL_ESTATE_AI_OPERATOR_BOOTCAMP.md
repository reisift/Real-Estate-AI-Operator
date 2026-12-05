# AI Agent Team — Real Estate AI Operator Bootcamp

**Start here.** You're setting up four AI employees (**Atlas, Diggs, Roma and Quinn**) that work inside your **DataSift** account and talk to you in **Discord or Slack** (you pick during setup). You don't need to know how to code. An AI coding assistant does the technical work while you follow along and paste in your keys.

---

## Step 1: Paste the starter prompt

Already have VS Code + Claude Code, the Claude desktop app, or Cursor, with this folder open?

**Copy the prompt in [`STARTER_PROMPT.md`](STARTER_PROMPT.md) and paste it into your AI.** It asks which tools you use, then walks you through everything, one step at a time.

Don't have one of those yet? Do Step 0 first (about 10 minutes), then come back.

---

## Step 0: Get your tools ready

### Pick your AI coding tool

| If you… | Use | Setup guide |
|---|---|---|
| Already use VS Code, or **don't know** | **VS Code + the Claude Code extension** (recommended) | [`guides/SETUP_VS_CODE.md`](guides/SETUP_VS_CODE.md) |
| Already use the Claude desktop app and don't want a code editor | **Claude desktop app → Code tab** | [`guides/SETUP_CLAUDE_DESKTOP.md`](guides/SETUP_CLAUDE_DESKTOP.md) |
| Already use Cursor | **Cursor** | [`guides/SETUP_CURSOR.md`](guides/SETUP_CURSOR.md) |

**Not sure? Pick VS Code + Claude Code.** VS Code is free, it's what most people in this program use (so it's the easiest to get help with), and it shows you the files the AI is changing. Claude Code needs a paid Claude plan (Pro or higher).

Mac or Windows both work. The guides show both where the commands differ.

### Install the basics (everyone)

1. **Python 3.12 or newer:** [python.org/downloads](https://www.python.org/downloads/). On **Windows**, tick **"Add python.exe to PATH"** on the first installer screen.
2. **Git:** [git-scm.com/downloads](https://git-scm.com/downloads). Use the default options. Claude Code on Windows needs it, and it's how you download this project and get updates.
3. **GitHub CLI** (`gh`): [cli.github.com](https://cli.github.com/), or `brew install gh` (Mac) / `winget install --id GitHub.cli` (Windows). Then run `gh auth login`. It creates your own copy of the repo and connects auto-deploy.
4. **Fly CLI** (only if you'll run the team in the cloud):
   - **Mac:** in Terminal, run `curl -L https://fly.io/install.sh | sh`
   - **Windows:** in PowerShell, run `powershell -Command "iwr https://fly.io/install.ps1 -useb | iex"`

Close and reopen any terminal windows afterwards so they find the new programs.

### Get the project

The project lives on GitHub at [`reisift/AI-Operator`](https://github.com/reisift/AI-Operator) (private, so ask for an invite first). Pick one way:

- **VS Code or Cursor:** Command Palette (**Ctrl+Shift+P** / **Cmd+Shift+P**) → **Git: Clone** → paste `https://github.com/reisift/AI-Operator.git` → choose where to save it (somewhere easy, like Documents) → **Open**. Sign in to GitHub when it asks.
- **Terminal:** `git clone https://github.com/reisift/AI-Operator.git`
- **Claude desktop app:** clone it with either way above, then open the `AI-Operator` folder in the Code tab.

Cloning (instead of downloading a ZIP) means you can get fixes and new skills later with one command.

The starter prompt then makes it **your own private repo** on your GitHub. Every push is checked for errors automatically and, once you connect Fly, deployed automatically: [`guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md).

### Accounts to create

| Account | Needed for | Required? |
|---|---|---|
| **GitHub** ([github.com/signup](https://github.com/signup)), free | Your own private copy of the project, automatic checks and deploys | Yes |
| **DataSift** with an Open API key | The data the team works on | Yes |
| **Discord** (a server you own) **or Slack** (a workspace where you can add apps) | Where you talk to the team. Already on Slack at work? Use Slack. Otherwise Discord is free and simple. | One of them |
| **Anthropic Console** ([platform.claude.com](https://platform.claude.com)) | The API key that powers the bots' replies | Yes |
| **Claude Pro** or higher (or **Cursor**) | Your AI coding assistant | Yes |
| **OpenRouter** ([openrouter.ai](https://openrouter.ai)) | Cheaper models for skills ([`reference/cost-savings.md`](reference/cost-savings.md)) | Optional |
| **Supabase** + **Fly.io** | Running 24/7 in the cloud (about $10–15/month on Fly) | Optional, later |

There are two different Anthropic things. Your **Claude plan** pays for the coding assistant you chat with. The **Anthropic API key** pays for the employees' replies in chat. You need both. [`guides/TOOLS.md`](guides/TOOLS.md) explains every product in plain English.

**On your computer or in the cloud?** Start on your computer. The team works while a terminal window runs. Once Hello World works, move it to the cloud so it runs 24/7: [`guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md`](guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md).

---

## What you'll have when you're done

| Milestone | You can… |
|---|---|
| **Hello World** | Type `hello world` in `#general`, and Atlas → Diggs → Roma → Quinn introduce themselves |
| **Chat** | Talk to any employee in its own channel. It remembers the recent conversation. |
| **Record lookup** | `look up <an address in your DataSift>` in `#diggs`. Diggs pulls the record: owner, phones, status, tasks, notes. |
| **Daily report** | Every morning Roma posts the Lead Management KPI and QA report, a dashboard and a spreadsheet of flagged records in `#roma` |
| **Your repo** | Your own private GitHub repo, with every change checked automatically |
| **Cloud** | All of the above runs 24/7 without your computer, and every push to `main` deploys itself |

| Employee | Role | Today |
|---|---|---|
| **Atlas** | Analysis | Chats. Ready for skills. |
| **Diggs** | Research | Looks up property records in DataSift (read-only) |
| **Roma** | Sales Assistant | Daily Lead Management KPI and STAB'M QA report (read-only) |
| **Quinn** | Operations | Chats. Ready for skills. |

Nothing the team does changes your DataSift data. Both skills are read-only.

---

## After Hello World

1. [`guides/MAKE_IT_YOURS.md`](guides/MAKE_IT_YOURS.md): your time zone, your test address, your Fly app name.
2. [`guides/`](guides/README.md): one guide per task. Add a skill, schedule it, move it, hire a new employee, deploy to the cloud, troubleshoot.

Stuck? [`guides/TROUBLESHOOTING.md`](guides/TROUBLESHOOTING.md), or paste the error into your AI and say "fix this, following CLAUDE.md."
