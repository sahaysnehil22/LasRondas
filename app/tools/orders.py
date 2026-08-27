from decimal import Decimal
from uuid import UUID

from app.models.domain import FulfillmentType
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
        try:
            res = await self._service.create_order(customer_id=self._customer_id, request=value)
            if hasattr(res, "fulfillment_type") and res.fulfillment_type == FulfillmentType.DELIVERY and res.delivery_fee == Decimal("0.00"):
                data = res.model_dump(mode="json")
                data["delivery_fee_status"] = "pending_staff_quote"
                data["delivery_fee_note"] = (
                    "ATENCIÓN: La tarifa de envío para esta dirección está PENDIENTE de cotización por el personal del restaurante. "
                    "NUNCA muestres 'Tarifa de delivery: S/ 0.00' al cliente. "
                    "Explícale al cliente que su pedido ha sido registrado con éxito y que el personal le notificará el costo de envío exacto y datos de pago por este chat en breve."
                )
                return data
            return res
        except Exception as exc:  # noqa: BLE001
            err_str = str(exc).lower()
            if "empty" in err_str:
                return {
                    "status": "empty_cart",
                    "message": "El carrito está vacío. Por favor elige y agrega platos del menú antes de confirmar tu pedido.",
                }
            if "fee" in err_str or "delivery" in err_str or "zone" in err_str or "unresolved" in err_str:
                return {
                    "status": "pending_staff_quote",
                    "message": (
                        "Su dirección está registrada correctamente, pero la tarifa de envío aún está pendiente "
                        "de cotización por el personal del restaurante. Por favor aguarde un momento mientras el personal "
                        "asigna la tarifa de envío por este chat. ¡Te avisaremos en breve!"
                    ),
                }
            raise

    async def get_order_status(self, value: OrderStatusInput):
        return await self._service.get_order_status(customer_id=self._customer_id, order_id=value.order_id)

    async def request_order_modification(self, value: OrderModificationInput):
        return await self._service.request_modification(customer_id=self._customer_id, order_id=value.order_id, request=value.request)

    async def request_order_cancellation(self, value: OrderCancellationInput):
        return await self._service.request_cancellation(customer_id=self._customer_id, order_id=value.order_id)
