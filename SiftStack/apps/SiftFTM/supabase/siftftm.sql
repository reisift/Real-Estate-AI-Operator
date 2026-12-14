-- SiftFTM run log and what each pull cost. Re-run safe. The server uses the service role.
-- The page does not talk to Supabase directly, so there is no anon policy.
-- Agents and dashboards read, with the service role:
--   public.runs          one row per pull. cost_usd is that pull.
--   public.run_costs     one row per list per provider (2captcha, apify).
--   public.cost_to_date  dollars so far, and the average per pull.
--   public.cost_by_list  pulls, records, and dollars by list.

create table if not exists public.runs (
  id uuid primary key default gen_random_uuid(),
  started_at timestamptz not null,
  finished_at timestamptz,
  committed boolean not null default false,
  blocked boolean not null default false,
  stages jsonb not null default '[]'::jsonb,
  cost_usd numeric(12, 6) not null default 0,
  created_at timestamptz not null default now()
);

alter table public.runs add column if not exists cost_usd numeric(12, 6) not null default 0;
alter table public.runs enable row level security;

create table if not exists public.run_costs (
  id uuid primary key default gen_random_uuid(),
  run_id uuid not null references public.runs (id) on delete cascade,
  list_type text not null,
  provider text not null,
  units numeric(12, 4),
  unit text,
  amount_usd numeric(12, 6) not null,
  created_at timestamptz not null default now()
);

create index if not exists run_costs_run_id_idx on public.run_costs (run_id);
create index if not exists run_costs_list_type_idx on public.run_costs (list_type);
alter table public.run_costs enable row level security;

create or replace view public.cost_to_date
with (security_invoker = true) as
select
  count(*)::bigint as pulls,
  coalesce(sum(cost_usd), 0)::numeric(12, 6) as cost_usd,
  case
    when count(*) = 0 then 0::numeric(12, 6)
    else (coalesce(sum(cost_usd), 0) / count(*))::numeric(12, 6)
  end as per_pull_usd
from public.runs;

create or replace view public.cost_by_list
with (security_invoker = true) as
with dollars as (
  select
    list_type,
    count(distinct run_id)::bigint as pulls,
    coalesce(sum(amount_usd), 0)::numeric(12, 6) as cost_usd,
    coalesce(sum(amount_usd) filter (where provider = '2captcha'), 0)::numeric(12, 6) as captcha_usd,
    coalesce(sum(amount_usd) filter (where provider = 'apify'), 0)::numeric(12, 6) as proxy_usd
  from public.run_costs
  group by list_type
),
counts as (
  select
    stage ->> 'name' as list_type,
    count(*)::bigint as pulls,
    coalesce(sum((stage ->> 'records')::numeric), 0)::numeric(12, 2) as records,
    coalesce(sum((stage ->> 'uploaded')::numeric), 0)::numeric(12, 2) as added
  from public.runs
  cross join lateral jsonb_array_elements(stages) as stage
  group by stage ->> 'name'
)
select
  coalesce(dollars.list_type, counts.list_type) as list_type,
  coalesce(counts.pulls, dollars.pulls, 0)::bigint as pulls,
  coalesce(counts.records, 0)::numeric(12, 2) as records,
  coalesce(counts.added, 0)::numeric(12, 2) as added,
  coalesce(dollars.cost_usd, 0)::numeric(12, 6) as cost_usd,
  coalesce(dollars.captcha_usd, 0)::numeric(12, 6) as captcha_usd,
  coalesce(dollars.proxy_usd, 0)::numeric(12, 6) as proxy_usd
from dollars
full outer join counts on counts.list_type = dollars.list_type;
