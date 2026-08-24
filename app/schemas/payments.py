from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import PaymentMethod, PaymentStatus


class PaymentResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    order_id: UUID
    customer_id: UUID
    payment_method: PaymentMethod
    amount: Decimal = Field(ge=0, decimal_places=2)
    currency: str = "PEN"
    status: PaymentStatus
    payment_reference: str | None = None
    proof_media_id: str | None = None
    proof_media_path: str | None = None
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    reviewed_by: str | None = None
    rejection_reason: str | None = None
    metadata: dict = Field(default_factory=dict)
    created_at: datetime
    updated_at: datetime


from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.text import normalize_text


class PaymentInstructionsInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    payment_method: PaymentMethod | None = None

    @field_validator("payment_method", mode="before")
    @classmethod
    def parse_payment_method(cls, value: object) -> object:
        if isinstance(value, str):
            val = normalize_text(value)
            if "efectiv" in val or "cash" in val:
                return PaymentMethod.CASH
            if "transfer" in val or "banc" in val:
                return PaymentMethod.BANK_TRANSFER
            if "yape" in val or "plin" in val:
                return PaymentMethod.YAPE
        return value


class PaymentInstructionsResult(BaseModel):
    payment_method: PaymentMethod
    available: bool
    instructions: str | None = None
    yape_number: str | None = None
    bank_transfer_details: str | None = None
    code: str | None = None
    message: str | None = None


class PaymentProofInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: UUID | None = None
    payment_method: PaymentMethod | None = None
    payment_reference: str | None = Field(default=None, max_length=200)

    @field_validator("payment_method", mode="before")
    @classmethod
    def parse_payment_method(cls, value: object) -> object:
        if isinstance(value, str):
            val = normalize_text(value)
            if "efectiv" in val or "cash" in val:
                return PaymentMethod.CASH
            if "transfer" in val or "banc" in val:
                return PaymentMethod.BANK_TRANSFER
            if "yape" in val or "plin" in val:
                return PaymentMethod.YAPE
        return value



class PaymentProofResult(BaseModel):
    payment_id: UUID
    order_id: UUID
    status: PaymentStatus
    proof_media_id: str | None = None
    proof_media_path: str | None = None
    message: str


class PaymentStatusInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    order_id: UUID | None = None


class CustomerPaymentStatusResult(BaseModel):
    order_id: UUID
    payment_id: UUID | None = None
    payment_method: PaymentMethod
    amount: Decimal
    currency: str = "PEN"
    status: PaymentStatus
    message: str
    submitted_at: datetime | None = None
    reviewed_at: datetime | None = None
    rejection_reason: str | None = None


class StaffReviewInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    payment_id: UUID
    reviewed_by: str = "staff"
    rejection_reason: str | None = Field(default=None, max_length=500)
