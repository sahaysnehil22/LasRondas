-- Phase 5A: preserve deterministic item prices/options at the instant they enter a cart.
alter type fulfillment_type add value if not exists 'dine_in';

alter table carts
  alter column fulfillment_type set default 'pickup';

update carts set fulfillment_type = 'pickup' where fulfillment_type is null;

alter table carts
  alter column fulfillment_type set not null;

alter table cart_items
  add column if not exists item_name text,
  add column if not exists unit_price_snapshot numeric(10,2),
  add column if not exists subtotal numeric(10,2);

-- Existing installations did not yet use carts. These defaults make the migration safe if one does.
update cart_items set item_name = 'Artículo' where item_name is null;
update cart_items set unit_price_snapshot = 0 where unit_price_snapshot is null;
update cart_items set subtotal = 0 where subtotal is null;

alter table cart_items
  alter column item_name set not null,
  alter column unit_price_snapshot set not null,
  alter column subtotal set not null;

alter table cart_items
  add constraint cart_items_unit_price_snapshot_nonnegative check (unit_price_snapshot >= 0),
  add constraint cart_items_subtotal_nonnegative check (subtotal >= 0);

-- Exactly one active cart is allowed per customer; cart rubro is therefore an authoritative lock.
create unique index if not exists carts_one_active_per_customer_idx
  on carts (customer_id) where status = 'active';
