# How to deploy to the cloud (Supabase + Fly)

On your computer, the team stops when the terminal closes. In the cloud the worker can run reports even when your laptop is off. Allow about 30 minutes. Check current pricing for one 512 MB web machine, a 1 GB worker, a 1 GB chat machine and your Supabase plan.

Do this **after** Hello World works on your computer. Easiest: tell your AI "Deploy to the cloud following guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md" and approve each step.

**Before you start:** the `fly` command is installed ([`START_HERE.md`](../START_HERE.md) → Tools), and Supabase and Fly are connected to your AI (your setup guide).

---

## Existing installations: shared-work upgrade

**Before pushing to an auto-deploy branch**, review the [skill cost comparison](../reference/cost-savings.md), the [schema](../supabase/schema.sql) and this rollout with the operator. A code deploy doesn't apply the SQL.

1. Back up the database and record the previous Fly release. Check for custom tables, constraints on `tasks.status`, worker roles and active jobs. The upgrade adds `conversation_id`, `parent_task_id`, `retry_key`, `available_at`, indexes and a due-time check in `claim_task`. It does not delete tasks or replace existing employees.
2. Schedule a short interruption. Stop old chat intake, let the old worker drain, then stop it. Check unfinished jobs before retrying any write or metered pull. Never run the old and new workers together.
3. Apply `supabase/schema.sql` to the intended project as its schema owner. Verify `tasks`, `events`, `kv_state` and `agents`, including private access for the server role. The worker needs to read/insert/update tasks and state, read/insert events and use the event ID sequence. Don't expose these tables or `claim_task` to public API roles. Ensure any row policies permit the server connection.
4. With approval, deploy the new code in step 4 with `MEMORY_BUS=0` and a working `DATABASE_URL`. Don't set `CHAT_AGENT` yourself: the supervisor sets one name per child. Use exactly one `chat` and one `worker`. Perform the checks in step 5.
5. If rollback is necessary, stop new intake and workers first. Preserve queued answers and inspect `waiting`, `ready` and `sending` jobs before starting the previous release; old code doesn't understand them. Don't replay a charge or write to reconstruct an answer.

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
fly deploy --remote-only --ha=false -a <your-app>
fly scale count web=1 worker=1 chat=1 -a <your-app>
```

Fly runs three machines: `web` (health and task inspection), `worker` (jobs, delivery and schedules) and `chat` (Discord or Slack). Discord with Postgres starts one supervised process per configured bot on that chat machine. Slack uses one Socket Mode connection. The five Discord processes still share a VM, a database and a worker.

**Stop the team on your computer now** (Ctrl+C in the terminal running `app.gateway`). If both run at once, every message gets answered twice.

## 5. Check it

```text
curl https://<your-app>.fly.dev/health
```

The web service lists employees, skills, schedules and configured tokens (`true`/`false` or names only). Check `memory_bus: false`. **A healthy web response doesn't prove a gateway is connected.**

- Check `fly status -a <your-app>` and `fly logs -a <your-app>`. For Discord, expect five different child PIDs and `connected; voice by invitation` for Atlas, Diggs, Reed, Roma and Quinn. Nobody should have joined voice. Check `hello world` in the team chat.
- Invite Atlas and Roma from the same channel. During a read, ask “How far back are you looking?” and “What date range are you using?” before the answer. Expect one answer ahead of the report. Have Atlas request two specialist findings, then leave voice. Check for a single combined result in the original channel. No board changes.
- During a long call, compare `loop_lag_ms` (event-loop stalls), `gateway_rtt_ms` (Discord latency) and `audio_depth`/`peak` with chat memory and restarts. The chat target is 1 GB, not a measured guarantee. In staging, stall one gateway and confirm the others stay connected; a remaining listener should take over after the six-second lease. Re-invite the restarted bot.
- Accepted tasks survive a gateway restart in Postgres. A worker checks expired claims after 90 seconds. It can retry safe work once; uncertain writes or charges get an explicit gap. `events` separates `receipt`, `ready`, `delivered` and `spoken` so a quick acknowledgment isn't mistaken for the answer.
- Run Roma's report now instead of waiting for tomorrow:
  `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`

## Later: updating

**Turn on auto-deploy next:** [`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md). After that, every `git push` to `main` checks and deploys on its own. Without it, rerun `fly deploy --ha=false -a <your-app>` after every change. Changed a key? Update `.env`, then rerun step 3. Fly restarts the machines on its own.

Errors? `fly logs -a <your-app>` and [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) → Cloud.
