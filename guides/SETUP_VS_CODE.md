# Setup: VS Code + Claude Code (recommended)

About 20 minutes. Do [the Bootcamp start page](../AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md) → **Step 0: Install the basics** first.

---

## 1. Install VS Code and Claude Code

1. Download VS Code from [code.visualstudio.com](https://code.visualstudio.com/) and install it with the defaults.
2. Open VS Code. Press **Ctrl+Shift+X** (Windows) or **Cmd+Shift+X** (Mac) to open Extensions.
3. Search **Claude Code**, pick the one published by **Anthropic**, and click **Install**.
4. Click the Claude icon (top right of the editor, or in the left sidebar) and **sign in** with your Claude account (Pro or higher).

Also worth installing: the **Python** extension by Microsoft (same Extensions search). It isn't required, but it makes errors easier to read.

## 2. Open this folder

**File → Open Folder…** and pick the project folder (`AI-Operator` if you cloned it from GitHub): the one that contains `CLAUDE.md` and `STARTER_PROMPT.md`, not a folder above or inside it.

If VS Code asks "Do you trust the authors of the files in this folder?", click **Yes**.

## 3. Connect Supabase and Fly (only if you're going to the cloud)

This folder already lists both in `.mcp.json`. You just sign in:

1. Open the Claude Code panel and type `/mcp`, then press Enter.
2. If it asks whether to use the servers from this project's `.mcp.json`, approve **supabase** and **fly**.
3. Select **supabase** → **Authenticate**. A browser opens. Log in to Supabase and pick the organization your project is in.
4. Select **fly** → **Authenticate**. Log in to Fly.io the same way.
5. Type `/mcp` again. Both should say **connected**.

Then open VS Code's terminal (**Terminal → New Terminal**) and run `fly auth login` once. Deploys use the `fly` command, not the MCP connection.

Haven't made the accounts yet? Skip this step. You can come back after Hello World works on your computer.

## 4. Paste the starter prompt

Open [`STARTER_PROMPT.md`](../STARTER_PROMPT.md), copy the text inside the box, paste it into the Claude Code panel and press Enter. Claude asks you a few questions, then walks you through:

- creating your `.env` file (you paste the keys in yourself; Claude never needs to see them)
- creating the four Discord bots, or the one Slack app
- installing and starting the team
- testing `hello world` in the team chat

**When Claude asks for permission** to run a command or edit a file, read the one-line description and click **Yes**. That's normal. It's how it builds the team for you.

## 5. Running it day to day

The team runs while this command is running in a terminal:

```text
python -m app.gateway
```

Close the terminal or let your computer sleep, and the team goes offline. To keep it online all the time, ask Claude: "Deploy this to Fly following README.md."

---

Next: [`MAKE_IT_YOURS.md`](MAKE_IT_YOURS.md). Stuck: [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md).
