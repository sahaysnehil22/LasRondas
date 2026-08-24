from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import ReservationStatus, Rubro


class ReservationResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    customer_id: UUID
    rubro: Rubro | None = None
    customer_name: str
    customer_phone: str
    reservation_date: str
    reservation_time: str
    reservation_at: datetime
    party_size: int = Field(gt=0)
    occasion: str | None = None
    special_requests: str | None = None
    notes: str | None = None
    preordered_food: list = Field(default_factory=list)
    status: ReservationStatus
    idempotency_key: str | None = None
    created_at: datetime
    updated_at: datetime
    confirmed_at: datetime | None = None
    cancelled_at: datetime | None = None
    rejected_at: datetime | None = None
    reviewed_by: str | None = None
    rejection_reason: str | None = None


class CreateReservationInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    customer_name: str | None = Field(default=None, max_length=120)

    customer_phone: str | None = Field(default=None, max_length=30)
    reservation_date: str = Field(min_length=8, max_length=10)
    reservation_time: str = Field(min_length=4, max_length=8)
    party_size: int = Field(gt=0, le=1000)
    occasion: str | None = Field(default=None, max_length=200)
    special_requests: str | None = Field(default=None, max_length=500)
    rubro: Rubro | None = None
    idempotency_key: str | None = Field(default=None, max_length=120)


class ReservationStatusInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reservation_id: UUID | None = None


class ReservationChangeInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reservation_id: UUID | None = None
    reservation_date: str | None = Field(default=None, max_length=10)
    reservation_time: str | None = Field(default=None, max_length=8)
    party_size: int | None = Field(default=None, gt=0, le=1000)
    occasion: str | None = Field(default=None, max_length=200)
    special_requests: str | None = Field(default=None, max_length=500)


class ReservationCancelInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reservation_id: UUID | None = None
    reason: str | None = Field(default=None, max_length=500)


class StaffReservationReviewInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    reservation_id: UUID
    reviewed_by: str = "staff"
    rejection_reason: str | None = Field(default=None, max_length=500)
