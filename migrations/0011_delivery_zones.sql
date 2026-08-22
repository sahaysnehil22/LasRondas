-- Migration 0011: Zone-based delivery pricing table for Huamanga delivery coverage
create table if not exists delivery_zones (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  normalized_name text not null,
  aliases text[] not null default '{}',
  fee numeric(10,2) check (fee >= 0),
  fee_range_display text,
  requires_staff_quote boolean not null default false,
  created_at timestamptz not null default now()
);

create index if not exists idx_delivery_zones_normalized_name on delivery_zones (normalized_name);
