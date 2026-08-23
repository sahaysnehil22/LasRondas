from collections.abc import Mapping
from typing import Any

import structlog

from app.models.whatsapp import NormalizedWebhookEvent
from app.repositories.whatsapp import CustomerSessionRepository, WebhookEventRepository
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
    ) -> None:
        self._events = events
        self._customers = customers
        self._conversation = conversation
        self._sender = sender
        self._payment_service = payment_service
        self._feedback_service = feedback_service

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
                    try:
                        proof_res = await self._payment_service.submit_payment_proof(
                            customer_id=customer.id,
                            proof_media_id=incoming.media.media_id,
                            proof_media_path=f"whatsapp_media/{incoming.media.media_id}",
                        )
                        reply = proof_res.message
                    except PaymentError as exc:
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

