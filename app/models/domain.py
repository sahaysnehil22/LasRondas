from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Rubro(StrEnum):
    CEVICHERIA = "cevicheria"
    CARNES = "carnes"


class FulfillmentType(StrEnum):
    DINE_IN = "dine_in"
    DELIVERY = "delivery"
    PICKUP = "pickup"


class PaymentMethod(StrEnum):
    YAPE = "yape"
    BANK_TRANSFER = "bank_transfer"
    CASH = "cash"


class PaymentStatus(StrEnum):
    NOT_REQUIRED = "not_required"
    PENDING_PAYMENT = "pending_payment"
    PROOF_SUBMITTED = "proof_submitted"
    PENDING_STAFF_APPROVAL = "pending_staff_approval"
    UNDER_REVIEW = "pending_staff_approval"
    APPROVED = "approved"
    REJECTED = "rejected"


class ReservationStatus(StrEnum):
    REQUESTED = "requested"
    UNDER_REVIEW = "under_review"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    COMPLETED = "completed"


class EscalationStatus(StrEnum):
    OPEN = "open"
    ACKNOWLEDGED = "acknowledged"
    RESOLVED = "resolved"
    CANCELLED = "cancelled"






class OrderStatus(StrEnum):
    DRAFT = "draft"
    AWAITING_CUSTOMER_CONFIRMATION = "awaiting_customer_confirmation"
    PENDING_PAYMENT = "pending_payment"
    PAYMENT_PROOF_SUBMITTED = "payment_proof_submitted"
    PENDING_STAFF_APPROVAL = "pending_staff_approval"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    READY_FOR_DELIVERY = "ready_for_delivery"
    READY_FOR_PICKUP = "ready_for_pickup"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    PICKED_UP = "picked_up"
    FEEDBACK_PENDING = "feedback_pending"
    COMPLETED = "completed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class MenuItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID | None = None
    rubro: Rubro
    category_slug: str
    name: str
    description: str | None = None
    dine_in_price: Decimal = Field(ge=0, decimal_places=2)
    pickup_price: Decimal = Field(ge=0, decimal_places=2)
    delivery_price: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    available: bool = True
    active: bool = True
    metadata: dict = Field(default_factory=dict)


class PriceQuote(BaseModel):
    item_name: str
    fulfillment_type: FulfillmentType
    unit_price: Decimal = Field(ge=0, decimal_places=2)
    quantity: int = Field(ge=1)
    subtotal: Decimal = Field(ge=0, decimal_places=2)


class Customer(BaseModel):
    id: UUID | None = None
    whatsapp_id: str
    display_name: str | None = None
    phone_number: str | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
