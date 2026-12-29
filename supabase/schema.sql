-- Real Estate AI Operator — server-side task bus. See the shared-work upgrade
-- in guides/HOW_TO_DEPLOY_TO_THE_CLOUD.md before switching an existing worker.

create extension if not exists "pgcrypto";

create table if not exists tasks (
  id            uuid primary key default gen_random_uuid(),
  thread_id     uuid not null default gen_random_uuid(),
  target_agent  text not null,
  source        text not null,
  task_type     text not null,
  payload       jsonb not null default '{}'::jsonb,
  status        text not null default 'pending',
  priority      int  not null default 100,
  result        jsonb,
  error         text,
  slack_channel text,  -- legacy name: Discord channel id
  slack_thread  text,  -- legacy name: Discord message id to reply to
  hop           int  not null default 0,
  claimed_by    text,
  attempts      int  not null default 0,
  created_at    timestamptz not null default now(),
  claimed_at    timestamptz,
  finished_at   timestamptz,
  cost_usd      numeric(10, 4) default 0
);
create index if not exists tasks_queue_idx on tasks (target_agent, status, priority, created_at);
create index if not exists tasks_thread_idx on tasks (thread_id);

-- Shared-work upgrade. Safe to run again on an existing installation before
-- switching workers. A conversation is one operator in one channel/thread;
-- thread_id is the assignment, parent_task_id is a dependency within it.
alter table tasks add column if not exists conversation_id text;
alter table tasks add column if not exists parent_task_id uuid references tasks(id) on delete cascade;
alter table tasks add column if not exists retry_key text;
alter table tasks add column if not exists available_at timestamptz not null default now();
create unique index if not exists tasks_child_once on tasks (parent_task_id, retry_key)
  where parent_task_id is not null;
create index if not exists tasks_conversation on tasks (conversation_id, created_at desc)
  where conversation_id is not null and parent_task_id is null;
create index if not exists tasks_delivered_history on tasks (conversation_id, finished_at desc nulls last, id desc)
  where status = 'done' and parent_task_id is null;
create index if not exists tasks_due on tasks (status, priority, available_at, created_at)
  where status in ('pending', 'ready');
create index if not exists tasks_claim_expiry on tasks (claimed_at)
  where status in ('claimed', 'running', 'sending');

create table if not exists agents (
  name           text primary key,
  cwd            text not null,
  display_name   text,
  slack_channel  text,
  enabled        boolean not null default true,
  description    text
);

create table if not exists events (
  id         bigint generated always as identity primary key,
  task_id    uuid references tasks(id) on delete cascade,
  agent      text,
  kind       text not null,
  detail     jsonb,
  created_at timestamptz not null default now()
);
create unique index if not exists events_received_once on events ((detail->>'source_id'))
  where kind = 'received';
create index if not exists events_task_idx on events (task_id);

-- Scheduler claims and skill state. Empty on purpose: chat reads this table on every reply,
-- so it has to exist before the app starts. No task rows, events, or kv values belong in this file.
-- If the app connects as a role other than the table owner, grant that role yourself.
create table if not exists kv_state (
  key        text primary key,
  value      jsonb,
  updated_at timestamptz not null default now()
);

create or replace function claim_task(p_agent text, p_worker text)
returns setof tasks
language plpgsql
security invoker
as $$
declare
  claimed tasks;
begin
  select * into claimed
  from tasks
  where target_agent = p_agent and status = 'pending' and available_at <= now()
  order by priority, created_at
  limit 1
  for update skip locked;

  if not found then
    return;
  end if;

  update tasks
    set status = 'claimed',
        claimed_by = p_worker,
        claimed_at = now(),
        attempts = attempts + 1
  where id = claimed.id
  returning * into claimed;

  return next claimed;
end;
$$;

-- Only the server connects to the bus. Keep existing worker grants and policies;
-- a non-owner worker also needs an RLS policy on each table it uses.
alter table tasks enable row level security;
alter table agents enable row level security;
alter table events enable row level security;
alter table kv_state enable row level security;

do $private_bus$
declare
  clients text;
  event_seq regclass := pg_get_serial_sequence('events', 'id');
begin
  -- Bind to the installation schema, not the calling user's search path.
  execute format('alter function claim_task(text, text) set search_path = pg_catalog, %I, pg_temp', current_schema());

  -- Plain Postgres doesn't have the Supabase API roles.
  select concat_ws(', ', 'public', string_agg(quote_ident(rolname), ', ')) into clients
    from pg_roles where rolname in ('anon', 'authenticated');
  execute format('revoke all on table tasks, agents, events, kv_state from %s', clients);
  execute format('revoke all on function claim_task(text, text) from %s', clients);
  if event_seq is not null then
    execute format('revoke all on sequence %s from %s', event_seq, clients);
  end if;
end;
$private_bus$;

-- Reapplying the upgrade must not reset a customized employee or channel.
insert into agents (name, cwd, display_name, slack_channel, description) values
  ('atlas', 'agents/atlas', 'Atlas', '#atlas', 'Analysis'),
  ('diggs', 'agents/diggs', 'Diggs', '#diggs', 'Research'),
  ('reed',  'agents/reed',  'Reed',  '#reed', 'Prospecting'),
  ('roma',  'agents/roma',  'Roma',  '#roma', 'Sales Assistant'),
  ('quinn', 'agents/quinn', 'Quinn', '#quinn', 'Operations')
on conflict (name) do nothing;
