from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class OrderReportRow(BaseModel):
    order_id: UUID
    created_at: datetime
    customer_name: str
    customer_phone: str
    rubro: str
    items_summary: str
    fulfillment_type: str
    payment_method: str | None = None
    payment_status: str
    total: Decimal = Field(ge=0, decimal_places=2)
    delivery_address: str | None = None
    delivery_reference: str | None = None
    order_status: str


class ReservationReportRow(BaseModel):
    reservation_id: UUID
    customer_name: str
    customer_phone: str
    rubro: str
    reservation_date: str
    reservation_time: str
    party_size: int = Field(ge=1)
    occasion: str | None = None
    status: str
    notes: str | None = None


class ReportingSyncLogResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    entity_type: str
    entity_id: UUID
    status: str = "pending"
    attempt_count: int = 0
    error_message: str | None = None
    last_attempt_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
