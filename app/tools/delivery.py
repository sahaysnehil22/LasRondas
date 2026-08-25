from typing import Any

from pydantic import BaseModel, Field
import structlog

logger = structlog.get_logger()


class ResolveDeliveryZoneInput(BaseModel):
    address_text: str = Field(min_length=1, max_length=250, description="Customer free-text address, zone name, or landmark.")


class DeliveryToolOperations:
    def __init__(self, service: Any, cart_service: Any = None, customer_id: Any = None,
                 settings: Any = None, sender: Any = None, sessions: Any = None) -> None:
        self._service = service
        self._cart_service = cart_service
        self._customer_id = customer_id
        self._settings = settings
        self._sender = sender
        self._sessions = sessions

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

                    # For unlisted Huamanga locations, alert staff on WhatsApp to quote delivery fee
                    recipient = self._settings.effective_staff_whatsapp_recipient if self._settings else None
                    if not res.matched and recipient and self._sender:
                        cust_phone = "Cliente"
                        if self._sessions:
                            cust = await self._sessions.get_customer(self._customer_id)
                            if cust:
                                cust_phone = cust.whatsapp_id or str(cust.id)
                        clean_phone = "".join(c for c in cust_phone if c.isdigit())
                        items_str = ", ".join(f"{item.quantity}x {item.item_name}" for item in cart.items) if cart.items else "Platos en carrito"
                        cust_display = (cust.display_name or cust_phone) if (self._sessions and cust) else cust_phone
                        staff_alert = (
                            f"🔔 *¡NUEVO PEDIDO RECIBIDO!* 🍽️\n\n"
                            f"👤 *Cliente:* {cust_display}\n"
                            f"📞 *Teléfono:* {cust_phone}\n"
                            f"📍 *Dirección:* {value.address_text}\n"
                            f"🛵 *Tipo:* DELIVERY\n"
                            f"🍲 *Platos:* {items_str}\n"
                            f"💰 *Subtotal:* S/ {cart.subtotal:.2f}\n\n"
                            f"💬 *Para asignar costo de envío al cliente, responde:* `TARIFA {clean_phone or '1'} 9.00`"
                        )
                        try:
                            sent = await self._sender.send_text(to=recipient, body=staff_alert)
                            logger.info("unlisted_address_staff_alert_sent", recipient=recipient, message_id=getattr(sent, "message_id", None))
                        except Exception:
                            logger.exception("unlisted_address_staff_alert_failed", recipient=recipient)

                        return type(res)(
                            matched=False,
                            requires_staff_quote=True,
                            message=(
                                f"Unlisted Huamanga address recorded ('{value.address_text}'). "
                                "An alert has been sent to restaurant staff via WhatsApp to quote the delivery fee. "
                                "Tell the customer warmly to wait briefly while staff confirms the exact delivery fee. "
                                "DO NOT ask the customer to confirm the order with 'Sí, confirmo' until staff responds with the fee."
                            ),
                        )
            except Exception:  # noqa: BLE001, S110
                pass
        return res

