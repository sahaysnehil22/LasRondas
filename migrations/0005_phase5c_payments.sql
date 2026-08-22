-- Phase 5C Payment System Schema
create table if not exists payments (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references orders(id),
  customer_id uuid not null references customers(id),
  payment_method payment_method_type not null default 'yape',
  amount numeric(10,2) not null check (amount >= 0),
  currency char(3) not null default 'PEN',
  status payment_status_type not null default 'pending_payment',
  payment_reference text,
  proof_media_id text,
  proof_media_path text,
  submitted_at timestamptz,
  reviewed_at timestamptz,
  reviewed_by text,
  rejection_reason text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index if not exists payments_order_idx on payments (order_id);
create index if not exists payments_customer_idx on payments (customer_id, created_at desc);
create index if not exists payments_status_idx on payments (status, created_at desc);
