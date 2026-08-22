from uuid import UUID

from app.schemas.cart import (
    CartAddItemInput,
    CartCreateInput,
    CartFulfillmentInput,
    CartItemMutationInput,
    CartQuantityInput,
)
from app.services.cart import CartService


class CartToolOperations:
    """Customer-scoped adapters for the explicitly approved Phase 5A tools."""

    def __init__(self, service: CartService, customer_id: UUID) -> None:
        self._service = service
        self._customer_id = customer_id

    async def get_cart(self, _: CartFulfillmentInput):
        cart = await self._service.get_active_cart(customer_id=self._customer_id)
        return cart if cart is not None else {"items": [], "subtotal": "0.00", "total": "0.00"}

    async def create_or_get_cart(self, value: CartCreateInput):
        return await self._service.create_or_get_cart(customer_id=self._customer_id,
                                                      fulfillment_type=value.fulfillment_type)

    async def add_to_cart(self, value: CartAddItemInput):
        return await self._service.add_item(customer_id=self._customer_id, request=value)

    async def update_cart_item(self, value: CartQuantityInput):
        return await self._service.update_item_quantity(customer_id=self._customer_id,
                                                        cart_item_id=value.cart_item_id, quantity=value.quantity)

    async def remove_from_cart(self, value: CartItemMutationInput):
        return await self._service.remove_item(customer_id=self._customer_id, cart_item_id=value.cart_item_id)

    async def clear_cart(self, _: CartFulfillmentInput):
        return await self._service.clear_cart(customer_id=self._customer_id)

    async def calculate_cart_total(self, _: CartFulfillmentInput):
        cart = await self._service.get_active_cart(customer_id=self._customer_id)
        return cart if cart is not None else {"subtotal": "0.00", "total": "0.00", "delivery_fee": None}
