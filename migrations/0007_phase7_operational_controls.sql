-- Phase 7 Operational Controls Schema
alter type escalation_status_type add value if not exists 'cancelled';

alter table escalations
  add column if not exists idempotency_key text unique,
  add column if not exists updated_at timestamptz not null default now();

create index if not exists escalations_customer_idx on escalations (customer_id, created_at desc);
create index if not exists escalations_status_idx on escalations (status, created_at desc);
create index if not exists escalations_customer_idempotency_idx on escalations (customer_id, idempotency_key);
