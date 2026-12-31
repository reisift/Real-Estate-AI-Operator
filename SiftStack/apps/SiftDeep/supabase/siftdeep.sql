-- SiftDeep queue. Re-run safe. The server uses the service role.
-- The page does not talk to Supabase directly, so there is no anon policy.

create table if not exists public.jobs (
  id uuid primary key,
  address text not null,
  status text not null,
  created timestamptz not null default now(),
  started timestamptz,
  finished timestamptz,
  stage text not null default 'queued',
  detail text not null default '',
  note text not null default '',
  record text not null default '',
  files jsonb not null default '[]'::jsonb
);

alter table public.jobs enable row level security;

create unique index if not exists one_running_job on public.jobs (status) where status = 'running';
