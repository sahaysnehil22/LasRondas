-- Phase 6 Reservation System Schema
alter table reservations
  add column if not exists special_requests text,
  add column if not exists rejection_reason text,
  add column if not exists reviewed_by text,
  add column if not exists confirmed_at timestamptz,
  add column if not exists cancelled_at timestamptz,
  add column if not exists rejected_at timestamptz;

create index if not exists reservations_customer_idx on reservations (customer_id, created_at desc);
create index if not exists reservations_status_idx on reservations (status, created_at desc);
create index if not exists reservations_at_idx on reservations (reservation_at);
create index if not exists reservations_idempotency_idx on reservations (customer_id, idempotency_key);
