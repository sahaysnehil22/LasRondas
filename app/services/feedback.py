from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import structlog

from app.core.config import Settings
from app.models.domain import OrderStatus
from app.repositories.feedback import FeedbackRepository
from app.schemas.feedback import FeedbackHandlingResult, FeedbackResult, FeedbackStatus
from app.schemas.orders import OrderResult
from app.services.jobs import BackgroundJobQueue
from app.services.operational import OperationalService
from app.services.whatsapp import WhatsAppMessageSender

logger = structlog.get_logger(__name__)


class FeedbackService:
    def __init__(
        self,
        *,
        feedback_repository: FeedbackRepository,
        job_queue: BackgroundJobQueue | None = None,
        operational_service: OperationalService | None = None,
        sender: WhatsAppMessageSender | None = None,
        settings: Settings | None = None,
        feedback_delay_seconds: float = 300.0,
    ) -> None:
        self._repo = feedback_repository
        self._jobs = job_queue
        self._operational = operational_service
        self._sender = sender
        self._settings = settings
        self._delay_seconds = feedback_delay_seconds

        if self._jobs:
            self._jobs.register_handler("send_feedback_request", self.send_feedback_request_job)

    async def schedule_feedback(self, order: OrderResult) -> FeedbackResult | None:
        eligible_statuses = {OrderStatus.DELIVERED, OrderStatus.PICKED_UP, OrderStatus.COMPLETED}
        if order.status not in eligible_statuses:
            logger.info("feedback_ineligible_order_status", order_id=str(order.id), status=str(order.status))
            return None

        idempotency_key = f"feedback-{order.id}"
        existing = await self._repo.get_by_order(order.id) or await self._repo.get_by_idempotency(idempotency_key)
        if existing:
            logger.info("feedback_already_scheduled", order_id=str(order.id), feedback_id=str(existing.id))
            return existing

        now = datetime.now(UTC)
        scheduled_for = now + timedelta(seconds=self._delay_seconds)
        fb = FeedbackResult(
            id=uuid4(),
            order_id=order.id,
            customer_id=order.customer_id,
            customer_phone=order.customer_phone,
            scheduled_for=scheduled_for,
            status=FeedbackStatus.PENDING,
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        created = await self._repo.create(fb)

        if self._jobs:
            await self._jobs.enqueue(
                "send_feedback_request",
                {"feedback_id": str(created.id), "phone": order.customer_phone},
                delay_seconds=self._delay_seconds,
            )
            logger.info("feedback_job_enqueued", feedback_id=str(created.id), delay_seconds=self._delay_seconds)

        return created

    async def recover_due_pending_feedback(self, now: datetime | None = None) -> int:
        """Recovers and processes pending feedback that is due.

        Uses atomic repository claims to prevent concurrent execution across
        multiple process/application instances.
        """
        current = now or datetime.now(UTC)
        due_list = await self._repo.get_due_pending(now=current)
        processed = 0
        for fb in due_list:
            retry_at = current + timedelta(minutes=5)
            claimed = await self._repo.claim_feedback(fb.id, new_scheduled_for=retry_at, now=current)
            if not claimed:
                continue
            phone = fb.customer_phone
            await self.send_feedback_request_job({"feedback_id": str(fb.id), "phone": phone})
            processed += 1
        if processed > 0:
            logger.info("durable_feedback_recovered", count=processed)
        return processed

    async def send_feedback_request_job(self, payload: dict[str, Any]) -> None:
        fb_id_str = payload.get("feedback_id")
        if not fb_id_str:
            return
        fb_id = UUID(fb_id_str)
        feedback = await self._repo.get(fb_id)
        if not feedback or feedback.status != FeedbackStatus.PENDING:
            return

        now = datetime.now(UTC)
        phone = payload.get("phone") or feedback.customer_phone

        sent_ok = True  # Assume success when no sender configured (nothing to send)
        if self._sender and phone:
            body = (
                "¡Gracias por tu pedido en Las Rondas! 🍽️\n"
                "¿Cómo calificarías tu experiencia del 1 al 5?\n\n"
                "1: Muy mala 😞\n"
                "2: Mala 🙁\n"
                "3: Regular 😐\n"
                "4: Buena 🙂\n"
                "5: Excelente 😀"
            )
            try:
                await self._sender.send_text(to=phone, body=body)
                logger.info("feedback_request_sent", feedback_id=str(fb_id), phone=phone)
            except Exception as exc:  # noqa: BLE001
                logger.warning("feedback_request_send_failed", feedback_id=str(fb_id), error=str(exc))
                sent_ok = False

        if sent_ok:
            updated = feedback.model_copy(update={
                "status": FeedbackStatus.REQUESTED,
                "requested_at": now,
                "updated_at": now,
            })
            await self._repo.update(updated)

    async def process_incoming_feedback(self, customer_id: UUID, text: str) -> FeedbackHandlingResult:
        active = await self._repo.get_active_by_customer(customer_id)
        raw_text = text.strip()

        # Check if text is a valid rating 1-5
        if raw_text in {"1", "2", "3", "4", "5"}:
            if not active:
                return FeedbackHandlingResult(handled=False)

            rating = int(raw_text)
            now = datetime.now(UTC)

            # Low rating escalation for 1 or 2
            escalation_id = None
            if rating in {1, 2} and self._operational:
                try:
                    esc = await self._operational.create_escalation(
                        customer_id=customer_id,
                        order_id=active.order_id,
                        reason=f"Calificación baja de cliente: {rating}/5",
                        details={
                            "order_id": str(active.order_id),
                            "feedback_id": str(active.id),
                            "rating": rating,
                        },
                        idempotency_key=f"escalation-fb-{active.id}",
                    )
                    escalation_id = esc.id
                    logger.info("low_rating_escalation_created", feedback_id=str(active.id), escalation_id=str(esc.id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("low_rating_escalation_failed", feedback_id=str(active.id), error=str(exc))


            updated = active.model_copy(update={
                "rating": rating,
                "status": FeedbackStatus.SUBMITTED,
                "submitted_at": now,
                "escalation_id": escalation_id or active.escalation_id,
                "updated_at": now,
            })
            saved = await self._repo.update(updated)

            # Forward feedback rating to staff WhatsApp
            if self._sender and self._settings and self._settings.staff_whatsapp_recipient:
                order_ref = str(active.order_id)[:8].upper()
                stars = "⭐" * rating
                staff_text = (
                    f"📢 *¡NUEVA CALIFICACIÓN DE CLIENTE!* {stars}\n\n"
                    f"📌 *Pedido:* #{order_ref}\n"
                    f"📞 *Cliente:* {active.customer_phone or 'Cliente'}\n"
                    f"⭐ *Calificación:* {rating}/5"
                )
                try:
                    await self._sender.send_text(to=self._settings.staff_whatsapp_recipient, body=staff_text)
                    logger.info("feedback_rating_staff_notification_sent", feedback_id=str(active.id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("feedback_rating_staff_notification_failed", feedback_id=str(active.id), error=str(exc))

            if rating in {1, 2}:
                reply = (
                    "Lamentamos mucho que tu experiencia no haya sido la mejor. 🙁\n"
                    "Hemos notificado a nuestro equipo para revisar tu caso.\n"
                    "Si deseas, puedes responder a este mensaje con comentarios adicionales."
                )
            else:
                reply = (
                    "¡Muchas gracias por tu calificación! 😀\n"
                    "Nos alegra mucho atenderte en Las Rondas. ¡Que tengas un excelente día!"
                )

            return FeedbackHandlingResult(handled=True, reply_text=reply, feedback=saved)

        # Handle optional follow-up comment if customer recently submitted rating
        last_feedback = await self._repo.get_by_order(active.order_id) if active else None
        if last_feedback and last_feedback.status == FeedbackStatus.SUBMITTED and not last_feedback.comment:
            updated = last_feedback.model_copy(update={
                "comment": raw_text,
                "updated_at": datetime.now(UTC),
            })
            saved = await self._repo.update(updated)

            # Forward feedback comment to staff WhatsApp
            if self._sender and self._settings and self._settings.staff_whatsapp_recipient:
                order_ref = str(last_feedback.order_id)[:8].upper()
                staff_text = (
                    f"📝 *¡NUEVO COMENTARIO DE CLIENTE!* 💬\n\n"
                    f"📌 *Pedido:* #{order_ref}\n"
                    f"📞 *Cliente:* {last_feedback.customer_phone or 'Cliente'}\n"
                    f"⭐ *Calificación:* {last_feedback.rating or 'N/A'}/5\n"
                    f"💬 *Comentario:* \"{raw_text}\""
                )
                try:
                    await self._sender.send_text(to=self._settings.staff_whatsapp_recipient, body=staff_text)
                    logger.info("feedback_comment_staff_notification_sent", feedback_id=str(last_feedback.id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("feedback_comment_staff_notification_failed", feedback_id=str(last_feedback.id), error=str(exc))

            reply = "Hemos guardado tus comentarios adicionales. ¡Muchas gracias por tu opinión!"
            return FeedbackHandlingResult(handled=True, reply_text=reply, feedback=saved)

        return FeedbackHandlingResult(handled=False)
