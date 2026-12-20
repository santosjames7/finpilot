-- =====================================================================
-- FinPilot database schema (Supabase / PostgreSQL)
--
-- Based on the "Data Model" and "Security" sections of README.md.
-- Intended to be run once, on a new project, for example in the
-- Supabase SQL Editor. It creates tables, so it is not safe to re-run.
-- The whole file runs in one transaction: if any statement fails,
-- nothing is created.
-- =====================================================================

begin;


-- ---------------------------------------------------------------------
-- 1. profiles
-- One row per user. The id is the same as the Supabase Auth user id.
-- Deleting the auth user also deletes the profile.
-- ---------------------------------------------------------------------
create table public.profiles (
    id           uuid        primary key references auth.users (id) on delete cascade,
    display_name text,
    created_at   timestamptz not null default now(),
    updated_at   timestamptz not null default now()
);


-- ---------------------------------------------------------------------
-- 2. transactions
-- Income and expense records. Amounts are fixed-precision (2 decimals)
-- and always positive; "type" says whether money came in or went out.
-- NaN is rejected explicitly because PostgreSQL treats it as > 0.
-- ---------------------------------------------------------------------
create table public.transactions (
    id               uuid          primary key default gen_random_uuid(),
    user_id          uuid          not null references auth.users (id) on delete cascade,
    transaction_date date          not null,
    description      text,
    amount           numeric(12,2) not null check (amount > 0 and amount <> 'NaN'),
    type             text          not null check (type in ('income', 'expense')),
    category         text          not null,
    source           text          not null default 'manual' check (source in ('manual', 'csv')),
    created_at       timestamptz   not null default now(),
    updated_at       timestamptz   not null default now()
);


-- ---------------------------------------------------------------------
-- 3. budgets
-- One spending limit per user, month and category.
-- "month" is always stored as the first day of that month.
-- ---------------------------------------------------------------------
create table public.budgets (
    id         uuid          primary key default gen_random_uuid(),
    user_id    uuid          not null references auth.users (id) on delete cascade,
    month      date          not null check (extract(day from month) = 1),
    category   text          not null,
    amount     numeric(12,2) not null check (amount > 0 and amount <> 'NaN'),
    created_at timestamptz   not null default now(),
    updated_at timestamptz   not null default now(),
    constraint budgets_user_month_category_key unique (user_id, month, category)
);


-- ---------------------------------------------------------------------
-- 4. Indexes
-- Speed up the common lookups: a user's transactions by date range or
-- by category. (budgets is already indexed by its unique constraint.)
-- ---------------------------------------------------------------------
create index transactions_user_date_idx
    on public.transactions (user_id, transaction_date);

create index transactions_user_category_idx
    on public.transactions (user_id, category);


-- ---------------------------------------------------------------------
-- 5. Keep updated_at current
-- A column default only applies on insert, so a trigger sets
-- updated_at on every update.
-- ---------------------------------------------------------------------
create function public.set_updated_at()
returns trigger
language plpgsql
set search_path = ''
as $$
begin
    new.updated_at = now();
    return new;
end;
$$;

create trigger profiles_set_updated_at
    before update on public.profiles
    for each row execute function public.set_updated_at();

create trigger transactions_set_updated_at
    before update on public.transactions
    for each row execute function public.set_updated_at();

create trigger budgets_set_updated_at
    before update on public.budgets
    for each row execute function public.set_updated_at();


-- ---------------------------------------------------------------------
-- 6. Table privileges
-- Grants decide which roles may touch a table at all; Row Level
-- Security (below) then decides which rows. Signed-in users
-- ("authenticated") and the server-side key ("service_role") get
-- access. Visitors who are not signed in ("anon") get none.
-- ---------------------------------------------------------------------
revoke all on public.profiles, public.transactions, public.budgets
    from anon, authenticated;

grant select, insert, update, delete
    on public.profiles, public.transactions, public.budgets
    to authenticated, service_role;


-- ---------------------------------------------------------------------
-- 7. Row Level Security
-- The source of truth for data isolation: a signed-in user can only
-- read and change their own rows.
--   using      = which existing rows the user can see or act on
--   with check = what a new or changed row is allowed to look like
-- Note: the service_role key bypasses all of these policies.
-- ---------------------------------------------------------------------
alter table public.profiles     enable row level security;
alter table public.transactions enable row level security;
alter table public.budgets      enable row level security;

-- profiles: the row's id must be the signed-in user's id.
create policy "profiles_select_own" on public.profiles
    for select to authenticated
    using ((select auth.uid()) = id);

create policy "profiles_insert_own" on public.profiles
    for insert to authenticated
    with check ((select auth.uid()) = id);

create policy "profiles_update_own" on public.profiles
    for update to authenticated
    using ((select auth.uid()) = id)
    with check ((select auth.uid()) = id);

create policy "profiles_delete_own" on public.profiles
    for delete to authenticated
    using ((select auth.uid()) = id);

-- transactions: the row's user_id must be the signed-in user's id.
create policy "transactions_select_own" on public.transactions
    for select to authenticated
    using ((select auth.uid()) = user_id);

create policy "transactions_insert_own" on public.transactions
    for insert to authenticated
    with check ((select auth.uid()) = user_id);

create policy "transactions_update_own" on public.transactions
    for update to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

create policy "transactions_delete_own" on public.transactions
    for delete to authenticated
    using ((select auth.uid()) = user_id);

-- budgets: the row's user_id must be the signed-in user's id.
create policy "budgets_select_own" on public.budgets
    for select to authenticated
    using ((select auth.uid()) = user_id);

create policy "budgets_insert_own" on public.budgets
    for insert to authenticated
    with check ((select auth.uid()) = user_id);

create policy "budgets_update_own" on public.budgets
    for update to authenticated
    using ((select auth.uid()) = user_id)
    with check ((select auth.uid()) = user_id);

create policy "budgets_delete_own" on public.budgets
    for delete to authenticated
    using ((select auth.uid()) = user_id);


commit;
