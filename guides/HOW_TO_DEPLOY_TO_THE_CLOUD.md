# How to deploy to the cloud (Supabase + Fly)

On your computer, the team stops when the terminal closes. In the cloud it runs 24/7, and Roma's morning report posts even when your laptop is off. About 30 minutes, and it costs about $10–15 a month on Fly. Supabase's free tier is enough.

Do this **after** Hello World works on your computer. Easiest: tell your AI "Deploy to the cloud following guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md" and approve each step.

**Before you start:** the `fly` command is installed ([the Bootcamp start page](../AI_AGENT_TEAM_REAL_ESTATE_AI_OPERATOR_BOOTCAMP.md) → Install the basics), and Supabase and Fly are connected to your AI (your setup guide → step 3).

---

## 1. Supabase: the shared to-do list

1. At [supabase.com](https://supabase.com), create a project. Write the database password down; you need it in step 3.
2. Create the tables. Either:
   - ask your AI: "Run `supabase/schema.sql` on my Supabase project," or
   - in Supabase → **SQL Editor** → paste the whole of `supabase/schema.sql` → **Run**.
3. Copy the connection string: Supabase → **Connect** → **Connection string** → the **Transaction pooler** URI (port `6543`). Replace `[YOUR-PASSWORD]` with your password. Add it to `.env` as its own line:

   ```text
   DATABASE_URL=postgresql://postgres.xxxx:yourpassword@aws-0-us-east-1.pooler.supabase.com:6543/postgres?sslmode=require
   ```

   Keep `MEMORY_BUS=1` in `.env`. That keeps your computer on its local to-do list; only Fly uses Supabase.

## 2. Fly: create your app

1. `fly auth login` (opens the browser).
2. Pick an app name. It has to be unique across all of Fly, for example `yourcompany-ai-team`. Set it on line 1 of `fly.toml`:

   ```toml
   app = "yourcompany-ai-team"
   ```

3. `fly apps create yourcompany-ai-team`

From here on, use your name wherever a command says `<your-app>`.

## 3. Send your keys to Fly

This sends every key from `.env` to Fly without showing them on screen, except `MEMORY_BUS`, which must be off in the cloud:

**Windows (PowerShell):**

```powershell
Get-Content .env | Where-Object { $_ -match '^[A-Z_]+=.+' -and $_ -notmatch '^MEMORY_BUS=' } | fly secrets import -a <your-app>
fly secrets set MEMORY_BUS=0 -a <your-app>
```

**Mac (Terminal):**

```bash
grep -E '^[A-Z_]+=.+' .env | grep -v '^MEMORY_BUS=' | fly secrets import -a <your-app>
fly secrets set MEMORY_BUS=0 -a <your-app>
```

`fly secrets list -a <your-app>` shows the names (never the values) so you can check they're all there.

## 4. Deploy

```text
fly deploy --ha=false -a <your-app>
fly scale count web=1 worker=1 chat=1 -a <your-app>
```

The first deploy takes a few minutes. Fly runs three small machines: `web` (health page), `worker` (the employees and Roma's schedule) and `chat` (the connection to Discord or Slack).

**Stop the team on your computer now** (Ctrl+C in the terminal running `app.gateway`). If both run at once, every message gets answered twice.

## 5. Check it

```text
curl https://<your-app>.fly.dev/health
```

Or open that address in your browser. It lists the employees, their skills, Roma's schedule, which keys are loaded (`true`/`false`, never the values) and which bots are connected. Then:

- `hello world` in the team chat gets all four intros.
- Run Roma's report now instead of waiting for tomorrow:
  `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`

## Later: updating

**Turn on auto-deploy next:** [`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md). After that, every `git push` to `main` checks and deploys on its own. Without it, rerun `fly deploy --ha=false -a <your-app>` after every change. Changed a key? Update `.env`, then rerun step 3. Fly restarts the machines on its own.

Errors? `fly logs -a <your-app>` and [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) → Cloud.
