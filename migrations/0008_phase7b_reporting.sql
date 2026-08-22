-- Phase 7B Reporting Sync Log Schema

create table if not exists reporting_sync_log (
  id uuid primary key default gen_random_uuid(),
  entity_type text not null,
  entity_id uuid not null,
  status text not null default 'pending',
  attempt_count int not null default 0,
  error_message text,
  last_attempt_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint reporting_sync_log_entity_unique unique (entity_type, entity_id)
);

create index if not exists reporting_sync_log_entity_idx on reporting_sync_log (entity_type, entity_id);
create index if not exists reporting_sync_log_status_idx on reporting_sync_log (status, updated_at desc);
