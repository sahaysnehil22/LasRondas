from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel

from app.models.domain import Rubro


class MenuCategoryResult(BaseModel):
    id: UUID | None = None
    rubro: Rubro
    slug: str
    name: str
    display_order: int
    active: bool = True


class MenuOptionResult(BaseModel):
    id: UUID
    name: str
    price_delta: Decimal


class MenuOptionGroupResult(BaseModel):
    id: UUID
    name: str
    required: bool
    selection_min: int
    selection_max: int | None
    options: list[MenuOptionResult]


class MenuItemResult(BaseModel):
    id: UUID
    rubro: Rubro
    category: MenuCategoryResult
    name: str
    description: str | None = None
    dine_in_price: Decimal
    pickup_price: Decimal
    delivery_price: Decimal | None = None
    active: bool
    available: bool
    orderable: bool


class AvailabilityResult(BaseModel):
    item_id: UUID
    exists: bool
    active: bool
    available: bool
    orderable: bool
