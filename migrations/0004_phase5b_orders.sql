-- Phase 5B uses the Phase 1 order tables with immutable snapshots and explicit deadlines.
alter table orders
  add column if not exists confirmed_at timestamptz,
  add column if not exists modification_deadline timestamptz,
  add column if not exists cancellation_deadline timestamptz,
  add column if not exists notes text;

create index if not exists orders_customer_idempotency_idx on orders (customer_id, idempotency_key);
create index if not exists orders_customer_latest_idx on orders (customer_id, confirmed_at desc);
