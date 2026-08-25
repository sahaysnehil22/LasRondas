from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field


class DeliveryZone(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    normalized_name: str
    aliases: list[str] = Field(default_factory=list)
    fee: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    fee_range_display: str | None = None
    requires_staff_quote: bool = False
    nivel: int | None = None
    ambito: str | None = "urbano"
    grupo_ambiguo: str | None = None
    requiere_precision: bool = False
    apto_cotizacion_auto: bool = True
    lat: float | None = None
    lng: float | None = None
    distance_km: float | None = None

