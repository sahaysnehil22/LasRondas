from datetime import datetime
from enum import StrEnum
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class FeedbackStatus(StrEnum):
    PENDING = "pending"
    REQUESTED = "requested"
    SUBMITTED = "submitted"
    EXPIRED = "expired"
    CANCELLED = "cancelled"


class FeedbackResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    customer_id: UUID
    rating: int | None = Field(default=None, ge=1, le=5)
    comment: str | None = None
    status: FeedbackStatus = FeedbackStatus.PENDING
    requested_at: datetime | None = None
    submitted_at: datetime | None = None
    escalation_id: UUID | None = None
    idempotency_key: str | None = None
    customer_phone: str | None = None
    scheduled_for: datetime | None = None
    created_at: datetime
    updated_at: datetime


class SubmitFeedbackInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    rating: int = Field(ge=1, le=5)
    comment: str | None = Field(default=None, max_length=1000)


class FeedbackHandlingResult(BaseModel):
    handled: bool
    reply_text: str | None = None
    feedback: FeedbackResult | None = None
