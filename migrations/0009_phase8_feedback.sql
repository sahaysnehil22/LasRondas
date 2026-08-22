-- Phase 8 Customer Feedback Schema

-- Idempotently create the enum type (may not exist from earlier migrations).
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'feedback_status_type') THEN
    CREATE TYPE feedback_status_type AS ENUM ('pending', 'requested', 'submitted', 'expired', 'cancelled');
  ELSE
    -- Type exists but may lack 'cancelled'; add idempotently.
    BEGIN
      ALTER TYPE feedback_status_type ADD VALUE IF NOT EXISTS 'cancelled';
    EXCEPTION WHEN duplicate_object THEN
      NULL;
    END;
  END IF;
END
$$;


create table if not exists customer_feedback (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references orders(id) on delete cascade,
  customer_id uuid not null references customers(id),
  rating int check (rating >= 1 and rating <= 5),
  comment text,
  status feedback_status_type not null default 'pending',
  requested_at timestamptz,
  submitted_at timestamptz,
  escalation_id uuid references escalations(id),
  idempotency_key text unique,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  constraint customer_feedback_order_unique unique (order_id)
);

create index if not exists customer_feedback_order_idx on customer_feedback (order_id);
create index if not exists customer_feedback_customer_idx on customer_feedback (customer_id, status);
create index if not exists customer_feedback_status_requested_idx on customer_feedback (status, requested_at);
