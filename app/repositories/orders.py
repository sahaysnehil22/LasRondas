import asyncio
from decimal import Decimal
from typing import Any, Protocol
from uuid import UUID

from app.models.domain import OrderStatus, PaymentStatus
from app.schemas.orders import OrderResult


class OrderRepository(Protocol):
    async def get_by_idempotency(self, *, customer_id: UUID, idempotency_key: str) -> OrderResult | None: ...
    async def get(self, *, order_id: UUID, customer_id: UUID) -> OrderResult | None: ...
    async def get_by_id(self, *, order_id: UUID) -> OrderResult | None: ...
    async def get_by_id_prefix(self, *, prefix: str) -> OrderResult | None: ...
    async def latest(self, *, customer_id: UUID) -> OrderResult | None: ...
    async def create(self, order: OrderResult) -> OrderResult: ...
    async def update_status(self, *, order_id: UUID, status: OrderStatus) -> OrderResult: ...
    async def update_payment_status(self, *, order_id: UUID, payment_status: PaymentStatus) -> OrderResult: ...
    async def update_fee_and_total(self, *, order_id: UUID, delivery_fee: Decimal, total: Decimal) -> OrderResult: ...
    async def get_by_number(self, *, order_number: int) -> OrderResult | None: ...




class InMemoryOrderRepository(OrderRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.orders: dict[UUID, OrderResult] = {}

    async def get_by_idempotency(self, *, customer_id: UUID, idempotency_key: str) -> OrderResult | None:
        async with self._lock:
            return next((order.model_copy(deep=True) for order in self.orders.values()
                         if order.customer_id == customer_id and order.idempotency_key == idempotency_key), None)

    async def get(self, *, order_id: UUID, customer_id: UUID) -> OrderResult | None:
        async with self._lock:
            order = self.orders.get(order_id)
            return order.model_copy(deep=True) if order and order.customer_id == customer_id else None

    async def get_by_id(self, *, order_id: UUID) -> OrderResult | None:
        async with self._lock:
            order = self.orders.get(order_id)
            return order.model_copy(deep=True) if order else None

    async def get_by_id_prefix(self, *, prefix: str) -> OrderResult | None:
        p = prefix.lower().strip()
        async with self._lock:
            return next((order.model_copy(deep=True) for order in self.orders.values()
                         if str(order.id).lower().replace("-", "").startswith(p) or str(order.id).lower().startswith(p)), None)



    async def latest(self, *, customer_id: UUID) -> OrderResult | None:
        async with self._lock:
            matches = [order for order in self.orders.values() if order.customer_id == customer_id]
            return max(matches, key=lambda order: order.confirmed_at).model_copy(deep=True) if matches else None

    async def create(self, order: OrderResult) -> OrderResult:
        async with self._lock:
            existing = next((value for value in self.orders.values() if value.customer_id == order.customer_id
                             and value.idempotency_key == order.idempotency_key), None)
            if existing:
                return existing.model_copy(deep=True)
            self.orders[order.id] = order.model_copy(deep=True)
            return order.model_copy(deep=True)

    async def update_status(self, *, order_id: UUID, status: OrderStatus) -> OrderResult:
        async with self._lock:
            order = self.orders[order_id].model_copy(update={"status": status})
            self.orders[order_id] = order
            return order.model_copy(deep=True)

    async def update_payment_status(self, *, order_id: UUID, payment_status: PaymentStatus) -> OrderResult:
        async with self._lock:
            order = self.orders[order_id].model_copy(update={"payment_status": payment_status})
            self.orders[order_id] = order
            return order.model_copy(deep=True)

    async def update_fee_and_total(self, *, order_id: UUID, delivery_fee: Decimal, total: Decimal) -> OrderResult:
        async with self._lock:
            order = self.orders[order_id].model_copy(update={"delivery_fee": delivery_fee, "total": total})
            self.orders[order_id] = order
            return order.model_copy(deep=True)

    async def get_by_number(self, *, order_number: int) -> OrderResult | None:
        async with self._lock:
            return next((order.model_copy(deep=True) for order in self.orders.values()), None)



class SupabaseOrderRepository(OrderRepository):
    """Supabase-backed order persistence.

    Maps to the ``orders`` and ``order_items`` tables created in migration 0001.
    Order items are stored as JSONB in the ``metadata`` column alongside a
    denormalized ``order_items`` child table for reporting queries.
    """

    def __init__(self, client: Any) -> None:
        self._client = client

    async def get_by_idempotency(self, *, customer_id: UUID, idempotency_key: str) -> OrderResult | None:
        def query() -> OrderResult | None:
            res = (
                self._client.table("orders")
                .select("*")
                .eq("customer_id", str(customer_id))
                .eq("idempotency_key", idempotency_key)
                .maybe_single()
                .execute()
            )
            raw = res.data if res is not None and hasattr(res, "data") else None
            return self._hydrate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get(self, *, order_id: UUID, customer_id: UUID) -> OrderResult | None:
        def query() -> OrderResult | None:
            res = (
                self._client.table("orders")
                .select("*")
                .eq("id", str(order_id))
                .eq("customer_id", str(customer_id))
                .maybe_single()
                .execute()
            )
            raw = res.data if res is not None and hasattr(res, "data") else None
            return self._hydrate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def latest(self, *, customer_id: UUID) -> OrderResult | None:
        def query() -> OrderResult | None:
            res = (
                self._client.table("orders")
                .select("*")
                .eq("customer_id", str(customer_id))
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            raw = res.data if res is not None and hasattr(res, "data") else None
            return self._hydrate(raw[0]) if raw and isinstance(raw, list) and len(raw) > 0 else None
        return await asyncio.to_thread(query)

    async def create(self, order: OrderResult) -> OrderResult:
        def query() -> OrderResult:
            # Check idempotency first
            res = (
                self._client.table("orders")
                .select("*")
                .eq("customer_id", str(order.customer_id))
                .eq("idempotency_key", order.idempotency_key)
                .maybe_single()
                .execute()
            )
            existing = res.data if res is not None and hasattr(res, "data") else None
            if existing:
                return self._hydrate(existing)

            order_data = {
                "id": str(order.id),
                "customer_id": str(order.customer_id),
                "cart_id": str(order.cart_id),
                "rubro": order.rubro.value,
                "fulfillment_type": order.fulfillment_type.value,
                "payment_method": order.payment_method.value,
                "payment_status": order.payment_status.value,
                "status": order.status.value,
                "customer_name": order.customer_name,
                "customer_phone": order.customer_phone,
                "delivery_address": order.delivery_address,
                "delivery_reference": order.delivery_reference,
                "items_total": str(order.subtotal),
                "delivery_fee": str(order.delivery_fee) if order.delivery_fee is not None else None,
                "total": str(order.total),
                "idempotency_key": order.idempotency_key,
                "placed_at": order.confirmed_at.isoformat(),
                "change_window_ends_at": order.cancellation_deadline.isoformat(),
                "metadata": {
                    "items": [item.model_dump(mode="json") for item in order.items],
                    "notes": order.notes,
                    "modification_deadline": order.modification_deadline.isoformat(),
                    "cancellation_deadline": order.cancellation_deadline.isoformat(),
                },
            }
            res = self._client.table("orders").insert(order_data).execute()
            return self._hydrate(res.data[0])
        return await asyncio.to_thread(query)

    async def update_status(self, *, order_id: UUID, status: OrderStatus) -> OrderResult:
        def query() -> OrderResult:
            res = (
                self._client.table("orders")
                .update({"status": status.value})
                .eq("id", str(order_id))
                .execute()
            )
            return self._hydrate(res.data[0])
        return await asyncio.to_thread(query)

    async def update_payment_status(self, *, order_id: UUID, payment_status: PaymentStatus) -> OrderResult:
        def query() -> OrderResult:
            res = (
                self._client.table("orders")
                .update({"payment_status": payment_status.value})
                .eq("id", str(order_id))
                .execute()
            )
            return self._hydrate(res.data[0])
        return await asyncio.to_thread(query)

    async def update_fee_and_total(self, *, order_id: UUID, delivery_fee: Decimal, total: Decimal) -> OrderResult:
        def query() -> OrderResult:
            res = (
                self._client.table("orders")
                .update({"delivery_fee": str(delivery_fee), "total": str(total)})
                .eq("id", str(order_id))
                .execute()
            )
            return self._hydrate(res.data[0])
        return await asyncio.to_thread(query)


    async def get_by_number(self, *, order_number: int) -> OrderResult | None:
        def query() -> OrderResult | None:
            res = (
                self._client.table("orders")
                .select("*")
                .eq("order_number", order_number)
                .maybe_single()
                .execute()
            )
            raw = res.data if res is not None and hasattr(res, "data") else None
            return self._hydrate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get_by_id(self, *, order_id: UUID) -> OrderResult | None:
        def query() -> OrderResult | None:
            res = (
                self._client.table("orders")
                .select("*")
                .eq("id", str(order_id))
                .maybe_single()
                .execute()
            )
            raw = res.data if res is not None and hasattr(res, "data") else None
            return self._hydrate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get_by_id_prefix(self, *, prefix: str) -> OrderResult | None:
        p = prefix.lower().strip().replace("#", "")
        def query() -> OrderResult | None:
            res = (
                self._client.table("orders")
                .select("*")
                .order("created_at", desc=True)
                .limit(50)
                .execute()
            )
            data = res.data if res is not None and hasattr(res, "data") and res.data else []
            for row in data:
                row_id_clean = str(row.get("id", "")).lower().replace("-", "")
                if row_id_clean.startswith(p) or str(row.get("id", "")).lower().startswith(p):
                    return self._hydrate(row)
            return None
        return await asyncio.to_thread(query)





    @staticmethod
    def _hydrate(raw: dict) -> OrderResult:
        """Reconstruct an OrderResult from the database row.

        Order items and deadline metadata are stored in the ``metadata`` JSONB
        column to preserve the immutable snapshot without requiring joins on
        every read.
        """
        from datetime import datetime
        from decimal import Decimal

        from app.models.domain import FulfillmentType, PaymentMethod
        from app.schemas.orders import OrderItemResult

        meta = raw.get("metadata") or {}
        items_raw = meta.get("items", [])
        items = [OrderItemResult.model_validate(item) for item in items_raw]

        confirmed_at = datetime.fromisoformat(raw["placed_at"]) if raw.get("placed_at") else datetime.fromisoformat(raw["created_at"])
        mod_deadline = datetime.fromisoformat(meta["modification_deadline"]) if meta.get("modification_deadline") else confirmed_at
        cancel_deadline = datetime.fromisoformat(meta["cancellation_deadline"]) if meta.get("cancellation_deadline") else datetime.fromisoformat(raw.get("change_window_ends_at") or raw["created_at"])

        return OrderResult(
            id=raw["id"],
            customer_id=raw["customer_id"],
            cart_id=raw["cart_id"],
            rubro=raw["rubro"],
            fulfillment_type=FulfillmentType(raw["fulfillment_type"]),
            payment_method=PaymentMethod(raw.get("payment_method", "yape")),
            payment_status=PaymentStatus(raw.get("payment_status", "pending_payment")),
            status=OrderStatus(raw["status"]),
            customer_name=raw.get("customer_name", ""),
            customer_phone=raw.get("customer_phone", ""),
            delivery_address=raw.get("delivery_address"),
            delivery_reference=raw.get("delivery_reference"),
            notes=meta.get("notes"),
            items=items,
            subtotal=Decimal(str(raw.get("items_total", "0"))),
            delivery_fee=Decimal(str(raw["delivery_fee"])) if raw.get("delivery_fee") is not None else None,
            total=Decimal(str(raw.get("total", "0"))),
            idempotency_key=raw.get("idempotency_key", ""),
            confirmed_at=confirmed_at,
            modification_deadline=mod_deadline,
            cancellation_deadline=cancel_deadline,
        )

