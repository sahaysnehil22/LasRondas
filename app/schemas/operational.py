from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import EscalationStatus, Rubro


class OperationalStatusResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    busy_mode: bool = False
    estimated_delay_minutes: int = 60
    message: str
    updated_at: datetime
    updated_by: str | None = None


class OperationalStatusInput(BaseModel):
    model_config = ConfigDict(extra="ignore")



class StaffAssistanceInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    reason: str = Field(min_length=1, max_length=500)
    order_id: UUID | None = None
    reservation_id: UUID | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)


class StaffAssistanceResult(BaseModel):
    escalation_id: UUID
    status: EscalationStatus
    message: str
    notification_sent: bool = False


class EscalationResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID | None = None
    order_id: UUID | None = None
    reservation_id: UUID | None = None
    reason: str
    details: dict = Field(default_factory=dict)
    status: EscalationStatus
    assigned_to: str | None = None
    idempotency_key: str | None = None
    created_at: datetime
    updated_at: datetime
    resolved_at: datetime | None = None


class StaffItemAvailabilityInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    item_id: UUID
    available: bool


class StaffBusyModeInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    busy_mode: bool
    estimated_delay_minutes: int = Field(default=60, ge=0)
    updated_by: str = "staff"


class PromotionResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    rubro: Rubro | None = None
    description: str | None = None
    active: bool = True
    starts_at: datetime
    ends_at: datetime
