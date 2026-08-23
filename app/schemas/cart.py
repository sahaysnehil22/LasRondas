from datetime import datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import FulfillmentType, Rubro


class SelectedOptionSnapshot(BaseModel):
    id: UUID
    name: str
    price_delta: Decimal = Field(ge=0, decimal_places=2)


class CartItemResult(BaseModel):
    id: UUID
    menu_item_id: UUID
    item_name: str
    quantity: int = Field(ge=1)
    selected_options: list[SelectedOptionSnapshot] = Field(default_factory=list)
    unit_price_snapshot: Decimal = Field(ge=0, decimal_places=2)
    subtotal: Decimal = Field(ge=0, decimal_places=2)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CartResult(BaseModel):
    id: UUID
    customer_id: UUID
    rubro: Rubro
    fulfillment_type: FulfillmentType
    status: Literal["active", "checked_out", "abandoned"] = "active"
    items: list[CartItemResult] = Field(default_factory=list)
    subtotal: Decimal = Field(default=Decimal("0.00"), ge=0, decimal_places=2)
    delivery_fee: Decimal | None = None
    total: Decimal = Field(default=Decimal("0.00"), ge=0, decimal_places=2)
    delivery_pricing_pending: bool = False
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CartAddItemInput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    menu_item_id: UUID | None = Field(default=None, description="UUID of the menu item to add.")
    item_name: str | None = Field(default=None, description="Name of the menu item to add (e.g. Titanic Cevichero).")
    quantity: int = Field(default=1, ge=1)
    selected_option_ids: list[UUID] = Field(default_factory=list)
    fulfillment_type: FulfillmentType = FulfillmentType.PICKUP



class CartQuantityInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    cart_item_id: UUID
    quantity: int = Field(ge=1)


class CartFulfillmentInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    fulfillment_type: FulfillmentType = FulfillmentType.PICKUP


class CartItemMutationInput(BaseModel):
    model_config = ConfigDict(extra="ignore")


    cart_item_id: UUID


class CartCreateInput(CartFulfillmentInput):
    pass
