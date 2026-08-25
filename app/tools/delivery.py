from typing import Any

from pydantic import BaseModel, Field


class ResolveDeliveryZoneInput(BaseModel):
    address_text: str = Field(min_length=1, max_length=250, description="Customer free-text address, zone name, or landmark.")


class DeliveryToolOperations:
    def __init__(self, service: Any, cart_service: Any = None, customer_id: Any = None) -> None:
        self._service = service
        self._cart_service = cart_service
        self._customer_id = customer_id

    async def resolve_delivery_zone(self, value: ResolveDeliveryZoneInput):
        res = await self._service.resolve_location(value.address_text)
        if not res.outside_coverage and self._cart_service and self._customer_id:
            try:
                cart = await self._cart_service.get_active_cart(customer_id=self._customer_id)
                if cart:
                    meta = dict(cart.metadata or {})
                    meta["delivery_address"] = value.address_text
                    if res.matched and res.zone:
                        meta["delivery_zone_name"] = res.zone.name
                        if res.zone.fee is not None:
                            meta["delivery_fee"] = str(res.zone.fee)
                    else:
                        meta.pop("delivery_fee", None)
                    await self._cart_service._cart_repository.update_cart_metadata(cart.id, meta)
            except Exception:  # noqa: BLE001, S110
                pass
        return res

