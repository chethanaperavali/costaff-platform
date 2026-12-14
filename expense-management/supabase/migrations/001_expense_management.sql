create extension if not exists pgcrypto;

do $$ begin create type public.app_role as enum ('employee','supervisor','manager'); exception when duplicate_object then null; end $$;

create table if not exists public.employee_hierarchy (
  id uuid primary key default gen_random_uuid(),
  employee_id uuid not null unique references auth.users(id) on delete cascade,
  employee_name text not null,
  employee_email text not null unique,
  employee_role public.app_role not null default 'employee',
  superior_id uuid references public.employee_hierarchy(employee_id) on delete set null,
  superior_name text,
  manager_id uuid references public.employee_hierarchy(employee_id) on delete set null,
  manager_name text,
  department text,
  account_status text not null default 'active' check (account_status in ('active','inactive','suspended')),
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (superior_id is null or superior_id <> employee_id),
  check (manager_id is null or manager_id <> employee_id)
);

create or replace function public.validate_hierarchy_refs() returns trigger
language plpgsql security definer set search_path=public as $$
declare ref_role public.app_role; ref_status text;
begin
  if new.employee_role<>'manager' and new.manager_id is null then
    raise exception 'Employees and supervisors must have an assigned manager.' using errcode='23514';
  end if;
  if new.superior_id is not null then
    select employee_role,account_status into ref_role,ref_status from public.employee_hierarchy where employee_id=new.superior_id;
    if ref_role is distinct from 'supervisor'::public.app_role or ref_status is distinct from 'active' then
      raise exception 'The assigned superior must be an active supervisor.' using errcode='23514';
    end if;
    if exists (
      with recursive reporting_chain(employee_id) as (
        select new.superior_id
        union
        select h.superior_id from public.employee_hierarchy h join reporting_chain r on h.employee_id=r.employee_id where h.superior_id is not null
      ) select 1 from reporting_chain where employee_id=new.employee_id
    ) then raise exception 'Reporting assignments cannot form a cycle.' using errcode='23514'; end if;
  end if;
  if new.manager_id is not null then
    select employee_role,account_status into ref_role,ref_status from public.employee_hierarchy where employee_id=new.manager_id;
    if ref_role is distinct from 'manager'::public.app_role or ref_status is distinct from 'active' then
      raise exception 'The assigned manager must be an active manager.' using errcode='23514';
    end if;
  end if;
  return new;
end $$;
drop trigger if exists hierarchy_reference_validation on public.employee_hierarchy;
create trigger hierarchy_reference_validation before insert or update on public.employee_hierarchy for each row execute function public.validate_hierarchy_refs();

create table if not exists public.user_profiles (
  user_id uuid primary key references auth.users(id) on delete cascade,
  employee_id uuid not null unique references public.employee_hierarchy(employee_id) on delete cascade,
  full_name text not null,
  email text not null unique,
  role public.app_role not null default 'employee',
  account_status text not null default 'active' check (account_status in ('active','inactive','suspended')),
  superior_id uuid references public.employee_hierarchy(employee_id) on delete set null,
  manager_id uuid references public.employee_hierarchy(employee_id) on delete set null,
  department text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create or replace function public.sync_hierarchy_from_profile() returns trigger
language plpgsql security definer set search_path=public as $$
declare sup_name text; mgr_name text;
begin
  select employee_name into sup_name from public.employee_hierarchy where employee_id=new.superior_id;
  select employee_name into mgr_name from public.employee_hierarchy where employee_id=new.manager_id;
  insert into public.employee_hierarchy(employee_id,employee_name,employee_email,employee_role,superior_id,superior_name,manager_id,manager_name,department,account_status,updated_at)
  values(new.employee_id,new.full_name,new.email,new.role,new.superior_id,sup_name,new.manager_id,mgr_name,new.department,new.account_status,now())
  on conflict(employee_id) do update set employee_name=excluded.employee_name,employee_email=excluded.employee_email,employee_role=excluded.employee_role,superior_id=excluded.superior_id,superior_name=excluded.superior_name,manager_id=excluded.manager_id,manager_name=excluded.manager_name,department=excluded.department,account_status=excluded.account_status,updated_at=now();
  return new;
end $$;
drop trigger if exists user_profile_hierarchy_sync on public.user_profiles;
create trigger user_profile_hierarchy_sync after insert or update on public.user_profiles for each row execute function public.sync_hierarchy_from_profile();

create table if not exists public.expense_requests (
  expense_id uuid primary key default gen_random_uuid(),
  employee_id uuid not null references public.employee_hierarchy(employee_id),
  employee_name text not null default '',
  superior_id uuid references public.employee_hierarchy(employee_id),
  superior_name text,
  manager_id uuid references public.employee_hierarchy(employee_id),
  manager_name text,
  expense_type text not null check (expense_type in ('Electricity','Water','Internet','Telephone','Gas','Rent','Transportation','Office Supplies','Repairs','Maintenance','Housekeeping','Other')),
  expense_description text not null,
  requested_amount numeric(12,2) not null check (requested_amount > 0),
  approved_amount numeric(12,2) check (approved_amount is null or approved_amount >= 0),
  refunded_amount numeric(12,2) not null default 0 check (refunded_amount >= 0),
  expense_date date not null,
  supplier_name text,
  invoice_number text unique,
  invoice_file_url text,
  expense_document_type text,
  payment_details jsonb not null default '{}'::jsonb,
  current_approver uuid references public.employee_hierarchy(employee_id),
  approval_status text not null default 'pending_supervisor' check (approval_status in ('submitted','pending_supervisor','pending_manager','approved','rejected','on_hold','refunded')),
  payment_status text not null default 'not_paid' check (payment_status in ('not_paid','pending','partially_paid','paid')),
  rejection_reason text,
  information_request text,
  refund_reference text,
  refund_date date,
  remarks text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (approved_amount is null or approved_amount <= requested_amount),
  check (refunded_amount <= coalesce(approved_amount,requested_amount))
);

create or replace function public.populate_expense_hierarchy() returns trigger
language plpgsql security definer set search_path=public as $$
declare assigned_superior uuid; assigned_manager uuid; status text;
begin
  if tg_op='INSERT' then
    select superior_id,manager_id,account_status into assigned_superior,assigned_manager,status from public.employee_hierarchy where employee_id=new.employee_id;
    if status is distinct from 'active' or assigned_superior is null or assigned_manager is null or not exists (
      select 1 from public.employee_hierarchy e
      join public.employee_hierarchy s on s.employee_id=e.superior_id
      join public.employee_hierarchy m on m.employee_id=e.manager_id
      where e.employee_id=new.employee_id and e.account_status='active'
        and s.employee_role='supervisor' and s.account_status='active'
        and m.employee_role='manager' and m.account_status='active'
    ) then
      raise exception 'An active employee with assigned supervisor and manager is required.' using errcode='23514';
    end if;
    if new.superior_id is distinct from assigned_superior or new.manager_id is distinct from assigned_manager then
      raise exception 'Expense reporting assignments must match the employee hierarchy.' using errcode='42501';
    end if;
  end if;
  select employee_name into new.employee_name from public.employee_hierarchy where employee_id=new.employee_id;
  select employee_name into new.superior_name from public.employee_hierarchy where employee_id=new.superior_id;
  select employee_name into new.manager_name from public.employee_hierarchy where employee_id=new.manager_id;
  if new.approval_status='rejected' and coalesce(length(trim(new.rejection_reason)),0)<3 then
    raise exception 'A rejection reason is required.' using errcode='23514';
  end if;
  if new.approval_status='on_hold' and coalesce(length(trim(new.information_request)),0)<3 then
    raise exception 'A hold request must include the information needed.' using errcode='23514';
  end if;
  if tg_op='UPDATE' and auth.role()='authenticated' and public.current_role()='supervisor' then
    if (new.employee_id,new.employee_name,new.superior_id,new.superior_name,new.manager_id,new.manager_name,new.expense_type,new.expense_description,new.requested_amount,new.expense_date,new.supplier_name,new.payment_details,new.approved_amount,new.refunded_amount,new.payment_status,new.refund_reference,new.refund_date,new.invoice_number,new.invoice_file_url,new.expense_document_type) is distinct from (old.employee_id,old.employee_name,old.superior_id,old.superior_name,old.manager_id,old.manager_name,old.expense_type,old.expense_description,old.requested_amount,old.expense_date,old.supplier_name,old.payment_details,old.approved_amount,old.refunded_amount,old.payment_status,old.refund_reference,old.refund_date,old.invoice_number,old.invoice_file_url,old.expense_document_type) then
      raise exception 'Supervisors cannot edit expense or financial amounts directly.' using errcode='42501';
    end if;
    if new.current_approver is distinct from public.current_employee_id() then
      raise exception 'Supervisor actions must record the signed-in supervisor.' using errcode='42501';
    end if;
    if new.approval_status is distinct from old.approval_status and new.approval_status not in ('pending_manager','on_hold','rejected') then
      raise exception 'Supervisors cannot directly approve or reimburse expenses.' using errcode='42501';
    end if;
  end if;
  if tg_op='UPDATE' and auth.role()='authenticated' and old.approval_status in ('approved','refunded') and public.current_role()<>'manager' and (new.approval_status,new.approved_amount,new.refunded_amount,new.payment_status,new.refund_reference,new.refund_date) is distinct from (old.approval_status,old.approved_amount,old.refunded_amount,old.payment_status,old.refund_reference,old.refund_date) then
    raise exception 'Only a manager can change approved financial records.' using errcode='42501';
  end if;
  if tg_op='UPDATE' and old.approval_status in ('approved','refunded') and (new.employee_id,new.expense_type,new.expense_description,new.requested_amount,new.expense_date,new.supplier_name) is distinct from (old.employee_id,old.expense_type,old.expense_description,old.requested_amount,old.expense_date,old.supplier_name) then
    raise exception 'Approved expense details are locked.' using errcode='42501';
  end if;
  new.updated_at=now();
  return new;
end $$;
drop trigger if exists expense_hierarchy_populate on public.expense_requests;
create trigger expense_hierarchy_populate before insert or update on public.expense_requests for each row execute function public.populate_expense_hierarchy();

create table if not exists public.expense_ledger (
  transaction_id uuid primary key default gen_random_uuid(),
  expense_id uuid not null references public.expense_requests(expense_id) on delete restrict,
  employee_id uuid not null references public.employee_hierarchy(employee_id),
  employee_name text not null,
  superior_name text,
  manager_name text,
  expense_type text not null,
  transaction_type text not null,
  requested_amount numeric(12,2) not null,
  approved_amount numeric(12,2),
  refunded_amount numeric(12,2) not null default 0,
  payment_reference text,
  invoice_number text,
  transaction_date timestamptz not null default now(),
  recorded_by uuid references public.employee_hierarchy(employee_id),
  remarks text
);

create or replace function public.record_expense_ledger() returns trigger
language plpgsql security definer set search_path=public as $$
declare kind text;
begin
  if tg_op='INSERT' then kind := 'submitted';
  elsif new.approval_status is distinct from old.approval_status then kind := new.approval_status;
  elsif new.refunded_amount is distinct from old.refunded_amount then kind := 'refund_updated';
  elsif new.approved_amount is distinct from old.approved_amount then kind := 'approval_amount_updated';
  elsif new.invoice_number is distinct from old.invoice_number then kind := 'invoice_generated';
  else return new; end if;
  insert into public.expense_ledger(expense_id,employee_id,employee_name,superior_name,manager_name,expense_type,transaction_type,requested_amount,approved_amount,refunded_amount,payment_reference,invoice_number,transaction_date,recorded_by,remarks)
  values(new.expense_id,new.employee_id,new.employee_name,new.superior_name,new.manager_name,new.expense_type,kind,new.requested_amount,new.approved_amount,new.refunded_amount,new.refund_reference,new.invoice_number,now(),coalesce(auth.uid(),new.current_approver,new.employee_id),coalesce(new.remarks,new.rejection_reason,new.information_request));
  return new;
end $$;
drop trigger if exists expense_ledger_append on public.expense_requests;
create trigger expense_ledger_append after insert or update on public.expense_requests for each row execute function public.record_expense_ledger();

create table if not exists public.supervisor_limits (
  supervisor_id uuid primary key references public.employee_hierarchy(employee_id) on delete cascade,
  approval_limit numeric(12,2) not null default 0 check (approval_limit >= 0),
  updated_by uuid references public.employee_hierarchy(employee_id),
  updated_at timestamptz not null default now()
);
create table if not exists public.expense_documents (
  id uuid primary key default gen_random_uuid(),
  expense_id uuid not null references public.expense_requests(expense_id) on delete cascade,
  uploaded_by uuid not null references public.employee_hierarchy(employee_id),
  storage_path text not null,
  file_name text not null,
  content_type text not null check (content_type in ('application/pdf','image/jpeg','image/png')),
  created_at timestamptz not null default now()
);
create table if not exists public.approval_history (
  id uuid primary key default gen_random_uuid(),
  expense_id uuid not null references public.expense_requests(expense_id) on delete cascade,
  actor_id uuid not null references public.employee_hierarchy(employee_id),
  action text not null,
  reason text,
  amount numeric(12,2),
  created_at timestamptz not null default now()
);
create table if not exists public.notifications (
  notification_id uuid primary key default gen_random_uuid(),
  recipient_user_id uuid not null references auth.users(id) on delete cascade,
  sender_user_id uuid references auth.users(id) on delete set null,
  expense_id uuid references public.expense_requests(expense_id) on delete set null,
  notification_title text not null,
  notification_message text not null,
  notification_type text not null check(notification_type in ('expense','approval','refund','account','system')),
  is_read boolean not null default false,
  created_at timestamptz not null default now()
);

create table if not exists public.audit_logs (
  log_id bigint generated always as identity primary key,
  user_id uuid references public.employee_hierarchy(employee_id) on delete set null,
  user_name text,
  action text not null,
  affected_record_id uuid,
  previous_value jsonb,
  new_value jsonb,
  timestamp timestamptz not null default now()
);

create index if not exists hierarchy_superior_idx on public.employee_hierarchy(superior_id);
create index if not exists hierarchy_manager_idx on public.employee_hierarchy(manager_id);
create index if not exists expenses_employee_date_idx on public.expense_requests(employee_id,expense_date desc);
create index if not exists expenses_supervisor_status_idx on public.expense_requests(superior_id,approval_status);
create index if not exists expenses_manager_status_idx on public.expense_requests(manager_id,approval_status);
create index if not exists expenses_date_idx on public.expense_requests(expense_date desc);
create index if not exists ledger_employee_date_idx on public.expense_ledger(employee_id,transaction_date desc);
create index if not exists ledger_expense_idx on public.expense_ledger(expense_id);
create index if not exists audit_user_time_idx on public.audit_logs(user_id,"timestamp" desc);

create or replace function public.current_employee_id() returns uuid language sql stable security definer set search_path=public as $$ select employee_id from public.user_profiles where user_id=auth.uid() and account_status='active' $$;
create or replace function public.current_role() returns public.app_role language sql stable security definer set search_path=public as $$ select role from public.user_profiles where user_id=auth.uid() and account_status='active' $$;
create or replace function public.is_manager() returns boolean language sql stable security definer set search_path=public as $$ select coalesce(public.current_role()='manager',false) $$;
create or replace function public.is_supervisor_of(target uuid) returns boolean language sql stable security definer set search_path=public as $$ select exists(select 1 from public.employee_hierarchy h where h.employee_id=target and h.superior_id=public.current_employee_id()) $$;

alter table public.employee_hierarchy enable row level security;
alter table public.user_profiles enable row level security;
alter table public.expense_requests enable row level security;
alter table public.expense_ledger enable row level security;
alter table public.supervisor_limits enable row level security;
alter table public.expense_documents enable row level security;
alter table public.approval_history enable row level security;
alter table public.notifications enable row level security;
alter table public.audit_logs enable row level security;

drop policy if exists hierarchy_read_scope on public.employee_hierarchy;
create policy hierarchy_read_scope on public.employee_hierarchy for select to authenticated using (employee_id=public.current_employee_id() or superior_id=public.current_employee_id() or manager_id=public.current_employee_id() or public.is_manager());
drop policy if exists hierarchy_manager_write on public.employee_hierarchy;
create policy hierarchy_manager_write on public.employee_hierarchy for all to authenticated using (public.is_manager()) with check (public.is_manager());
drop policy if exists user_profile_read_scope on public.user_profiles;
create policy user_profile_read_scope on public.user_profiles for select to authenticated using (user_id=auth.uid() or public.is_manager() or public.is_supervisor_of(employee_id));
drop policy if exists user_profile_manager_write on public.user_profiles;
create policy user_profile_manager_write on public.user_profiles for all to authenticated using (public.is_manager()) with check (public.is_manager());
drop policy if exists expense_read_scope on public.expense_requests;
create policy expense_read_scope on public.expense_requests for select to authenticated using (employee_id=public.current_employee_id() or superior_id=public.current_employee_id() or public.is_manager());
drop policy if exists expense_employee_insert on public.expense_requests;
create policy expense_employee_insert on public.expense_requests for insert to authenticated with check (employee_id=public.current_employee_id() and public.current_role()='employee');
drop policy if exists expense_approver_update on public.expense_requests;
create policy expense_approver_update on public.expense_requests for update to authenticated using (superior_id=public.current_employee_id() or public.is_manager()) with check (superior_id=public.current_employee_id() or public.is_manager());
drop policy if exists ledger_read_scope on public.expense_ledger;
create policy ledger_read_scope on public.expense_ledger for select to authenticated using (employee_id=public.current_employee_id() or exists(select 1 from public.employee_hierarchy h where h.employee_id=expense_ledger.employee_id and h.superior_id=public.current_employee_id()) or public.is_manager());
drop policy if exists supervisor_limits_read_scope on public.supervisor_limits;
create policy supervisor_limits_read_scope on public.supervisor_limits for select to authenticated using (supervisor_id=public.current_employee_id() or public.is_manager());
drop policy if exists supervisor_limits_manager_write on public.supervisor_limits;
create policy supervisor_limits_manager_write on public.supervisor_limits for all to authenticated using (public.is_manager()) with check (public.is_manager());
drop policy if exists documents_read_scope on public.expense_documents;
create policy documents_read_scope on public.expense_documents for select to authenticated using (exists(select 1 from public.expense_requests e where e.expense_id=expense_id and (e.employee_id=public.current_employee_id() or e.superior_id=public.current_employee_id() or public.is_manager())));
drop policy if exists documents_insert_owner on public.expense_documents;
create policy documents_insert_owner on public.expense_documents for insert to authenticated with check (uploaded_by=public.current_employee_id() and exists(select 1 from public.expense_requests e where e.expense_id=expense_id and e.employee_id=public.current_employee_id()));
drop policy if exists approval_read_scope on public.approval_history;
create policy approval_read_scope on public.approval_history for select to authenticated using (exists(select 1 from public.expense_requests e where e.expense_id=expense_id and (e.employee_id=public.current_employee_id() or e.superior_id=public.current_employee_id() or public.is_manager())));
drop policy if exists approval_insert_actor on public.approval_history;
create policy approval_insert_actor on public.approval_history for insert to authenticated with check (actor_id=public.current_employee_id());
drop policy if exists notification_read_scope on public.notifications;
create policy notification_read_scope on public.notifications for select to authenticated using (recipient_user_id=auth.uid());
drop policy if exists notification_update_scope on public.notifications;
drop policy if exists notification_insert_system on public.notifications;
drop policy if exists audit_read_scope on public.audit_logs;
create policy audit_read_scope on public.audit_logs for select to authenticated using (public.is_manager() or user_id=public.current_employee_id());
drop policy if exists audit_insert_actor on public.audit_logs;
create policy audit_insert_actor on public.audit_logs for insert to authenticated with check (user_id=public.current_employee_id());

create or replace function public.write_audit_row() returns trigger language plpgsql security definer set search_path=public as $$
declare who uuid; who_name text; old_data jsonb; new_data jsonb; row_id uuid;
begin
  who := coalesce(auth.uid(), public.current_employee_id());
  if tg_op='INSERT' then old_data:=null; new_data:=to_jsonb(new); row_id:=coalesce((new_data->>'employee_id')::uuid,(new_data->>'expense_id')::uuid,(new_data->>'user_id')::uuid);
  elsif tg_op='DELETE' then old_data:=to_jsonb(old); new_data:=null; row_id:=coalesce((old_data->>'employee_id')::uuid,(old_data->>'expense_id')::uuid,(old_data->>'user_id')::uuid);
  else old_data:=to_jsonb(old); new_data:=to_jsonb(new); row_id:=coalesce((new_data->>'employee_id')::uuid,(new_data->>'expense_id')::uuid,(new_data->>'user_id')::uuid); end if;
  select full_name into who_name from public.user_profiles where user_id=who;
  insert into public.audit_logs(user_id,user_name,action,affected_record_id,previous_value,new_value) values(who,who_name,tg_table_name||'_'||lower(tg_op),row_id,old_data,new_data);
  return null;
end $$;
drop trigger if exists hierarchy_audit on public.employee_hierarchy;
create trigger hierarchy_audit after insert or update or delete on public.employee_hierarchy for each row execute function public.write_audit_row();
drop trigger if exists expense_audit on public.expense_requests;
create trigger expense_audit after insert or update or delete on public.expense_requests for each row execute function public.write_audit_row();
drop trigger if exists ledger_audit on public.expense_ledger;
create trigger ledger_audit after insert or update or delete on public.expense_ledger for each row execute function public.write_audit_row();

-- Notifications are created inside the same database transaction as each expense state change.
create or replace function public.notify_expense_change() returns trigger language plpgsql security definer set search_path=public as $$
declare actor uuid; recipient uuid; title text; message text; kind text;
begin
  actor := coalesce(auth.uid(), case when tg_op='UPDATE' and new.approval_status='pending_supervisor' and new.approval_status is distinct from old.approval_status then new.employee_id else new.current_approver end, new.employee_id);
  if tg_op='INSERT' then
    recipient := new.superior_id; title := 'Expense submitted'; message := 'A team member submitted an expense request for your review.'; kind := 'approval';
    if recipient is not null then insert into public.notifications(recipient_user_id,sender_user_id,expense_id,notification_title,notification_message,notification_type) values(recipient,actor,new.expense_id,title,message,kind); end if;
    insert into public.notifications(recipient_user_id,sender_user_id,expense_id,notification_title,notification_message,notification_type) values(new.employee_id,actor,new.expense_id,'Expense request received','Your expense request was submitted for review.','expense');
    return new;
  end if;
  if new.approval_status is not distinct from old.approval_status then
    if new.approval_status='refunded' and new.refunded_amount > old.refunded_amount then
      insert into public.notifications(recipient_user_id,sender_user_id,expense_id,notification_title,notification_message,notification_type) values(new.employee_id,actor,new.expense_id,'Refund updated','An additional reimbursement was recorded for your expense.','refund');
    end if;
    return new;
  end if;
  if new.approval_status='pending_manager' then
    recipient := new.manager_id; title := 'Manager approval requested'; message := 'An expense request was forwarded for your review.'; kind := 'approval';
  elsif new.approval_status='pending_supervisor' then
    recipient := new.superior_id; title := 'Expense ready for review'; message := 'An employee provided the requested information. The expense is ready for review.'; kind := 'approval';
  elsif new.approval_status='on_hold' or new.approval_status in ('approved','rejected','refunded') then
    recipient := new.employee_id;
    if new.approval_status='on_hold' then title := 'More information requested'; message := 'Your expense request needs more information. Sign in to review the request.';
    elsif new.approval_status='refunded' then title := 'Refund recorded'; message := 'A refund was recorded for your expense request.';
    elsif new.approval_status='approved' then title := 'Expense approved'; message := 'Your expense request was approved.';
    else title := 'Expense not approved'; message := 'Your expense request was declined. Sign in to review the decision.'; end if;
    kind := case when new.approval_status='refunded' then 'refund' else 'expense' end;
  else return new; end if;
  if recipient is not null then insert into public.notifications(recipient_user_id,sender_user_id,expense_id,notification_title,notification_message,notification_type) values(recipient,actor,new.expense_id,title,message,kind); end if;
  if new.approval_status='refunded' and new.current_approver is not distinct from new.superior_id and new.manager_id is not null then
    insert into public.notifications(recipient_user_id,sender_user_id,expense_id,notification_title,notification_message,notification_type) values(new.manager_id,actor,new.expense_id,'Supervisor refund completed','A supervisor recorded a refund for an employee expense.','refund');
  end if;
  return new;
end $$;
drop trigger if exists expense_notification_events on public.expense_requests;
create trigger expense_notification_events after insert or update on public.expense_requests for each row execute function public.notify_expense_change();

-- Account events initiated through authenticated SQL sessions are also recorded.
create or replace function public.notify_account_change() returns trigger language plpgsql security definer set search_path=public as $$
declare changed boolean;
begin
  changed := tg_op='INSERT' or (new.role,new.account_status,new.superior_id,new.manager_id,new.department) is distinct from (old.role,old.account_status,old.superior_id,old.manager_id,old.department);
  if changed and auth.uid() is not null and new.user_id <> auth.uid() then
    insert into public.notifications(recipient_user_id,sender_user_id,notification_title,notification_message,notification_type)
    values(new.user_id,auth.uid(),'Account details updated','A manager changed your account or reporting details. Sign in to review your profile.','account');
  end if;
  return new;
end $$;
drop trigger if exists profile_notification_events on public.user_profiles;
create trigger profile_notification_events after insert or update on public.user_profiles for each row execute function public.notify_account_change();

create or replace function public.audit_notification_event() returns trigger language plpgsql security definer set search_path=public as $$
begin
  if tg_op='INSERT' then
    insert into public.audit_logs(user_id,user_name,action,affected_record_id,new_value)
    select coalesce(new.sender_user_id,new.recipient_user_id),p.full_name,'notification_created',new.notification_id,
      jsonb_build_object('recipient_user_id',new.recipient_user_id,'notification_type',new.notification_type)
    from (select 1) x left join public.user_profiles p on p.user_id=coalesce(new.sender_user_id,new.recipient_user_id);
    return new;
  elsif old.is_read is distinct from new.is_read and new.is_read then
    insert into public.audit_logs(user_id,user_name,action,affected_record_id,previous_value,new_value)
    select new.recipient_user_id,p.full_name,'notification_read',new.notification_id,jsonb_build_object('is_read',false),jsonb_build_object('is_read',true)
    from (select 1) x left join public.user_profiles p on p.user_id=new.recipient_user_id;
  end if;
  return new;
end $$;
drop trigger if exists notification_audit_events on public.notifications;
create trigger notification_audit_events after insert or update on public.notifications for each row execute function public.audit_notification_event();

create index if not exists notifications_recipient_created_idx on public.notifications(recipient_user_id,created_at desc);
do $$ begin alter publication supabase_realtime add table public.notifications; exception when duplicate_object then null; when undefined_object then null; end $$;

create or replace view public.profiles with (security_invoker=true) as
select user_id as id,email,full_name,role,department,superior_id as supervisor_id,manager_id,(account_status='active') as is_active,created_at from public.user_profiles;
create or replace view public.expenses with (security_invoker=true) as
select expense_id as id,employee_id,employee_name,superior_id as supervisor_id,superior_name,manager_id,manager_name,expense_type as category,expense_description as description,requested_amount as amount,approved_amount,refunded_amount,expense_date,supplier_name,payment_details,invoice_number,invoice_file_url as invoice_path,expense_document_type,current_approver as approver_id,approval_status as status,payment_status,rejection_reason,information_request,refund_reference,refund_date,remarks,created_at,updated_at from public.expense_requests;create or replace view public.financial_ledger with (security_invoker=true) as
select l.transaction_id,l.expense_id,l.employee_id,l.employee_name,e.superior_id as supervisor_id,l.superior_name,l.manager_name,l.expense_type,l.transaction_type,l.requested_amount,l.approved_amount,l.refunded_amount,l.payment_reference,l.invoice_number,l.transaction_date,l.recorded_by,l.remarks from public.expense_ledger l join public.expense_requests e using(expense_id);

insert into storage.buckets(id,name,public,file_size_limit,allowed_mime_types) values('expense-documents','expense-documents',false,10485760,array['application/pdf','image/jpeg','image/png']) on conflict(id) do update set public=false,file_size_limit=excluded.file_size_limit,allowed_mime_types=excluded.allowed_mime_types;
drop policy if exists expense_docs_select on storage.objects;
create policy expense_docs_select on storage.objects for select to authenticated using(bucket_id='expense-documents' and exists(select 1 from public.expense_documents d join public.expense_requests e on e.expense_id=d.expense_id where d.storage_path=name and (e.employee_id=public.current_employee_id() or e.superior_id=public.current_employee_id() or public.is_manager())));
drop policy if exists expense_docs_insert on storage.objects;
create policy expense_docs_insert on storage.objects for insert to authenticated with check(bucket_id='expense-documents' and auth.uid() is not null and exists(select 1 from public.expense_requests e where e.employee_id=public.current_employee_id() and name like e.expense_id::text||'/%'));
