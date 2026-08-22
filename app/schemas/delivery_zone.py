from decimal import Decimal

from pydantic import BaseModel, ConfigDict


class DeliveryZoneResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    fee: Decimal | None = None
    fee_range_display: str | None = None
    requires_staff_quote: bool = False


class DeliveryZoneMatchResult(BaseModel):
    matched: bool
    ambiguous: bool = False
    outside_coverage: bool = False
    zone: DeliveryZoneResult | None = None
    candidates: list[DeliveryZoneResult] = []
    message: str
