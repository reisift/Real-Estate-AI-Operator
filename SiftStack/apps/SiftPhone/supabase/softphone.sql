-- Softphone team. Run once in a new Supabase project. Safe to run again.
-- The person who signs up first becomes the admin.
-- The service role key stays on the server. The browser only gets the anon key.

create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  display_name text not null default '',
  email text not null default '',
  default_caller_id text,
  role text not null default 'cold_caller'
    check (role in ('admin', 'cold_caller', 'lead_manager')),
  allowed_purposes text[] not null default array['cold_call']::text[],
  updated_at timestamptz not null default now()
);

alter table public.profiles add column if not exists email text not null default '';
alter table public.profiles add column if not exists role text not null default 'cold_caller';
alter table public.profiles add column if not exists allowed_purposes text[] not null default array['cold_call']::text[];

create table if not exists public.twilio_lines (
  phone_number text primary key,
  purpose text not null default 'cold_call'
    check (purpose in ('cold_call', 'sms', 'direct_mail', 'other')),
  updated_at timestamptz not null default now()
);

alter table public.profiles enable row level security;
alter table public.twilio_lines enable row level security;

grant select, insert, update on public.profiles to authenticated;
grant select, insert, update on public.twilio_lines to authenticated;

drop policy if exists "profiles select team" on public.profiles;
create policy "profiles select team"
  on public.profiles
  for select
  to authenticated
  using (true);

drop policy if exists "profiles insert own" on public.profiles;
create policy "profiles insert own"
  on public.profiles
  for insert
  to authenticated
  with check ((select auth.uid()) = id);

drop policy if exists "profiles update own" on public.profiles;
drop policy if exists "profiles update self or admin" on public.profiles;
create policy "profiles update self or admin"
  on public.profiles
  for update
  to authenticated
  using (
    (select auth.uid()) = id
    or exists (
      select 1 from public.profiles admin
      where admin.id = (select auth.uid()) and admin.role = 'admin'
    )
  )
  with check (
    (
      (select auth.uid()) = id
      and role = (select p.role from public.profiles p where p.id = (select auth.uid()))
      and allowed_purposes = (select p.allowed_purposes from public.profiles p where p.id = (select auth.uid()))
    )
    or exists (
      select 1 from public.profiles admin
      where admin.id = (select auth.uid()) and admin.role = 'admin'
    )
  );

drop policy if exists "lines select team" on public.twilio_lines;
drop policy if exists "lines select allowed" on public.twilio_lines;
create policy "lines select allowed"
  on public.twilio_lines
  for select
  to authenticated
  using (
    exists (
      select 1 from public.profiles p
      where p.id = (select auth.uid())
        and (
          p.role = 'admin'
          or twilio_lines.purpose = any (p.allowed_purposes)
        )
    )
  );

drop policy if exists "lines insert team" on public.twilio_lines;
drop policy if exists "lines insert admin" on public.twilio_lines;
create policy "lines insert admin"
  on public.twilio_lines
  for insert
  to authenticated
  with check (
    exists (
      select 1 from public.profiles p
      where p.id = (select auth.uid()) and p.role = 'admin'
    )
  );

drop policy if exists "lines update team" on public.twilio_lines;
drop policy if exists "lines update admin" on public.twilio_lines;
create policy "lines update admin"
  on public.twilio_lines
  for update
  to authenticated
  using (
    exists (
      select 1 from public.profiles p
      where p.id = (select auth.uid()) and p.role = 'admin'
    )
  )
  with check (
    exists (
      select 1 from public.profiles p
      where p.id = (select auth.uid()) and p.role = 'admin'
    )
  );

create or replace function public.claim_admin()
returns void
language plpgsql
security definer
set search_path = public
as $$
begin
  if auth.uid() is null then
    return;
  end if;
  insert into public.profiles (id)
  values (auth.uid())
  on conflict (id) do nothing;
  if not exists (select 1 from public.profiles where role = 'admin') then
    update public.profiles
    set role = 'admin',
        allowed_purposes = array['cold_call', 'sms', 'direct_mail', 'other']::text[]
    where id = auth.uid();
  end if;
end;
$$;

revoke all on function public.claim_admin() from public;
revoke all on function public.claim_admin() from anon;
grant execute on function public.claim_admin() to authenticated;

-- Creating an auth user creates their profile. The first one is the admin.
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
begin
  insert into public.profiles (id, email, display_name)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data->>'display_name', '')
  )
  on conflict (id) do update
    set email = excluded.email,
        display_name = coalesce(nullif(excluded.display_name, ''), public.profiles.display_name);
  if not exists (select 1 from public.profiles where role = 'admin' and id <> new.id) then
    update public.profiles
    set role = 'admin',
        allowed_purposes = array['cold_call', 'sms', 'direct_mail', 'other']::text[]
    where id = new.id;
  end if;
  return new;
end;
$$;

revoke all on function public.handle_new_user() from public;
revoke all on function public.handle_new_user() from anon;
revoke all on function public.handle_new_user() from authenticated;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

-- Each person's DataSift key. The team profile list cannot read this.
create table if not exists public.user_datasift_keys (
  user_id uuid primary key references auth.users (id) on delete cascade,
  api_key text not null default '',
  updated_at timestamptz not null default now()
);

alter table public.user_datasift_keys enable row level security;

grant select, insert, update on public.user_datasift_keys to authenticated;

drop policy if exists "datasift key select own" on public.user_datasift_keys;
create policy "datasift key select own"
  on public.user_datasift_keys
  for select
  to authenticated
  using ((select auth.uid()) = user_id);

drop policy if exists "datasift key insert own" on public.user_datasift_keys;
create policy "datasift key insert own"
  on public.user_datasift_keys
  for insert
  to authenticated
  with check ((select auth.uid()) = user_id);

drop policy if exists "datasift key update own" on public.user_datasift_keys;
create policy "datasift key update own"
  on public.user_datasift_keys
  for update
  to authenticated
  using ((select auth.uid()) = user_id)
  with check ((select auth.uid()) = user_id);
