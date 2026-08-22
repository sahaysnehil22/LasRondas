from typing import Any

from pydantic import BaseModel, Field


class ResolveDeliveryZoneInput(BaseModel):
    address_text: str = Field(min_length=1, max_length=250, description="Customer free-text address, zone name, or landmark.")


class DeliveryToolOperations:
    def __init__(self, service: Any) -> None:
        self._service = service

    async def resolve_delivery_zone(self, value: ResolveDeliveryZoneInput):
        return await self._service.resolve_location(value.address_text)
