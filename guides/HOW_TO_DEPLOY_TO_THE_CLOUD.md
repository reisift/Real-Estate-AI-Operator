# How to deploy to the cloud (Supabase + Fly)

On your computer, the team stops when the terminal closes. In the cloud the worker can run reports even when your laptop is off. Allow about 30 minutes. Check current pricing for one 512 MB web machine, a 1 GB worker, a 1 GB chat machine and your Supabase plan.

Do this **after** Hello World works on your computer. Easiest: tell your AI "Deploy to the cloud following guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md" and approve each step.

**Before you start:** the `fly` command is installed ([`START_HERE.md`](../START_HERE.md) → Tools), and Supabase and Fly are connected to your AI (your setup guide).

---

## Existing installations: shared-work upgrade

**Before pushing to an auto-deploy branch**, review the [skill cost comparison](../reference/cost-savings.md), the [schema](../supabase/schema.sql) and this rollout with the operator. A code deploy doesn't apply the SQL.

1. Back up the database and record the previous Fly release. Check for custom tables, constraints on `tasks.status`, worker roles and active jobs. The upgrade adds `conversation_id`, `parent_task_id`, `retry_key`, `available_at`, indexes and a due-time check in `claim_task`. It does not delete tasks or replace existing employees.
2. Schedule a short interruption. Stop old chat intake, let the old worker drain, then stop it. Check unfinished jobs before retrying any write or metered pull. Never run the old and new workers together.
3. Apply `supabase/schema.sql` to the intended project as its schema owner. Verify `tasks`, `events`, `kv_state` and `agents`, including private access for the server role. The worker needs to read, insert and update `tasks` and `kv_state`, and to read and insert `events`. An older `events` table may also need its ID sequence. Don't expose these tables or `claim_task` to public API roles. If the server connects as [your own database user](#your-own-database-user), review its access there **before** deploying: the new health check can turn down policies that work today. Don't loosen a policy just to pass it.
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

   Use this `postgresql://` form. The app can also read Postgres's `host=… user=…` form, but the check in step 4 can't. The `service` and `replication` options don't work in either form.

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

Check this computer first. It never prints a key, and you want `Ready for the cloud: YES`:

```text
python scripts/verify_setup.py --cloud
```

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

The web service lists employees, skills, schedules and configured tokens (`true`/`false` or names only). Check `ok: true` and `memory_bus: false`. **A healthy web response doesn't prove a gateway is connected.**

The cloud team never falls back to a list in memory. If the database can't be reached, is read-only, is missing a table or column, or its user's permission to read and save isn't certain, `/health` reports unhealthy, so the deploy fails, and `fly logs -a <your-app>` says why: `[web] NOT READY: …`, `[worker] NOT STARTED: …` and `[chat] NOT STARTED: …`. Fix the secret or the database. Chat and the worker check again every minute and start on their own.

The check only reads. It never saves a test row, so it can't catch a trigger or rule you added to the tables yourself.

**Known gap, Slack only:** the team tells Slack it received a message before saving it. If the database goes down at that moment, the message is lost and Slack doesn't send it again. After an outage, repeat anything nobody answered.

- Check `fly status -a <your-app>` and `fly logs -a <your-app>`. For Discord, expect five different child PIDs and `connected; voice by invitation` for Atlas, Diggs, Reed, Roma and Quinn. Nobody should have joined voice. Check `hello world` in the team chat.
- Invite Atlas and Roma from the same channel. During a read, ask “How far back are you looking?” and “What date range are you using?” before the answer. Expect one answer ahead of the report. Have Atlas request two specialist findings, then leave voice. Check for a single combined result in the original channel. No board changes.
- During a long call, compare `loop_lag_ms` (event-loop stalls), `gateway_rtt_ms` (Discord latency) and `audio_depth`/`peak` with chat memory and restarts. The chat target is 1 GB, not a measured guarantee. In staging, stall one gateway and confirm the others stay connected; a remaining listener should take over after the six-second lease. Re-invite the restarted bot.
- Accepted tasks survive a gateway restart in Postgres. A worker checks expired claims after 90 seconds. It can retry safe work once; uncertain writes or charges get an explicit gap. `events` separates `receipt`, `ready`, `delivered` and `spoken` so a quick acknowledgment isn't mistaken for the answer.
- Run Roma's report now instead of waiting for tomorrow:
  `fly ssh console -a <your-app> --process-group worker -C "python scripts/run_schedule_now.py roma lead-management-kpi-qa"`

## Your own database user

Skip this if `DATABASE_URL` came from Supabase → **Connect**. That user already has full access.

**What the health check needs.** The user must be able to read and add rows in `tasks`, `events` and `kv_state`, and change rows in `tasks` and `kv_state`. The tables also have row security on. The tables' owner and a user with `bypassrls` skip it. For anyone else, each of those actions needs:

- at least one permissive policy that is just `true`. Extra conditional ones next to it are fine.
- every restrictive policy that applies to be just `true`.

If the access depends on any other condition, the check says no, even when the condition would allow the work. It can't find out without writing a row.

### A new user, first time

Only for a user that exists just to run the team and is **allowed to see every row** in these three tables. Create the user, then run this as the tables' owner, with your user's name in place of `team_worker`. If the tables aren't in `public`, use that schema's name and make it your `search_path` first.

```sql
begin;
do $$
begin
  if exists (select 1 from unnest(array['tasks', 'events', 'kv_state']) t
             where has_any_column_privilege('team_worker', t, 'SELECT, INSERT, UPDATE'))
     -- Any other right, such as DELETE: its own, a group's or everyone's, on a table or one column.
     or exists (select 1 from (select oid, relowner from pg_class
                               union all select oid, grantee from pg_class, aclexplode(relacl)
                               union all select attrelid, grantee from pg_attribute, aclexplode(attacl)) g(tbl, who)
                where tbl in ('tasks'::regclass, 'events'::regclass, 'kv_state'::regclass)
                  and case when who = 0 then true else pg_has_role('team_worker', who, 'MEMBER') end)
     or exists (select 1 from unnest(array['pg_read_all_data', 'pg_write_all_data', 'pg_maintain']) built_in
                where pg_has_role('team_worker', to_regrole(built_in), 'MEMBER'))
     or exists (select 1 from pg_policies p, unnest(p.roles) r
                where p.schemaname = current_schema() and p.tablename in ('tasks', 'events', 'kv_state')
                  and case when r = 'public' then true else pg_has_role('team_worker', r, 'USAGE') end)
  then
    raise exception 'team_worker already has access or policies on these tables. Nothing was changed.';
  end if;
end $$;
grant usage on schema public to team_worker;
grant select, insert, update on tasks, kv_state to team_worker;
grant select, insert on events to team_worker;
create policy team_worker_read on tasks for select to team_worker using (true);
create policy team_worker_add on tasks for insert to team_worker with check (true);
create policy team_worker_change on tasks for update to team_worker using (true) with check (true);
create policy team_worker_read on kv_state for select to team_worker using (true);
create policy team_worker_add on kv_state for insert to team_worker with check (true);
create policy team_worker_change on kv_state for update to team_worker using (true) with check (true);
create policy team_worker_read on events for select to team_worker using (true);
create policy team_worker_add on events for insert to team_worker with check (true);
commit;
```

It stops without changing anything if the user already has any right on these tables, even one it can't use yet, or if a policy already covers it. A leftover `DELETE`, for example, reaches no rows until a policy opens them. If it stops, use the next section. Don't remove the check.

The policies cover reading, adding and changing only. Nothing here lets the user delete.

An older `events` table may number its rows from a separate sequence. If this says `NO`:

```sql
select is_identity from information_schema.columns
where table_schema = current_schema() and table_name = 'events' and column_name = 'id';
```

then the user needs that sequence too. `select pg_get_serial_sequence('events', 'id');` shows its name, usually:

```sql
grant usage on sequence events_id_seq to team_worker;
```

### A user you already have

Look before you change anything. These only read:

```sql
select rolsuper or rolbypassrls as skips_row_security from pg_roles where rolname = 'team_worker';

select t as table_name, has_table_privilege('team_worker', t, 'SELECT') as can_read,
       has_table_privilege('team_worker', t, 'INSERT') as can_add, has_table_privilege('team_worker', t, 'UPDATE') as can_change
from unnest(array['tasks', 'events', 'kv_state']) t;

-- Every right it has here, whole table or one column, and who it was given to.
select tbl::regclass as table_name, col as column_name, case when who = 0 then 'everyone' else who::regrole::text end as given_to,
       string_agg(verb, ', ' order by verb) as rights
from (select oid, null::name, relowner, 'OWNER' from pg_class
      union all select oid, null, grantee, privilege_type from pg_class, aclexplode(relacl)
      union all select attrelid, attname, grantee, privilege_type from pg_attribute, aclexplode(attacl)) g(tbl, col, who, verb)
where tbl in ('tasks'::regclass, 'events'::regclass, 'kv_state'::regclass)
  and case when who = 0 then true else pg_has_role('team_worker', who, 'MEMBER') end
group by tbl, col, who order by 1, 2, 3;

-- Groups it belongs to. Built-in ones such as pg_write_all_data reach every table without being listed above.
select rolname as member_of from pg_roles where rolname <> 'team_worker' and pg_has_role('team_worker', oid, 'MEMBER');

select tablename, policyname, permissive, roles, cmd, qual, with_check from pg_policies p
where schemaname = current_schema() and tablename in ('tasks', 'events', 'kv_state')
  and exists (select 1 from unnest(p.roles) r
              where case when r = 'public' then true else pg_has_role('team_worker', r, 'USAGE') end)
order by tablename, policyname;
```

- **The policies already meet the rules above, and only a permission is missing:** grant just that one.
- **It can do more than read, add and change** (`DELETE`, `TRUNCATE`, `OWNER` and so on): don't add a plain `true` policy for all commands. That would let it delete every row. Ask whoever set it up what the extra right is for.
- **A policy has a condition:** someone may have added it on purpose to limit what this user sees. Adding a plain `true` policy next to a permissive one cancels that limit. It doesn't get past a restrictive one.

Don't drop, rename or loosen a policy to make the check pass. Keep this user as it is and make a separate one for the team with the steps above, if whoever owns the data agrees it may see every row. If a policy covers everyone (`{public}`), a new user gets it too, so stop and ask them.

## Later: updating

**Turn on auto-deploy next:** [`HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md`](HOW_TO_SET_UP_GITHUB_AND_AUTO_DEPLOY.md). After that, every `git push` to `main` checks and deploys on its own. Without it, rerun `fly deploy --ha=false -a <your-app>` after every change. Changed a key? Update `.env`, then rerun step 3. Fly restarts the machines on its own.

Errors? `fly logs -a <your-app>` and [`TROUBLESHOOTING.md`](TROUBLESHOOTING.md) → Cloud.
