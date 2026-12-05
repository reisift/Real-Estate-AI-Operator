# Real Estate AI Operator Bootcamp — Starter prompt

Root [`CLAUDE.md`](CLAUDE.md) is what the AI loads first. This file is the paste-in prompt that tells Cursor to get the team running.

Open **this folder** as the Cursor workspace root. Paste into the Agent:

---

```text
Help me get the Real Estate AI Operator team running in Discord.
Root CLAUDE.md is your source of truth — follow it.

Goal: I talk to Atlas, Diggs, Roma, Quinn, and Candyman in Discord. Each replies
through Anthropic. Diggs can look up property records in my DataSift account.
In #general, "hello world" makes all five introduce themselves in order.

Do this with me step by step:

1. Confirm the file tree (app/, agents/*, clients/, Skills/datasift-record-lookup).
2. Create .env from .env.example. I'll paste ANTHROPIC_API_KEY, DATASIFT_API_KEY,
   and the five DISCORD_BOT_TOKEN_* values myself. Never print them back.
3. Walk me through the Discord setup in README.md: five apps, Message Content
   Intent, Read Message History, invite all five, channels #atlas #diggs #roma
   #quinn #candyman #general.
4. pip install -r requirements.txt, then run: python -m app.discord_gateway
5. Test: "hello world" in #general, a question in #atlas, and
   "look up <address>" in #diggs.
6. Optional cloud: supabase/schema.sql + Fly per README.md.

Don't add skills unless I ask.
```
