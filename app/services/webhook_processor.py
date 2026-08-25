from collections.abc import Mapping
from typing import Any

import structlog

from app.models.domain import FulfillmentType, OrderStatus, PaymentMethod, PaymentStatus
from app.models.whatsapp import NormalizedWebhookEvent
from app.repositories.whatsapp import CustomerSessionRepository, WebhookEventRepository
from app.schemas.orders import CreateOrderInput
from app.services.conversation import ConversationOrchestrator
from app.services.payments import PaymentError, PaymentService
from app.services.whatsapp import WhatsAppMessageSender

logger = structlog.get_logger(__name__)


class WebhookProcessor:
    def __init__(
        self, events: WebhookEventRepository, customers: CustomerSessionRepository,
        conversation: ConversationOrchestrator | None = None, sender: WhatsAppMessageSender | None = None,
        payment_service: PaymentService | None = None,
        feedback_service: Any = None,
        operational_service: Any = None,
        reservation_service: Any = None,
        settings: Any = None,
        order_service: Any = None,
    ) -> None:
        self._events = events
        self._customers = customers
        self._conversation = conversation
        self._sender = sender
        self._payment_service = payment_service
        self._feedback_service = feedback_service
        self._operational_service = operational_service
        self._reservation_service = reservation_service
        self._settings = settings
        self._order_service = order_service

    async def process(self, event: NormalizedWebhookEvent) -> bool:
        """Claims the provider event before any durable customer/session mutation."""
        payload: Mapping[str, object] = event.model_dump(mode="json")
        claimed = await self._events.claim_event(
            provider=event.provider, event_id=event.event_id, payload=payload
        )
        if not claimed:
            return False
        try:
            if event.incoming_message:
                incoming = event.incoming_message
                
                # Check for administrative staff WhatsApp commands
                if incoming.text and self._settings and self._settings.effective_staff_whatsapp_recipient:
                    clean_in = "".join(c for c in incoming.whatsapp_id if c.isdigit())
                    clean_staff = "".join(c for c in self._settings.effective_staff_whatsapp_recipient if c.isdigit())
                    if clean_in and clean_staff and clean_in == clean_staff:
                        cmd = incoming.text.strip().upper()
                        if ("MODO OCUPADO" in cmd or "BUSY ON" in cmd) and self._operational_service:
                            await self._operational_service.enable_busy_mode()
                            if self._sender:
                                await self._sender.send_text(to=incoming.whatsapp_id, body="✅ *MODO OCUPADO ACTIVADO*. Se informará demoras a los clientes.")
                            await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                            return True
                        if ("MODO NORMAL" in cmd or "BUSY OFF" in cmd) and self._operational_service:
                            await self._operational_service.disable_busy_mode()
                            if self._sender:
                                await self._sender.send_text(to=incoming.whatsapp_id, body="✅ *MODO NORMAL ACTIVADO*. El restaurante opera con normalidad.")
                            await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                            return True

                        # Handle TARIFA <ORDER_REF_OR_PHONE> <FEE> command from staff
                        if "TARIFA" in cmd:
                            import re
                            from decimal import Decimal
                            match = re.search(r"TARIFA\s+#?(\+?\d+|[a-fA-F0-9]{4,36})\s+([\d\.]+)", cmd, re.IGNORECASE)
                            if match:
                                order_ref_input = match.group(1)
                                fee = Decimal(match.group(2))
                                order = await self._order_service.get_order_by_ref(order_ref_input) if self._order_service else None
                                if order and self._order_service:
                                    updated = await self._order_service.update_delivery_fee(order_id=order.id, delivery_fee=fee)
                                    total_str = f"{updated.total:.2f}"
                                    fee_str = f"{fee:.2f}"
                                    display_id = f"#{str(order.id)[:8].upper()}"

                                    # Resolve exact customer WhatsApp recipient ID
                                    customer = await self._customers.get_customer(order.customer_id) if self._customers else None
                                    cust_target = (customer.whatsapp_id if customer and customer.whatsapp_id else None) or order.customer_phone or str(order.customer_id)

                                    # Format payment instructions based on selected payment method
                                    payment_method_str = str(getattr(order, "payment_method", "") or "").lower()
                                    if "bank" in payment_method_str or "transfer" in payment_method_str:
                                        bank_info = self._settings.bank_transfer_details if (self._settings and getattr(self._settings, "bank_transfer_details", None)) else "Interbank / BCP / Banco de la Nación"
                                        payment_instructions = (
                                            f"🏛️ *Datos para Transferencia Bancaria:*\n"
                                            f"{bank_info}\n\n"
                                            f"Por favor envía por aquí una foto o captura de pantalla de tu comprobante de pago 📸"
                                        )
                                    elif "cash" in payment_method_str or "efectivo" in payment_method_str:
                                        payment_instructions = (
                                            f"💵 *Pago en Efectivo contra entrega.*\n"
                                            f"¡Tu pedido ya está confirmado y en preparación! 🛵✨"
                                        )
                                    else:  # Yape default
                                        payment_instructions = (
                                            f"📲 *Datos de Pago Yape:*\n"
                                            f"• Número: *912057138*\n"
                                            f"• Titular: *Las Rondas Restaurant*\n\n"
                                            f"Por favor envía por aquí una foto o captura de pantalla de tu comprobante de pago 📸"
                                        )

                                    if self._sender:
                                        msg = (
                                            f"🛵 *TARIFA DE ENVÍO CONFIRMADA PARA SU PEDIDO {display_id}*\n\n"
                                            f"• Subtotal: S/ {updated.subtotal:.2f}\n"
                                            f"• Tarifa de envío: S/ {fee_str}\n"
                                            f"• *Total a pagar: S/ {total_str}*\n\n"
                                            f"{payment_instructions}"
                                        )
                                        await self._sender.send_text(to=cust_target, body=msg)
                                        await self._sender.send_text(
                                            to=incoming.whatsapp_id,
                                            body=f"✅ *TARIFA ASIGNADA*: Se asignó S/ {fee_str} al Pedido {display_id} (Total: S/ {total_str}). Las instrucciones de pago se enviaron al cliente."
                                        )
                                else:
                                    # Check if order_ref_input is a customer phone number/ID with an active cart
                                    clean_phone = "".join(c for c in order_ref_input if c.isdigit())
                                    customer = None
                                    if self._customers:
                                        if clean_phone:
                                            customer = await self._customers.get_by_phone(clean_phone)
                                        if not customer:
                                            try:
                                                customer = await self._customers.get_customer(order_ref_input)
                                            except Exception:
                                                customer = None

                                    cart = None
                                    if customer and self._cart_service:
                                        cart = await self._cart_service.get_active_cart(customer_id=customer.id)

                                    if cart and self._cart_service:
                                        meta = dict(cart.metadata or {})
                                        meta["delivery_fee"] = str(fee)
                                        await self._cart_service._cart_repository.update_cart_metadata(cart.id, meta)
                                        fee_str = f"{fee:.2f}"
                                        total = cart.subtotal + fee
                                        total_str = f"{total:.2f}"
                                        addr = meta.get("delivery_address", "Huamanga")
                                        cust_whatsapp = customer.whatsapp_id or str(customer.id)
                                        if self._sender:
                                            cust_msg = (
                                                f"🛵 *¡EL PERSONAL HA CONFIRMADO TU TARIFA DE ENVÍO!* 🍽️✨\n\n"
                                                f"📋 *Resumen de tu pedido:*\n"
                                                f"• *Dirección*: {addr}\n"
                                                f"• 🛵 *Costo de envío*: S/ {fee_str}\n"
                                                f"• *Subtotal*: S/ {cart.subtotal:.2f}\n"
                                                f"• 💰 *Total a pagar*: S/ {total_str}\n\n"
                                                f"¿Deseas confirmar tu pedido? Por favor responde con ***Sí, confirmo*** para registrarlo. 🍽️✨"
                                            )
                                            await self._sender.send_text(to=cust_whatsapp, body=cust_msg)
                                            await self._sender.send_text(
                                                to=incoming.whatsapp_id,
                                                body=f"✅ *TARIFA DE ENVÍO S/ {fee_str} ASIGNADA* al cliente {clean_phone or cust_whatsapp}. Se notificó al cliente para confirmar su pedido."
                                            )
                                    elif self._sender:
                                        await self._sender.send_text(
                                            to=incoming.whatsapp_id,
                                            body=f"⚠️ *NO ENCONTRADO*: No se encontró ningún pedido o carrito activo para {order_ref_input}."
                                        )
                                await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                                return True

                        if "APRUEBO" in cmd or "APROBAR" in cmd:
                            import re
                            match = re.search(r"(?:APRUEBO|APROBAR)\s+#?([a-fA-F0-9]{4,36}|\d+)", cmd, re.IGNORECASE)
                            order = None
                            if match and self._order_service:
                                order = await self._order_service.get_order_by_ref(match.group(1))
                            if not order and self._payment_service and self._order_service:
                                pending_payments = await self._payment_service._payments.list_pending_reviews()
                                if pending_payments:
                                    latest_payment = pending_payments[0]
                                    order = await self._order_service._orders.get_by_id(order_id=latest_payment.order_id)

                            if order and self._order_service:
                                await self._order_service.update_payment_status(order_id=order.id, payment_status=PaymentStatus.APPROVED)
                                await self._order_service.update_status(order_id=order.id, status=OrderStatus.CONFIRMED)

                                display_id = f"#{str(order.id)[:8].upper()}"
                                if self._sender:
                                    cust = await self._customers.get_customer(order.customer_id)
                                    cust_whatsapp_id = cust.whatsapp_id if (cust and cust.whatsapp_id) else (order.customer_phone or str(order.customer_id))
                                    cust_msg = (
                                        f"🎉 *¡TU PAGO HA SIDO VERIFICADO Y APROBADO!* Pedido {display_id} 🍽️✨\n\n"
                                        "Tu pedido ya se encuentra oficialmente confirmado y en preparación en nuestra cocina. ¡Muchas gracias por tu compra!"
                                    )
                                    await self._sender.send_text(to=cust_whatsapp_id, body=cust_msg)
                                    await self._sender.send_text(
                                        to=incoming.whatsapp_id,
                                        body=f"✅ *COMPROBANTE APROBADO PARA PEDIDO {display_id}*. Se notificó al cliente y el pedido se envió a cocina."
                                    )
                            elif self._sender:
                                await self._sender.send_text(
                                    to=incoming.whatsapp_id,
                                    body="ℹ️ *ESPECIFICA EL PEDIDO*: Para aprobar un pago envía: *APRUEBO <Código_Pedido>* (Ej: APRUEBO ea26cd90)"
                                )
                            await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                            return True

                        if "RECHAZO" in cmd or "RECHAZAR" in cmd:
                            import re
                            match = re.search(r"(?:RECHAZO|RECHAZAR)\s+#?([a-fA-F0-9]{4,36}|\d+)", cmd, re.IGNORECASE)
                            order = None
                            if match and self._order_service:
                                order = await self._order_service.get_order_by_ref(match.group(1))
                            if not order and self._payment_service and self._order_service:
                                pending_payments = await self._payment_service._payments.list_pending_reviews()
                                if pending_payments:
                                    latest_payment = pending_payments[0]
                                    order = await self._order_service._orders.get_by_id(order_id=latest_payment.order_id)

                            if order:
                                if self._order_service:
                                    await self._order_service.update_payment_status(order_id=order.id, payment_status=PaymentStatus.REJECTED)
                                display_id = f"#{str(order.id)[:8].upper()}"
                                if self._sender:
                                    cust = await self._customers.get_customer(order.customer_id)
                                    cust_whatsapp_id = cust.whatsapp_id if (cust and cust.whatsapp_id) else (order.customer_phone or str(order.customer_id))
                                    cust_msg = (
                                        f"⚠️ *NO PUDIMOS VERIFICAR TU COMPROBANTE DE PAGO* Pedido {display_id}\n\n"
                                        "Por favor reenvía una foto o captura clara de tu comprobante de Yape por aquí para poder procesar tu pedido. 📲"
                                    )
                                    await self._sender.send_text(to=cust_whatsapp_id, body=cust_msg)
                                    await self._sender.send_text(
                                        to=incoming.whatsapp_id,
                                        body=f"❌ *COMPROBANTE RECHAZADO PARA PEDIDO {display_id}*. Se notificó al cliente para reenviar el comprobante."
                                    )

                            elif self._sender:
                                await self._sender.send_text(
                                    to=incoming.whatsapp_id,
                                    body="ℹ️ *ESPECIFICA EL PEDIDO*: Para rechazar un comprobante envía: *RECHAZO <Código_Pedido>* (Ej: RECHAZO ea26cd90)"
                                )
                            await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                            return True

                        if any(kw in cmd for kw in ("ENTREGADO", "ENTREGAR", "DESPACHADO", "DESPACHAR", "RECOGIDO")):
                            import re
                            match = re.search(r"(?:ENTREGADO|ENTREGAR|DESPACHADO|DESPACHAR|RECOGIDO)\s+#?([a-fA-F0-9]{4,36}|\d+)", cmd, re.IGNORECASE)
                            order = None
                            if match and self._order_service:
                                order = await self._order_service.get_order_by_ref(match.group(1))

                            if order and self._order_service:
                                await self._order_service.update_status(order_id=order.id, status=OrderStatus.DELIVERED)
                                display_id = f"#{str(order.id)[:8].upper()}"
                                if self._sender:
                                    cust = await self._customers.get_customer(order.customer_id)
                                    cust_whatsapp_id = cust.whatsapp_id if (cust and cust.whatsapp_id) else (order.customer_phone or str(order.customer_id))
                                    review_msg = (
                                        f"🎉 *¡TU PEDIDO {display_id} HA SIDO ENTREGADO!* 🍽️✨\n\n"
                                        "Esperamos que disfrutes al máximo tu comida en Las Rondas. 😊\n\n"
                                        "🌟 *¿Qué tal estuvo tu experiencia?*\n"
                                        "Nos encantaría conocer tu opinión o sugerencias para seguir brindándote el mejor servicio. ¡Por favor déjanos tu comentario o valoración por aquí! 💛"
                                    )
                                    await self._sender.send_text(to=cust_whatsapp_id, body=review_msg)
                                    await self._sender.send_text(
                                        to=incoming.whatsapp_id,
                                        body=f"✅ *PEDIDO {display_id} MARCADO COMO ENTREGADO*. Se notificó al cliente y se solicitó su opinión."
                                    )
                            elif self._sender:
                                await self._sender.send_text(
                                    to=incoming.whatsapp_id,
                                    body="ℹ️ *ESPECIFICA EL PEDIDO*: Para marcar un pedido entregado envía: *ENTREGADO <Código_Pedido>* (Ej: ENTREGADO ea26cd90)"
                                )
                            await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                            return True

                        # Default staff panel guide for any other staff message (NEVER customer greetings)
                        if self._sender:
                            menu_msg = (
                                "ℹ️ *Panel de Control Personal Las Rondas*\n\n"
                                "Comandos disponibles:\n"
                                "• *TARIFA <Código_Pedido> <monto>* (Ej: TARIFA ea26cd90 9.00)\n"
                                "• *APRUEBO <Código_Pedido>* (Ej: APRUEBO ea26cd90)\n"
                                "• *RECHAZO <Código_Pedido>* (Ej: RECHAZO ea26cd90)\n"
                                "• *ENTREGADO <Código_Pedido>* (Ej: ENTREGADO ea26cd90)\n"
                                "• *MODO OCUPADO* / *MODO NORMAL*"
                            )
                            await self._sender.send_text(to=incoming.whatsapp_id, body=menu_msg)
                        await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
                        return True


                customer = await self._customers.upsert_customer(
                    whatsapp_id=incoming.whatsapp_id,
                    customer_name=incoming.customer_name,
                    metadata={"last_message_type": incoming.message_type.value},
                )
                if customer.id is None:
                    raise RuntimeError("Customer repository returned a customer without an ID.")
                session = await self._customers.get_or_create_session(customer_id=customer.id)
                session = await self._customers.update_session(
                    customer_id=customer.id,
                    changes={"last_message_at": incoming.occurred_at.isoformat()},
                )

                if incoming.message_type.value == "text":
                    # Check active feedback context before passing to Groq conversation
                    handled_feedback = False
                    if self._feedback_service and incoming.text:
                        fb_res = await self._feedback_service.process_incoming_feedback(
                            customer_id=customer.id, text=incoming.text
                        )
                        if fb_res.handled and fb_res.reply_text:
                            handled_feedback = True
                            if self._sender:
                                try:
                                    sent = await self._sender.send_text(to=incoming.whatsapp_id, body=fb_res.reply_text)
                                    logger.info("whatsapp_feedback_outbound_sent", event_id=incoming.event_id, message_id=sent.message_id)
                                except Exception:
                                    logger.exception("whatsapp_feedback_outbound_failed", event_id=incoming.event_id)

                    if not handled_feedback and self._conversation and self._sender:
                        reply = await self._conversation.respond(incoming=incoming, customer=customer, session=session)
                        if reply and reply.strip():
                            try:
                                sent = await self._sender.send_text(to=incoming.whatsapp_id, body=reply)
                                logger.info("whatsapp_outbound_sent", event_id=incoming.event_id, message_id=sent.message_id)
                            except Exception:
                                logger.exception("whatsapp_outbound_failed", event_id=incoming.event_id)


                elif self._payment_service and incoming.message_type.value in {"image", "document"} and incoming.media:
                    # If image message contains text caption (e.g. "Sí, confirmo"), pass text through conversation first so order is created
                    if incoming.text and incoming.text.strip() and self._conversation:
                        try:
                            conv_reply = await self._conversation.respond(incoming=incoming, customer=customer, session=session)
                            if conv_reply and conv_reply.strip() and self._sender:
                                await self._sender.send_text(to=incoming.whatsapp_id, body=conv_reply)
                        except Exception as exc:  # noqa: BLE001
                            logger.debug("caption_conversation_bypass", error=str(exc))

                    try:
                        proof_res = await self._payment_service.submit_payment_proof(
                            customer_id=customer.id,
                            proof_media_id=incoming.media.media_id,
                            proof_media_path=f"whatsapp_media/{incoming.media.media_id}",
                        )
                        reply = proof_res.message
                    except PaymentError as exc:
                        if exc.code in {"no_order", "no_eligible_order"} and self._order_service:

                            # Auto-create order from active cart if user sent image directly without typing "Sí, confirmo"
                            try:
                                create_req = CreateOrderInput(
                                    fulfillment_type=FulfillmentType.DELIVERY,
                                    payment_method=PaymentMethod.YAPE,
                                    customer_name=customer.customer_name or "Cliente",
                                    customer_phone=incoming.whatsapp_id,
                                    idempotency_key=f"auto_img_{customer.id.hex[:8]}",
                                    confirmed=True,
                                )
                                await self._order_service.create_order(customer_id=customer.id, request=create_req)
                                proof_res = await self._payment_service.submit_payment_proof(
                                    customer_id=customer.id,
                                    proof_media_id=incoming.media.media_id,
                                    proof_media_path=f"whatsapp_media/{incoming.media.media_id}",
                                )
                                reply = proof_res.message
                            except Exception:  # noqa: BLE001
                                reply = "¡Comprobante recibido! 📸 Para guardar tu pedido y notificar al restaurante, por favor responde únicamente con *Sí, confirmo*. 🍽️✨"
                        else:
                            reply = f"No pudimos registrar tu comprobante: {exc.message}"
                    except Exception:  # noqa: BLE001
                        reply = "Ocurrió un error al procesar tu comprobante de pago."

                    if self._sender:
                        try:
                            sent = await self._sender.send_text(to=incoming.whatsapp_id, body=reply)
                            logger.info("whatsapp_outbound_sent", event_id=incoming.event_id, message_id=sent.message_id)
                        except Exception:
                            logger.exception("whatsapp_outbound_failed", event_id=incoming.event_id)
            # Status callbacks are persisted/idempotent even before outbound-message tracking exists.
            await self._events.mark_event_processed(provider=event.provider, event_id=event.event_id)
            return True
        except Exception:
            await self._events.mark_event_failed(provider=event.provider, event_id=event.event_id)
            raise

