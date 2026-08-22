-- Las Rondas source-of-truth schema. Apply with Supabase CLI or psql.
create extension if not exists pgcrypto;

create type rubro_type as enum ('cevicheria', 'carnes');
create type fulfillment_type as enum ('delivery', 'pickup');
create type payment_method_type as enum ('yape', 'bank_transfer', 'cash');
create type payment_status_type as enum ('not_required', 'pending_payment', 'proof_submitted', 'pending_staff_approval', 'approved', 'rejected');
create type order_status_type as enum ('draft', 'awaiting_customer_confirmation', 'pending_payment', 'payment_proof_submitted', 'pending_staff_approval', 'confirmed', 'preparing', 'ready_for_delivery', 'ready_for_pickup', 'out_for_delivery', 'delivered', 'picked_up', 'feedback_pending', 'completed', 'rejected', 'cancelled');
create type reservation_status_type as enum ('requested', 'under_review', 'confirmed', 'rejected', 'cancelled', 'completed');
create type proof_review_status_type as enum ('submitted', 'approved', 'rejected');
create type escalation_status_type as enum ('open', 'acknowledged', 'resolved');

create table business_config (
  key text primary key,
  value jsonb not null,
  updated_at timestamptz not null default now(),
  updated_by text
);

insert into business_config (key, value) values
  ('timezone', '"America/Lima"'),
  ('yape_number', '"912057138"'),
  ('delivery_pricing_policy', '"staff_quote_required"'),
  ('bank_transfer_details', 'null'),
  ('admin_recipient', 'null'),
  ('busy_mode', '{"enabled": false, "estimated_delay_minutes": 60}'),
  ('business_hours', '{"mon_thu":{"cevicheria":["05:00","17:00"],"carnes":["17:00","00:00"]},"fri_sun":{"cevicheria":["05:00","17:00"],"carnes":["13:00","00:00"]}}')
on conflict (key) do nothing;

create table customers (
  id uuid primary key default gen_random_uuid(),
  whatsapp_id text not null unique,
  display_name text,
  phone_number text,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table sessions (
  id uuid primary key default gen_random_uuid(),
  customer_id uuid not null unique references customers(id),
  active_rubro rubro_type,
  conversation_state text not null default 'idle',
  active_cart_id uuid,
  context jsonb not null default '{}'::jsonb,
  last_message_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table menu_categories (
  id uuid primary key default gen_random_uuid(),
  rubro rubro_type not null,
  slug text not null unique,
  name text not null,
  display_order integer not null default 0,
  active boolean not null default true,
  created_at timestamptz not null default now()
);

create table menu_items (
  id uuid primary key default gen_random_uuid(),
  category_id uuid not null references menu_categories(id),
  rubro rubro_type not null,
  name text not null,
  normalized_name text not null,
  description text,
  dine_in_price numeric(10,2) not null check (dine_in_price >= 0),
  pickup_price numeric(10,2) not null check (pickup_price >= 0),
  delivery_price numeric(10,2) check (delivery_price >= 0),
  available boolean not null default true,
  active boolean not null default true,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  unique(category_id, normalized_name)
);
create index menu_items_search_idx on menu_items using gin (to_tsvector('simple', name || ' ' || coalesce(description, '')));
create index menu_items_rubro_idx on menu_items (rubro, active, available);

create table option_groups (
  id uuid primary key default gen_random_uuid(),
  rubro rubro_type not null,
  name text not null,
  selection_min integer not null default 0 check (selection_min >= 0),
  selection_max integer check (selection_max is null or selection_max >= selection_min),
  required boolean not null default false,
  active boolean not null default true,
  metadata jsonb not null default '{}'::jsonb,
  unique(rubro, name)
);
create table options (
  id uuid primary key default gen_random_uuid(),
  option_group_id uuid not null references option_groups(id) on delete cascade,
  name text not null,
  price_delta numeric(10,2) not null default 0 check (price_delta >= 0),
  active boolean not null default true,
  display_order integer not null default 0,
  unique(option_group_id, name)
);
create table menu_item_option_groups (
  menu_item_id uuid not null references menu_items(id) on delete cascade,
  option_group_id uuid not null references option_groups(id) on delete cascade,
  primary key (menu_item_id, option_group_id)
);

create table carts (
  id uuid primary key default gen_random_uuid(),
  customer_id uuid not null references customers(id),
  rubro rubro_type not null,
  fulfillment_type fulfillment_type,
  status text not null default 'active' check (status in ('active', 'checked_out', 'abandoned')),
  idempotency_key text unique,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
alter table sessions add constraint sessions_active_cart_fk foreign key (active_cart_id) references carts(id);
create table cart_items (
  id uuid primary key default gen_random_uuid(),
  cart_id uuid not null references carts(id) on delete cascade,
  menu_item_id uuid not null references menu_items(id),
  quantity integer not null check (quantity > 0),
  selected_options jsonb not null default '[]'::jsonb,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table orders (
  id uuid primary key default gen_random_uuid(),
  order_number bigint generated always as identity unique,
  customer_id uuid not null references customers(id),
  cart_id uuid unique references carts(id),
  rubro rubro_type not null,
  fulfillment_type fulfillment_type not null,
  payment_method payment_method_type not null,
  payment_status payment_status_type not null default 'not_required',
  status order_status_type not null default 'draft',
  customer_name text,
  customer_phone text,
  delivery_address text,
  delivery_reference text,
  items_total numeric(10,2) not null default 0 check (items_total >= 0),
  delivery_fee numeric(10,2) check (delivery_fee >= 0),
  total numeric(10,2) not null default 0 check (total >= 0),
  currency char(3) not null default 'PEN',
  idempotency_key text unique,
  placed_at timestamptz,
  change_window_ends_at timestamptz,
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
create index orders_customer_idx on orders(customer_id, created_at desc);
create index orders_status_idx on orders(status, created_at desc);
create table order_items (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references orders(id) on delete cascade,
  source_menu_item_id uuid references menu_items(id),
  item_name text not null,
  selected_options jsonb not null default '[]'::jsonb,
  quantity integer not null check (quantity > 0),
  unit_price numeric(10,2) not null check (unit_price >= 0),
  subtotal numeric(10,2) not null check (subtotal >= 0),
  notes text
);

create table payment_proofs (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references orders(id),
  storage_path text not null,
  media_id text unique,
  submitted_at timestamptz not null default now(),
  review_status proof_review_status_type not null default 'submitted',
  reviewed_at timestamptz,
  reviewed_by text,
  review_notes text
);

create table reservations (
  id uuid primary key default gen_random_uuid(),
  customer_id uuid references customers(id),
  rubro rubro_type,
  customer_name text not null,
  customer_phone text not null,
  reservation_at timestamptz not null,
  party_size integer not null check (party_size > 0),
  occasion text,
  preordered_food jsonb not null default '[]'::jsonb,
  notes text,
  status reservation_status_type not null default 'requested',
  staff_notes text,
  idempotency_key text unique,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table promotions (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  rubro rubro_type,
  description text,
  rules jsonb not null default '{}'::jsonb,
  starts_at timestamptz not null,
  ends_at timestamptz not null,
  active boolean not null default true,
  created_at timestamptz not null default now(),
  check (ends_at > starts_at)
);
create table feedback (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null unique references orders(id),
  rating integer check (rating between 1 and 5),
  requested_at timestamptz,
  received_at timestamptz,
  metadata jsonb not null default '{}'::jsonb
);
create table escalations (
  id uuid primary key default gen_random_uuid(),
  customer_id uuid references customers(id),
  order_id uuid references orders(id),
  reservation_id uuid references reservations(id),
  reason text not null,
  details jsonb not null default '{}'::jsonb,
  status escalation_status_type not null default 'open',
  assigned_to text,
  created_at timestamptz not null default now(),
  resolved_at timestamptz
);
create table webhook_events (
  id uuid primary key default gen_random_uuid(),
  provider text not null,
  event_id text not null,
  payload jsonb not null,
  processing_status text not null default 'received' check (processing_status in ('received', 'processing', 'processed', 'failed')),
  processed_at timestamptz,
  created_at timestamptz not null default now(),
  unique(provider, event_id)
);
create table audit_events (
  id uuid primary key default gen_random_uuid(),
  entity_type text not null,
  entity_id uuid,
  action text not null,
  actor_type text not null,
  actor_id text,
  idempotency_key text,
  payload jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now()
);
create index audit_events_entity_idx on audit_events(entity_type, entity_id, created_at desc);

-- TODO: enable RLS and add staff/service-role policies before exposing direct Supabase APIs.
