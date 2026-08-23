from datetime import datetime
from decimal import Decimal
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.models.domain import FulfillmentType, OrderStatus, PaymentMethod, PaymentStatus, Rubro
from app.schemas.cart import SelectedOptionSnapshot


class CheckoutRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    customer_name: str | None = Field(default=None, max_length=120)
    customer_phone: str | None = Field(default=None, max_length=30)
    fulfillment_type: FulfillmentType = FulfillmentType.PICKUP
    payment_method: PaymentMethod = PaymentMethod.YAPE
    delivery_address: str | None = Field(default=None, max_length=300)
    delivery_reference: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=500)
    idempotency_key: str = Field(default_factory=lambda: f"chk_{uuid4().hex[:12]}", max_length=120)


    @field_validator("fulfillment_type")
    @classmethod
    def checkout_fulfillment(cls, value: FulfillmentType) -> FulfillmentType:
        if value is FulfillmentType.DINE_IN:
            raise ValueError("Dine-in is not a WhatsApp checkout fulfillment type.")
        return value


class CreateOrderInput(CheckoutRequest):
    confirmed: bool = False


class OrderItemResult(BaseModel):
    menu_item_id: UUID
    item_name: str
    quantity: int
    selected_options: list[SelectedOptionSnapshot]
    unit_price: Decimal
    subtotal: Decimal


class OrderResult(BaseModel):
    id: UUID
    customer_id: UUID
    cart_id: UUID
    rubro: Rubro
    fulfillment_type: FulfillmentType
    payment_method: PaymentMethod = PaymentMethod.YAPE
    payment_status: PaymentStatus = PaymentStatus.PENDING_PAYMENT
    status: OrderStatus
    customer_name: str
    customer_phone: str
    delivery_address: str | None = None
    delivery_reference: str | None = None
    notes: str | None = None
    items: list[OrderItemResult]
    subtotal: Decimal
    delivery_fee: Decimal | None = None
    total: Decimal
    idempotency_key: str
    confirmed_at: datetime
    modification_deadline: datetime
    cancellation_deadline: datetime



class OrderStatusInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: UUID | None = None


class OrderCancellationInput(OrderStatusInput):
    pass


class OrderModificationInput(OrderStatusInput):
    request: str = Field(min_length=1, max_length=500)
