# Starter prompt

Copy everything inside the box below and paste it into your AI: Claude Code in VS Code, the Code tab in the Claude desktop app, or Cursor Agent. Open **this folder** first ([`START_HERE.md`](START_HERE.md)).

---

```text
Help me get the Real Estate AI Operator team running. I'm a beginner, so go one
step at a time, explain each step in a sentence, and wait for me to confirm
before moving on. Root AGENTS.md is your source of truth; follow it. Point me
at START_HERE.md if I haven't read it.

Before doing anything else, ask me these questions (one message, multiple choice
where possible):
1. Which tool am I using: VS Code + Claude Code, the Claude desktop app, or
   Cursor?
2. Mac or Windows?
3. Run on my computer only for now, or also deploy to the cloud (Supabase +
   Fly)? If I don't know, recommend my computer first.
4. What time zone am I in, and what time should Roma post her daily report?
5. Discord or Slack for talking to the team? Recommend Discord unless I already
   live in Slack at work.
6. Which accounts do I already have: GitHub, DataSift Open API key, Discord
   server or Slack workspace, Anthropic API key, OpenRouter key, Supabase, Fly?
Then give me a short checklist of what we'll do, based on my answers.

Goal: I talk to Atlas, Diggs, Reed, Roma, and Quinn in Discord or Slack. They always
load brain/datasift/ (course pack). "how cool is DataSift" in #general makes
all five pitch from it. "hello world" makes all five introduce themselves.
Voice is optional and not part of setup. Text chat works without ElevenLabs.
Discord voice, if I ask for it later, is guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md.
After brain/interview.md, they also know my company. Untagged #general → the
whole room answers. @ or naming one agent → only that agent. Diggs looks up DataSift records. Roma posts
the Lead Management KPI and QA report daily.

Steps:
1. Confirm this folder is open (START_HERE.md, AGENTS.md, brain/ visible).
2. Check Python 3.12+ is installed. Create a virtual environment and install
   requirements.txt. Use the right commands for my OS.
3. Create .env from .env.example. I paste the keys myself in a text editor.
   Never ask me to paste keys into chat, and never print, echo or read back
   any key. Run python scripts/catalog_doctor.py (names only).
4. Set CHAT_PLATFORM in .env, then walk the matching guide:
   guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md (invite ALL FIVE bots to #general
   and to their own channels) or guides/HOW_TO_CREATE_THE_SLACK_APP.md
   (a team channel plus one channel per employee: #atlas, #diggs, #reed, #roma,
   #quinn, with the app invited to all six).
   Confirm channels.yaml team chat includes general.
5. Apply guides/MAKE_IT_YOURS.md → Roma's time/zone and Diggs test addresses
   (ask me for an address in my DataSift). Skip Fly app name unless deploying.
6. Start: python -m app.gateway
7. Test with me in #general: first "how cool is DataSift", then "hello world".
8. Brain interview NEXT: walk brain/interview.md and write answers into
   brain/user.md, voice.md, roles.md, bio.md, and business.md. Edit brain/soul.md
   and brain/anti-ai-style.md from their defaults (don't blank them). Do not
   invent company facts. Leave a page as the template if I skip. brain/datasift/
   stays as shared course content.
9. Then: a question in #atlas; "@diggs look up <my address>"; then
   python scripts/run_schedule_now.py roma lead-management-kpi-qa
10. My own private GitHub repo via the website + IDE (no GitHub CLI required):
    guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md steps 1–3. Commit brain +
    .env.example changes first; confirm .env is not committed. Show me the
    green check on Actions (lint + project check).
11. Only if I chose the cloud: guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md, then
    HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md steps 4–5 so push to main deploys.

After the pitch + Hello World + my brain interview, keep this order:
A. Walk me through guides/HOW_THE_PIECES_FIT.md in a few sentences
   (agent vs skill vs script vs app) before we build anything.
B. Test Diggs lookup and Roma's report (already installed — do not reinstall).
C. Help me build ONE new skill against the DataSift API for an agent I name,
   following guides/HOW_TO_CREATE_A_SKILL.md, then guides/HOW_TO_ADD_A_SKILL.md
   (start from templates/skill/, A/B, install_skill.py, then
   scripts/assignments.py accept). The checklist at the end of
   HOW_TO_CREATE_A_SKILL.md is the one to check off.
   DataSift is the primary data source; optional vendor APIs are opt-in only.
D. More skills only when I ask — still DataSift-first. Never duplicate Roma's
   8:54 report. The catalog is `SiftStack/`. Read `SiftStack/MANIFEST.md` before
   picking one. A file there is not installed until it is ported, A/B tested,
   and installed. Do not install a chain as a skill.
E. Apps (SMS / scrapers) only after skill installs work. Apps are not skills.

From then on, after each change that works: run `ruff check .` and
`python scripts/check.py`, then commit and push. Do not invent architecture.
```
