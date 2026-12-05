-- Real Estate AI Operator Bootcamp — Hello World schema (run once in Supabase SQL Editor)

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

-- Scheduler run claims (one post per schedule per day) and day-over-day skill state.
-- app/state.py creates it on first use only if the app's role may create tables.
create table if not exists kv_state (
  key        text primary key,
  value      jsonb,
  updated_at timestamptz not null default now()
);
-- If the app connects as its own role (e.g. bootcamp_app), mirror the tasks table:
--   alter table kv_state enable row level security;
--   grant select, insert, update, delete on kv_state to bootcamp_app;
--   create policy app_all on kv_state for all to bootcamp_app using (true) with check (true);

create or replace function claim_task(p_agent text, p_worker text)
returns setof tasks
language plpgsql
as $$
declare
  claimed tasks;
begin
  select * into claimed
  from tasks
  where target_agent = p_agent and status = 'pending'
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

insert into agents (name, cwd, display_name, slack_channel, description) values
  ('atlas', 'agents/atlas', 'Atlas', '#atlas', 'Analysis'),
  ('diggs', 'agents/diggs', 'Diggs', '#diggs', 'Research'),
  ('roma',  'agents/roma',  'Roma',  '#roma', 'Sales Assistant'),
  ('quinn', 'agents/quinn', 'Quinn', '#quinn', 'Operations')
on conflict (name) do update
  set cwd = excluded.cwd,
      display_name = excluded.display_name,
      slack_channel = excluded.slack_channel,
      description = excluded.description;
