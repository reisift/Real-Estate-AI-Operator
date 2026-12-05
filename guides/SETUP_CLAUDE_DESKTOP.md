# Setup: Claude desktop app (Code tab)

About 20 minutes. Do [the Bootcamp start page](../AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md) → **Step 0: Install the basics** first.

The Code tab is Claude Code inside the Claude app you may already use. There's no code editor around it, so you mostly just chat. Claude Code needs a Pro plan or higher.

---

## 1. Install the app

1. Download it from [claude.com/download](https://claude.com/download) (Mac or Windows) and sign in.
2. Click the **Code** tab at the top of the left sidebar. If it asks you to upgrade, you need a paid plan.

## 2. Open this folder

1. In the row under the message box, click the first control (the environment) and pick **Local** (this computer).
2. Click the folder control next to it → **Open folder…** and choose the project folder (`AI-Operator` if you cloned it from GitHub): the one that contains `CLAUDE.md` and `STARTER_PROMPT.md`.

## 3. Connect Supabase and Fly (only if you're going to the cloud)

This folder already lists both in `.mcp.json`, and the Code tab reads that file. You just sign in:

1. Type `/mcp` in the message box and press Enter.
2. Approve **supabase** and **fly** if it asks about this project's servers.
3. Select **supabase** → **Authenticate**. Log in to Supabase in the browser and pick your organization.
4. Select **fly** → **Authenticate**. Log in to Fly.io.
5. Type `/mcp` again. Both should say **connected**.

Don't also add Supabase from the app's **Connectors** menu. Then it loads twice.

Then ask Claude: "Run `fly auth login` for me." A browser opens to finish it. Deploys use the `fly` command, not the MCP connection.

Haven't made the accounts yet? Skip this step and come back after Hello World works on your computer.

## 4. Paste the starter prompt

Open [`STARTER_PROMPT.md`](../STARTER_PROMPT.md) in any text viewer (or ask Claude to "show me STARTER_PROMPT.md"), copy the text inside the box, paste it into the Code tab and press Enter. Claude asks you a few questions, then walks you through the rest.

**Your keys:** when it's time to fill in `.env`, Claude creates the file. Open it in a plain text editor (Notepad on Windows, TextEdit on Mac in plain-text mode), paste your keys after each `=`, and save. Don't paste keys into the chat.

**When Claude asks for permission** to run a command or edit a file, read the one-line description and approve it.

## 5. Running it day to day

The team runs while Claude keeps `python -m app.discord_gateway` running. For a team that stays online when the app is closed, ask Claude: "Deploy this to Fly following README.md."

---

Next: [`MAKE_IT_YOURS.md`](MAKE_IT_YOURS.md). Stuck: [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md).
