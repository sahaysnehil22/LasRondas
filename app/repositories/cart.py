import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from decimal import Decimal
from typing import Protocol
from uuid import UUID, uuid4

from app.models.domain import FulfillmentType, Rubro
from app.schemas.cart import CartItemResult, CartResult, SelectedOptionSnapshot


class CartRepository(Protocol):
    async def get_active_cart(self, *, customer_id: UUID) -> CartResult | None: ...

    async def get_cart(self, *, cart_id: UUID, customer_id: UUID | None = None) -> CartResult | None: ...

    async def create_active_cart(
        self, *, customer_id: UUID, rubro: Rubro, fulfillment_type: FulfillmentType
    ) -> CartResult: ...

    async def add_item(
        self, *, cart_id: UUID, menu_item_id: UUID, item_name: str, quantity: int,
        selected_options: list[SelectedOptionSnapshot], unit_price_snapshot: Decimal, subtotal: Decimal,
    ) -> CartItemResult: ...

    async def update_item_quantity(
        self, *, cart_id: UUID, cart_item_id: UUID, quantity: int, subtotal: Decimal
    ) -> CartItemResult | None: ...

    async def remove_item(self, *, cart_id: UUID, cart_item_id: UUID) -> bool: ...

    async def clear_cart(self, *, cart_id: UUID) -> None: ...

    async def update_cart_context(self, *, cart_id: UUID, rubro: Rubro, fulfillment_type: FulfillmentType) -> None: ...

    async def checkout_cart(self, *, cart_id: UUID) -> None: ...


class InMemoryCartRepository(CartRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._carts: dict[UUID, CartResult] = {}

    async def get_active_cart(self, *, customer_id: UUID) -> CartResult | None:
        async with self._lock:
            return next((cart.model_copy(deep=True) for cart in self._carts.values()
                         if cart.customer_id == customer_id and cart.status == "active"), None)

    async def get_cart(self, *, cart_id: UUID, customer_id: UUID | None = None) -> CartResult | None:
        async with self._lock:
            cart = self._carts.get(cart_id)
            if cart is None or (customer_id is not None and cart.customer_id != customer_id):
                return None
            return cart.model_copy(deep=True)

    async def create_active_cart(self, *, customer_id: UUID, rubro: Rubro, fulfillment_type: FulfillmentType) -> CartResult:
        async with self._lock:
            active = next((cart for cart in self._carts.values() if cart.customer_id == customer_id and cart.status == "active"), None)
            if active:
                return active.model_copy(deep=True)
            now = datetime.now(UTC)
            cart = CartResult(id=uuid4(), customer_id=customer_id, rubro=rubro, fulfillment_type=fulfillment_type,
                              created_at=now, updated_at=now)
            self._carts[cart.id] = cart
            return cart.model_copy(deep=True)

    async def add_item(self, *, cart_id: UUID, menu_item_id: UUID, item_name: str, quantity: int,
                       selected_options: list[SelectedOptionSnapshot], unit_price_snapshot: Decimal, subtotal: Decimal) -> CartItemResult:
        async with self._lock:
            cart = self._carts[cart_id]
            now = datetime.now(UTC)
            item = CartItemResult(id=uuid4(), menu_item_id=menu_item_id, item_name=item_name, quantity=quantity,
                                  selected_options=selected_options, unit_price_snapshot=unit_price_snapshot,
                                  subtotal=subtotal, created_at=now, updated_at=now)
            cart.items.append(item)
            cart.updated_at = now
            return item.model_copy(deep=True)

    async def update_item_quantity(self, *, cart_id: UUID, cart_item_id: UUID, quantity: int, subtotal: Decimal) -> CartItemResult | None:
        async with self._lock:
            cart = self._carts[cart_id]
            for index, item in enumerate(cart.items):
                if item.id == cart_item_id:
                    updated = item.model_copy(update={"quantity": quantity, "subtotal": subtotal, "updated_at": datetime.now(UTC)})
                    cart.items[index] = updated
                    cart.updated_at = updated.updated_at
                    return updated.model_copy(deep=True)
            return None

    async def remove_item(self, *, cart_id: UUID, cart_item_id: UUID) -> bool:
        async with self._lock:
            cart = self._carts[cart_id]
            kept = [item for item in cart.items if item.id != cart_item_id]
            if len(kept) == len(cart.items):
                return False
            cart.items = kept
            cart.updated_at = datetime.now(UTC)
            return True

    async def clear_cart(self, *, cart_id: UUID) -> None:
        async with self._lock:
            cart = self._carts[cart_id]
            cart.items = []
            cart.updated_at = datetime.now(UTC)

    async def update_cart_context(self, *, cart_id: UUID, rubro: Rubro, fulfillment_type: FulfillmentType) -> None:
        async with self._lock:
            cart = self._carts[cart_id]
            if cart.items:
                raise ValueError("Cannot change context on a non-empty cart.")
            cart.rubro = rubro
            cart.fulfillment_type = fulfillment_type
            cart.updated_at = datetime.now(UTC)

    async def checkout_cart(self, *, cart_id: UUID) -> None:
        async with self._lock:
            cart = self._carts[cart_id]
            cart.status = "checked_out"
            cart.updated_at = datetime.now(UTC)


class SupabaseCartRepository(CartRepository):
    def __init__(self, client: object) -> None:
        self._client = client

    @staticmethod
    def _item(row: Mapping[str, object]) -> CartItemResult:
        options = [SelectedOptionSnapshot.model_validate(value) for value in row.get("selected_options", [])]
        return CartItemResult(id=row["id"], menu_item_id=row["menu_item_id"], item_name=row.get("item_name") or "Artículo",
                              quantity=row["quantity"], selected_options=options,
                              unit_price_snapshot=row["unit_price_snapshot"], subtotal=row["subtotal"],
                              created_at=row.get("created_at"), updated_at=row.get("updated_at"))

    @classmethod
    def _cart(cls, row: Mapping[str, object]) -> CartResult:
        items = [cls._item(item) for item in row.get("cart_items", [])]
        subtotal = sum((item.subtotal for item in items), Decimal("0.00"))
        return CartResult(id=row["id"], customer_id=row["customer_id"], rubro=row["rubro"],
                          fulfillment_type=row["fulfillment_type"], status=row["status"], items=items,
                          subtotal=subtotal, total=subtotal, created_at=row.get("created_at"), updated_at=row.get("updated_at"))

    async def get_active_cart(self, *, customer_id: UUID) -> CartResult | None:
        return await self._get_one(customer_id=customer_id, active_only=True)

    async def get_cart(self, *, cart_id: UUID, customer_id: UUID | None = None) -> CartResult | None:
        return await self._get_one(cart_id=cart_id, customer_id=customer_id)

    async def _get_one(self, *, cart_id: UUID | None = None, customer_id: UUID | None = None, active_only: bool = False) -> CartResult | None:
        def query() -> CartResult | None:
            request = self._client.table("carts").select("*,cart_items(*)")
            if cart_id:
                request = request.eq("id", str(cart_id))
            if customer_id:
                request = request.eq("customer_id", str(customer_id))
            if active_only:
                request = request.eq("status", "active")
            res = request.maybe_single().execute()
            row = res.data if res is not None and hasattr(res, "data") else None
            return self._cart(row) if row else None
        return await asyncio.to_thread(query)


    async def create_active_cart(self, *, customer_id: UUID, rubro: Rubro, fulfillment_type: FulfillmentType) -> CartResult:
        existing = await self.get_active_cart(customer_id=customer_id)
        if existing:
            return existing
        def insert() -> CartResult:
            res = self._client.table("carts").insert({"customer_id": str(customer_id), "rubro": rubro.value,
                "fulfillment_type": fulfillment_type.value, "status": "active"}).execute()
            data = res.data if res is not None and hasattr(res, "data") else None
            row = data[0] if data and isinstance(data, list) and len(data) > 0 else {}
            return self._cart({**row, "cart_items": []})
        return await asyncio.to_thread(insert)

    async def add_item(self, *, cart_id: UUID, menu_item_id: UUID, item_name: str, quantity: int,
                       selected_options: list[SelectedOptionSnapshot], unit_price_snapshot: Decimal, subtotal: Decimal) -> CartItemResult:
        def insert() -> CartItemResult:
            res = self._client.table("cart_items").insert({"cart_id": str(cart_id), "menu_item_id": str(menu_item_id),
                "item_name": item_name, "quantity": quantity, "selected_options": [option.model_dump(mode="json") for option in selected_options],
                "unit_price_snapshot": str(unit_price_snapshot), "subtotal": str(subtotal)}).execute()
            data = res.data if res is not None and hasattr(res, "data") else None
            row = data[0] if data and isinstance(data, list) and len(data) > 0 else {}
            return self._item(row)
        return await asyncio.to_thread(insert)

    async def update_item_quantity(self, *, cart_id: UUID, cart_item_id: UUID, quantity: int, subtotal: Decimal) -> CartItemResult | None:
        def update() -> CartItemResult | None:
            res = self._client.table("cart_items").update({"quantity": quantity, "subtotal": str(subtotal)}).eq("id", str(cart_item_id)).eq("cart_id", str(cart_id)).execute()
            data = res.data if res is not None and hasattr(res, "data") else None
            return self._item(data[0]) if data and isinstance(data, list) and len(data) > 0 else None
        return await asyncio.to_thread(update)

    async def remove_item(self, *, cart_id: UUID, cart_item_id: UUID) -> bool:
        def delete() -> bool:
            res = self._client.table("cart_items").delete().eq("id", str(cart_item_id)).eq("cart_id", str(cart_id)).execute()
            data = res.data if res is not None and hasattr(res, "data") else None
            return bool(data)
        return await asyncio.to_thread(delete)


    async def clear_cart(self, *, cart_id: UUID) -> None:
        await asyncio.to_thread(lambda: self._client.table("cart_items").delete().eq("cart_id", str(cart_id)).execute())

    async def update_cart_context(self, *, cart_id: UUID, rubro: Rubro, fulfillment_type: FulfillmentType) -> None:
        await asyncio.to_thread(lambda: self._client.table("carts").update(
            {"rubro": rubro.value, "fulfillment_type": fulfillment_type.value}
        ).eq("id", str(cart_id)).eq("status", "active").execute())

    async def checkout_cart(self, *, cart_id: UUID) -> None:
        await asyncio.to_thread(lambda: self._client.table("carts").update(
            {"status": "checked_out"}
        ).eq("id", str(cart_id)).eq("status", "active").execute())
