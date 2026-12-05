# Starter prompt

Copy everything inside the box below and paste it into your AI assistant: the Claude Code panel in VS Code, the Code tab in the Claude desktop app, or Cursor's Agent. Open **this folder** first. Your setup guide in [`guides/`](guides/README.md) covers how.

---

```text
Help me get the Real Estate AI Operator team running. I'm a beginner, so go one
step at a time, explain each step in a sentence, and wait for me to confirm
before moving on. Root CLAUDE.md is your source of truth; follow it.

Before doing anything, ask me these questions (one message, multiple choice
where possible):
1. Which tool am I using: VS Code + Claude Code, the Claude desktop app, or
   Cursor?
2. Mac or Windows?
3. Run on my computer only for now, or also deploy to the cloud (Supabase +
   Fly)? If I don't know, recommend my computer first.
4. What time zone am I in, and what time should Roma post her daily report?
5. Discord or Slack for talking to the team? If my business already uses
   Slack, recommend Slack; otherwise recommend Discord (free, one bot per
   employee).
6. Which accounts do I already have: GitHub, DataSift Open API key, Discord
   server or Slack workspace, Anthropic API key, OpenRouter key, Supabase, Fly?
Then give me a short checklist of what we'll do, based on my answers.

Goal: I talk to Atlas, Diggs, Roma and Quinn in Discord or Slack. "hello
world" in the team chat makes all four introduce themselves. Diggs looks up property records
in my DataSift account. Roma posts the Lead Management KPI and QA report daily.

Steps:
1. Check Python 3.12+ is installed. Create a virtual environment and install
   requirements.txt. Use the right commands for my operating system.
2. Create .env from .env.example. I paste the keys myself in a text editor.
   Never ask me to paste keys into chat, and never print, echo or read back
   any key.
3. Set CHAT_PLATFORM in .env to my answer, then walk me through the matching
   guide: guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md (one bot at a time,
   including Message Content Intent and the invite link) or
   guides/HOW_TO_CREATE_THE_SLACK_APP.md (create from the manifest, two
   tokens, invite the app to every channel). Ask what I want the main team
   chat called and set it in channels.yaml (guides/HOW_TO_SET_UP_CHANNELS.md).
4. Apply guides/MAKE_IT_YOURS.md → "Must change": Roma's time and time zone
   from my answer, and the Diggs test addresses (ask me for an address that's
   in my DataSift account). Skip the Fly app name unless I'm deploying.
5. Start the team: python -m app.gateway
6. Test with me: "hello world" in the team chat, a question in #atlas,
   "look up <my address>" in #diggs, then run Roma's report now with
   python scripts/run_schedule_now.py roma lead-management-kpi-qa
7. Make it my own private GitHub repo:
   guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md steps 1-2 (install and log
   in to the gh CLI if needed). Commit my changes from step 4 first, and check
   that .env is not committed. Show me the green check in the Actions tab.
8. Only if I chose the cloud: make sure Supabase and Fly are connected (MCP,
   per my setup guide in guides/), then follow
   guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md step by step, then
   guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md steps 3-4 so every push to
   main checks and deploys on its own.

From then on, after each change that works: run `ruff check .` and
`python scripts/check.py`, commit, and push.

If anything fails or needs my approval, tell me right away in plain words and
use guides/TROUBLESHOOTING.md. Don't add skills or change how the project works
unless I ask.
```
