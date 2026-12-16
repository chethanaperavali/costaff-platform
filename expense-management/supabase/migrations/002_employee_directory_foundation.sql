-- Phase 1: employee identifiers and lifecycle dates.
-- Safe to run after 001_expense_management.sql. Existing UUIDs and reporting links remain unchanged.

create sequence if not exists public.employee_code_seq start with 1 increment by 1;

alter table public.employee_hierarchy
  add column if not exists employee_code text;

-- Assign readable IDs to existing employees before adding the uniqueness constraint.
update public.employee_hierarchy
set employee_code = 'CST-' || lpad(nextval('public.employee_code_seq')::text, 6, '0')
where employee_code is null;

alter table public.employee_hierarchy
  alter column employee_code set default ('CST-' || lpad(nextval('public.employee_code_seq')::text, 6, '0')),
  alter column employee_code set not null;

create unique index if not exists employee_hierarchy_employee_code_uidx
  on public.employee_hierarchy(employee_code);

alter table public.user_profiles
  add column if not exists date_of_joining date,
  add column if not exists onboarded_at timestamptz;

-- Existing account creation timestamps are the best available onboarding timestamps.
update public.user_profiles
set onboarded_at = coalesce(onboarded_at, created_at, now())
where onboarded_at is null;

alter table public.user_profiles
  alter column onboarded_at set default now(),
  alter column onboarded_at set not null;

-- Append the new directory fields to the existing API-facing view.
create or replace view public.profiles with (security_invoker=true) as
select
  p.user_id as id,
  p.email,
  p.full_name,
  p.role,
  p.department,
  p.superior_id as supervisor_id,
  p.manager_id,
  (p.account_status='active') as is_active,
  p.created_at,
  h.employee_code,
  p.date_of_joining,
  p.onboarded_at
from public.user_profiles p
left join public.employee_hierarchy h on h.employee_id = p.employee_id;

comment on column public.employee_hierarchy.employee_code is 'Human-readable employee identifier; auth UUID remains the internal primary identifier.';
comment on column public.user_profiles.date_of_joining is 'Company-recognized employment start date; may differ from account onboarding date.';
comment on column public.user_profiles.onboarded_at is 'Timestamp when the employee account was provisioned in CoStaff.';
