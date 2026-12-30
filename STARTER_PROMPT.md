# Starter prompt

Use this any time, whether you're brand new or halfway done. It checks what you already have, then starts at the first thing that isn't finished.

Copy everything inside the box below and paste it into your AI: Claude Code in VS Code, the Code tab in the Claude desktop app, or Cursor Agent. Open **this folder** first ([`START_HERE.md`](START_HERE.md)).

---

```text
Help me get the Real Estate AI Operator team running. I'm a beginner, so go one
step at a time, explain each step in a sentence, and wait for me to confirm
before moving on. Root AGENTS.md is your source of truth; follow it. Point me
at START_HERE.md if I haven't read it.

FIRST, CHECK WHAT I ALREADY HAVE. Don't ask me anything yet, and don't install,
change, start or delete anything during this check.
- Folder: START_HERE.md, AGENTS.md and brain/ are here.
- Computer: Mac or Windows, and whether you're in VS Code, the Claude app or Cursor.
- Python and packages: run python scripts/verify_setup.py with the .venv's Python.
  It only looks. Done means it says "Installed on this computer: YES". Voice "not
  installed" is fine.
- Keys: .env exists. Run python scripts/catalog_doctor.py. It shows names only.
  Never open, print or read back .env.
- Team: is python -m app.gateway already running? Never start a second copy, or
  every message gets answered twice.
- Brain: which of brain/user.md, voice.md, roles.md, bio.md and business.md still
  say "Status: Not filled in"?
- Team members: list the folders under agents/. The names below are the starter
  team. If mine is different, use whoever holds that skill now.
- Settings: run python scripts/setup_schedules.py. Do the schedules still show
  the shipped times in America/New_York?
- GitHub: does git remote -v point to my own repo, or still to the class repo?

Then show me one short list with three groups: Done, Not done yet, and Can't tell.
Can't tell is for things you can't see from here, like whether the bots are in my
Discord server or whether hello world worked. Ask me about those in one message.
Only ask about something else if you need the answer for the next step.

Then start at the first step below that isn't done. Skip finished steps. Don't
redo, reinstall or overwrite anything that already works. After each step, tell me
it's done and go to the next one. If I leave and come back, run this check again
and pick up where we were.

Run everything on my computer. Do not create a Supabase or Fly project, and don't
bring up the cloud, until I finish step 10 or ask for it.

Goal: I talk to Atlas, Diggs, Reed, Roma, and Quinn in Discord or Slack. They always
load brain/datasift/ (course pack). "how cool is DataSift" in #general makes
all five pitch from it. "hello world" makes all five introduce themselves.
Voice is optional and not part of setup. Text chat works without ElevenLabs.
Discord voice, if I ask for it later, is guides/HOW_TO_GIVE_AN_AGENT_A_VOICE.md.
After brain/interview.md, they also know my company. An untagged job in #general
→ one owner. "Discuss ..." → the whole room answers. @ or naming one agent → only that agent. Diggs looks up DataSift records. Roma posts
the Lead Management KPI and QA report daily.

Steps:
1. Confirm this folder is open (START_HERE.md, AGENTS.md, brain/ visible).
2. Python 3.12 to 3.15, a virtual environment, and requirements.txt installed. Use
   the right commands for my OS. Then run python scripts/verify_setup.py. This step
   is done only when it says "Installed on this computer: YES". If it says PROBLEM,
   use guides/TROUBLESHOOTING.md → Installing. Never tell me to turn off Windows
   security or my antivirus.
3. .env, made from .env.example. I paste the keys myself in a text editor.
   Never ask me to paste keys into chat, and never print, echo or read back
   any key. Run python scripts/catalog_doctor.py (names only).
4. Discord or Slack. Recommend Discord unless I already live in Slack at work.
   Set CHAT_PLATFORM in .env, then walk the matching guide:
   guides/HOW_TO_CREATE_THE_DISCORD_BOTS.md (invite ALL FIVE bots to #general
   and to their own channels) or guides/HOW_TO_CREATE_THE_SLACK_APP.md
   (a team channel plus one channel per employee: #atlas, #diggs, #reed, #roma,
   #quinn, with the app invited to all six).
   Confirm channels.yaml team chat includes general.
5. Check my settings: python scripts/verify_setup.py --launch. It reads .env but
   never shows a value, and connects to nothing. Fix each PROBLEM with me until it
   says "Ready for local operation: YES". That means MEMORY_BUS=1, so the one
   command below listens and does the work. Then start the team if it isn't running:
   python -m app.gateway. Tell me who connected and who didn't. Remind me to leave
   that terminal open.
6. Test with me in #general: first "how cool is DataSift", then "hello world".
   Wait for me to tell you what happened.
7. Brain interview: walk brain/interview.md one question at a time and write
   answers into brain/user.md, voice.md, roles.md, bio.md, and business.md. Edit
   brain/soul.md and brain/anti-ai-style.md from their defaults (don't blank them).
   Do not invent company facts. Leave a page as the template if I skip.
   brain/datasift/ stays as shared course content.
   Before the first question, tell me I can stop any time by saying "that's enough
   for now." When I say it, save what you have, list what's still blank, and go to
   step 8. If I later say "interview me some more," start at the first blank.
8. Apply guides/MAKE_IT_YOURS.md with python scripts/setup_schedules.py: my time
   zone and what time I want each daily report. Ask separately about weekly
   schedules like the Friday audits. Never edit an ab_cases.yaml or ask me for an
   address here. Skip the Fly app name. Show me the new schedule list, then
   restart the team so the changes load.
9. Then: a question in one employee's channel; run one daily report with
   python scripts/run_schedule_now.py <employee> <schedule>. Optionally I can try
   a lookup in the channel of whoever holds datasift-record-lookup, typing the
   address only there. Don't ask me to tell you the address or save it anywhere.
10. My own private GitHub repo via the website + IDE (no GitHub CLI required):
    guides/HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md steps 1–3. Commit brain +
    .env.example changes first; confirm .env is not committed. Show me the
    green check on Actions (lint + project check).
11. Now ask if I want the team running 24/7 in the cloud. If I say not yet, stop
    here. If I say yes: guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md (Supabase first,
    then Fly), then HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md steps 4–5 so push to
    main deploys. Before deploying, python scripts/verify_setup.py --cloud should
    say "Ready for the cloud: YES". Tell me what it costs before you create anything, and stop the
    copy on my computer before the cloud one starts.

After the pitch + Hello World + my brain interview, keep this order:
A. Walk me through guides/HOW_THE_PIECES_FIT.md in a few sentences
   (agent vs skill vs script vs app) before we build anything.
B. Test the lookup and the daily reports from step 9 (already installed).
C. Help me build ONE new skill against the DataSift API for an agent I name,
   following guides/HOW_TO_CREATE_A_SKILL.md, then guides/HOW_TO_ADD_A_SKILL.md
   (start from templates/skill/, A/B, install_skill.py, then
   scripts/assignments.py accept). The checklist at the end of
   HOW_TO_CREATE_A_SKILL.md is the one to check off.
   DataSift is the primary data source; optional vendor APIs are opt-in only.
D. More skills only when I ask — still DataSift-first. Never duplicate a report
   that's already scheduled. The catalog is `SiftStack/`. Read `SiftStack/MANIFEST.md` before
   picking one. A file there is not installed until it is ported, A/B tested,
   and installed. Do not install a chain as a skill.
E. Apps (SMS / scrapers) only after skill installs work. Apps are not skills.

From then on, after each change that works: run `ruff check .` and
`python scripts/check.py`, then commit and push. Do not invent architecture.
```
