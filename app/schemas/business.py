from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel

from app.models.domain import Rubro


class RubroBusinessStatus(BaseModel):
    rubro: Rubro
    is_open: bool
    next_opening_at: datetime | None = None
    next_closing_at: datetime | None = None


class BusinessStatus(BaseModel):
    current_time: datetime
    timezone: str
    cevicheria: RubroBusinessStatus
    carnes: RubroBusinessStatus
    is_overlap: bool


class RubroResolutionReason(StrEnum):
    MENU_MATCH = "menu_match"
    ONLY_OPEN_RUBRO = "only_open_rubro"
    EXPLICIT_SELECTION = "explicit_selection"
    AMBIGUOUS_OVERLAP = "ambiguous_overlap"
    ACTIVE_CART_LOCKED = "active_cart_locked"
    NO_CLEAR_MATCH = "no_clear_match"


class RubroResolution(BaseModel):
    rubro: Rubro | None = None
    requires_customer_choice: bool = False
    requires_explicit_confirmation: bool = False
    reason: RubroResolutionReason
    candidate_rubros: list[Rubro] = []
