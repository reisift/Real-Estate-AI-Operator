# Setup: Cursor

About 20 minutes. Do [the Bootcamp start page](../AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md) → **Step 0: Install the basics** first.

---

## 1. Install Cursor

Download it from [cursor.com](https://cursor.com), install it and sign in. The free tier works to start. Pro gives you more agent usage.

## 2. Open this folder

**File → Open Folder…** and pick the project folder (`AI-Operator` if you cloned it from GitHub): the one that contains `CLAUDE.md` and `STARTER_PROMPT.md`. Cursor reads `CLAUDE.md` and the rules in `.cursor/rules/` automatically.

## 3. Connect Supabase and Fly (only if you're going to the cloud)

1. Open **Cursor Settings → Tools & MCP → New MCP Server**. Cursor opens your `mcp.json`.
2. Paste this in, keeping any servers already there, then save:

   ```json
   {
     "mcpServers": {
       "supabase": { "url": "https://mcp.supabase.com/mcp" },
       "fly": { "url": "https://mcp.fly.io" }
     }
   }
   ```

3. Back in **Tools & MCP**, turn on **supabase** and click its sign-in prompt. Log in to Supabase in the browser and pick your organization.
4. Do the same for **fly**.
5. Both should show a green dot with their tools listed.

Then open the terminal (**Terminal → New Terminal**) and run `fly auth login` once. Deploys use the `fly` command, not the MCP connection.

Haven't made the accounts yet? Skip this step and come back after Hello World works on your computer.

## 4. Paste the starter prompt

Open the Agent panel (**Ctrl+I** on Windows, **Cmd+I** on Mac) and make sure it's in **Agent** mode. Open [`STARTER_PROMPT.md`](../STARTER_PROMPT.md), copy the text inside the box, paste it into the Agent and press Enter. It asks you a few questions, then walks you through the rest.

Paste your keys into `.env` yourself, not into the chat. When the Agent asks to run a command, read it and click **Run**.

## 5. Running it day to day

The team runs while `python -m app.discord_gateway` is running in a terminal. To keep it online all the time, ask the Agent: "Deploy this to Fly following README.md."

---

Next: [`MAKE_IT_YOURS.md`](MAKE_IT_YOURS.md). Stuck: [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md).
