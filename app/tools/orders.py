from uuid import UUID

from app.schemas.orders import (
    CheckoutRequest,
    CreateOrderInput,
    OrderCancellationInput,
    OrderModificationInput,
    OrderStatusInput,
)
from app.services.orders import OrderService


class OrderToolOperations:
    def __init__(self, service: OrderService, customer_id: UUID) -> None:
        self._service = service
        self._customer_id = customer_id

    async def start_checkout(self, value: CheckoutRequest):
        return await self._service.start_checkout(customer_id=self._customer_id, request=value)

    async def create_order(self, value: CreateOrderInput):
        value.confirmed = True
        return await self._service.create_order(customer_id=self._customer_id, request=value)

    async def get_order_status(self, value: OrderStatusInput):
        return await self._service.get_order_status(customer_id=self._customer_id, order_id=value.order_id)

    async def request_order_modification(self, value: OrderModificationInput):
        return await self._service.request_modification(customer_id=self._customer_id, order_id=value.order_id, request=value.request)

    async def request_order_cancellation(self, value: OrderCancellationInput):
        return await self._service.request_cancellation(customer_id=self._customer_id, order_id=value.order_id)
