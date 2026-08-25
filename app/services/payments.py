from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import structlog

from app.core.config import Settings
from app.models.domain import OrderStatus, PaymentMethod, PaymentStatus
from app.repositories.orders import OrderRepository
from app.repositories.payments import PaymentRepository
from app.schemas.payments import (
    CustomerPaymentStatusResult,
    PaymentInstructionsResult,
    PaymentProofResult,
    PaymentResult,
)
from app.services.orders import OrderService
from app.services.whatsapp import WhatsAppMessageSender

logger = structlog.get_logger(__name__)


class PaymentError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_VALID_TRANSITIONS: dict[PaymentStatus, set[PaymentStatus]] = {
    PaymentStatus.PENDING_PAYMENT: {PaymentStatus.PROOF_SUBMITTED, PaymentStatus.PENDING_STAFF_APPROVAL},
    PaymentStatus.PROOF_SUBMITTED: {PaymentStatus.PENDING_STAFF_APPROVAL, PaymentStatus.APPROVED, PaymentStatus.REJECTED},
    PaymentStatus.PENDING_STAFF_APPROVAL: {PaymentStatus.APPROVED, PaymentStatus.REJECTED},
    PaymentStatus.REJECTED: {PaymentStatus.PROOF_SUBMITTED, PaymentStatus.PENDING_STAFF_APPROVAL},
    PaymentStatus.APPROVED: set(),  # Terminal state
}


class PaymentService:
    def __init__(
        self,
        *,
        payments: PaymentRepository,
        orders: OrderRepository,
        order_service: OrderService,
        settings: Settings,
        reporting_service: Any = None,
        sender: WhatsAppMessageSender | None = None,
    ) -> None:
        self._payments = payments
        self._orders = orders
        self._order_service = order_service
        self._settings = settings
        self._reporting = reporting_service
        self._sender = sender



    async def get_payment_instructions(
        self, payment_method: PaymentMethod | None = None
    ) -> PaymentInstructionsResult:
        method = payment_method or PaymentMethod.YAPE
        if method is PaymentMethod.YAPE:
            yape_num = self._settings.yape_number
            if not yape_num:
                return PaymentInstructionsResult(
                    payment_method=PaymentMethod.YAPE,
                    available=False,
                    code="payment_config_missing",
                    message="El número de Yape no está configurado.",
                )
            return PaymentInstructionsResult(
                payment_method=PaymentMethod.YAPE,
                available=True,
                yape_number=yape_num,
                instructions=f"Puedes Yapear al número {yape_num} a nombre de Las Rondas. Luego de transferir, envía una foto o captura del comprobante por aquí.",
            )

        if method is PaymentMethod.BANK_TRANSFER:
            details = self._settings.bank_transfer_details
            if not details:
                return PaymentInstructionsResult(
                    payment_method=PaymentMethod.BANK_TRANSFER,
                    available=False,
                    code="payment_config_missing",
                    message="Los detalles de transferencia bancaria no están configurados.",
                )
            return PaymentInstructionsResult(
                payment_method=PaymentMethod.BANK_TRANSFER,
                available=True,
                bank_transfer_details=details,
                instructions=f"Detalles para transferencia bancaria:\n{details}\nEnvía el comprobante cuando realices la transferencia.",
            )

        if method is PaymentMethod.CASH:
            return PaymentInstructionsResult(
                payment_method=PaymentMethod.CASH,
                available=True,
                instructions="El pago se realizará en efectivo al momento de la entrega o recojo del pedido.",
            )

        return PaymentInstructionsResult(
            payment_method=method,
            available=False,
            code="unsupported_payment_method",
            message=f"Método de pago '{method}' no soportado.",
        )

    async def _update_order_payment_status(self, order_id: UUID, status: PaymentStatus) -> None:
        if self._order_service:
            await self._order_service.update_payment_status(order_id=order_id, payment_status=status)
        else:
            await self._orders.update_payment_status(order_id=order_id, payment_status=status)

    async def submit_payment_proof(
        self,
        *,
        customer_id: UUID,
        order_id: UUID | None = None,
        payment_method: PaymentMethod | None = None,
        payment_reference: str | None = None,
        proof_media_id: str | None = None,
        proof_media_path: str | None = None,
    ) -> PaymentProofResult:
        order = await self._resolve_eligible_order(customer_id=customer_id, order_id=order_id)
        now = datetime.now(UTC)

        existing = await self._payments.get_by_order(order.id)
        if existing:
            if existing.status is PaymentStatus.APPROVED:
                raise PaymentError("already_approved", "El pago de este pedido ya ha sido aprobado.")

            target_status = PaymentStatus.PENDING_STAFF_APPROVAL
            self._validate_transition(existing.status, target_status)

            updated = existing.model_copy(update={
                "status": target_status,
                "payment_reference": payment_reference or existing.payment_reference,
                "proof_media_id": proof_media_id or existing.proof_media_id,
                "proof_media_path": proof_media_path or existing.proof_media_path,
                "submitted_at": now,
                "updated_at": now,
            })
            saved = await self._payments.update(updated)
            await self._update_order_payment_status(order.id, target_status)
            await self._notify_staff_payment_proof(order, saved)
            return PaymentProofResult(
                payment_id=saved.id,
                order_id=order.id,
                status=saved.status,
                proof_media_id=saved.proof_media_id,
                proof_media_path=saved.proof_media_path,
                message="Comprobante de pago recibido y guardado. Está pendiente de revisión por nuestro personal.",
            )

        new_payment = PaymentResult(
            id=uuid4(),
            order_id=order.id,
            customer_id=customer_id,
            payment_method=payment_method or order.payment_method,
            amount=order.total,
            currency="PEN",
            status=PaymentStatus.PENDING_STAFF_APPROVAL,
            payment_reference=payment_reference,
            proof_media_id=proof_media_id,
            proof_media_path=proof_media_path,
            submitted_at=now,
            created_at=now,
            updated_at=now,
        )
        saved = await self._payments.create(new_payment)
        await self._update_order_payment_status(order.id, PaymentStatus.PENDING_STAFF_APPROVAL)
        await self._notify_staff_payment_proof(order, saved)

        return PaymentProofResult(
            payment_id=saved.id,
            order_id=order.id,
            status=saved.status,
            proof_media_id=saved.proof_media_id,
            proof_media_path=saved.proof_media_path,
            message="Comprobante de pago recibido y registrado. Está pendiente de revisión por el personal.",
        )

    async def _notify_staff_payment_proof(self, order: Any, payment: PaymentResult) -> bool:
        recipient = self._settings.effective_staff_whatsapp_recipient
        if not recipient or not self._sender:
            return False
        order_num = getattr(order, "order_number", None)
        order_ref = f"#{order_num}" if order_num else str(order.id)[:8]
        cmd_ref = order_num if order_num else str(order.id)[:8]
        cust_name = getattr(order, "customer_name", "") or "Cliente"
        phone = getattr(order, "customer_phone", "") or ""
        cust_info = f"{cust_name} ({phone})" if phone else cust_name
        msg = (
            f"📸 *ALERTA PAGO: Nuevo comprobante recibido para Pedido {order_ref}*\n\n"
            f"• Cliente: {cust_info}\n"
            f"• Monto: S/ {payment.amount:.2f}\n"
            f"• Método: {payment.payment_method.value.upper()}\n\n"
            f"💡 *Para responder, envía desde este chat:*\n"
            f"• **APRUEBO {cmd_ref}** (Aprobar pago)\n"
            f"• **RECHAZO {cmd_ref}** (Rechazar pago)"
        )
        try:
            await self._sender.send_text(to=recipient, body=msg)
            if payment.proof_media_id:
                await self._sender.send_media(
                    to=recipient, media_type="image", media_id=payment.proof_media_id, caption=f"Comprobante Pedido {order_ref}"
                )
            elif payment.proof_media_path:
                await self._sender.send_media(
                    to=recipient, media_type="image", link=payment.proof_media_path, caption=f"Comprobante Pedido {order_ref}"
                )
            logger.info("staff_payment_notification_sent", recipient=recipient, order_id=str(order.id), payment_id=str(payment.id))
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("staff_payment_notification_failed", recipient=recipient, error=str(exc))
            return False




    async def approve_payment(
        self, payment_id: UUID, reviewed_by: str = "staff"
    ) -> PaymentResult:
        payment = await self._payments.get(payment_id)
        if payment is None:
            raise PaymentError("payment_not_found", "No se encontró el registro de pago especificado.")

        if payment.status is PaymentStatus.APPROVED:
            raise PaymentError("already_approved", "Este pago ya fue aprobado previamente.")

        self._validate_transition(payment.status, PaymentStatus.APPROVED)
        now = datetime.now(UTC)

        updated = payment.model_copy(update={
            "status": PaymentStatus.APPROVED,
            "reviewed_at": now,
            "reviewed_by": reviewed_by,
            "updated_at": now,
        })
        saved = await self._payments.update(updated)
        await self._update_order_payment_status(payment.order_id, PaymentStatus.APPROVED)
        return saved

    async def reject_payment(
        self, payment_id: UUID, rejection_reason: str | None = None, reviewed_by: str = "staff"
    ) -> PaymentResult:
        payment = await self._payments.get(payment_id)
        if payment is None:
            raise PaymentError("payment_not_found", "No se encontró el registro de pago especificado.")

        if payment.status is PaymentStatus.APPROVED:
            raise PaymentError("already_approved", "No se puede rechazar un pago que ya fue aprobado.")

        self._validate_transition(payment.status, PaymentStatus.REJECTED)
        now = datetime.now(UTC)

        updated = payment.model_copy(update={
            "status": PaymentStatus.REJECTED,
            "rejection_reason": rejection_reason,
            "reviewed_at": now,
            "reviewed_by": reviewed_by,
            "updated_at": now,
        })
        saved = await self._payments.update(updated)
        await self._update_order_payment_status(payment.order_id, PaymentStatus.REJECTED)
        return saved

        return saved

    async def get_pending_reviews(self) -> list[PaymentResult]:
        return await self._payments.list_pending_reviews()

    async def get_payment_status(
        self, customer_id: UUID, order_id: UUID | None = None
    ) -> CustomerPaymentStatusResult:
        order = await self._order_service.get_order_status(customer_id=customer_id, order_id=order_id)
        payment = await self._payments.get_by_order(order.id)

        if payment is None:
            return CustomerPaymentStatusResult(
                order_id=order.id,
                payment_method=order.payment_method,
                amount=order.total,
                currency="PEN",
                status=PaymentStatus.PENDING_PAYMENT,
                message="Tu pedido está registrado y pendiente de pago. Por favor envía el comprobante cuando realices la transferencia.",
            )

        msg_map = {
            PaymentStatus.PENDING_PAYMENT: "Tu pago está pendiente de envío de comprobante.",
            PaymentStatus.PROOF_SUBMITTED: "Recibimos tu comprobante y está en cola para revisión.",
            PaymentStatus.PENDING_STAFF_APPROVAL: "Tu comprobante está en revisión por nuestro equipo.",
            PaymentStatus.APPROVED: "¡Tu pago ha sido aprobado exitosamente!",
            PaymentStatus.REJECTED: f"Tu comprobante fue rechazado. Motivo: {payment.rejection_reason or 'No especificado'}. Por favor vuelve a enviar un comprobante válido.",
            PaymentStatus.NOT_REQUIRED: "Este pedido no requiere pago previo.",
        }

        return CustomerPaymentStatusResult(
            order_id=order.id,
            payment_id=payment.id,
            payment_method=payment.payment_method,
            amount=payment.amount,
            currency=payment.currency,
            status=payment.status,
            message=msg_map.get(payment.status, "Estado de pago actualizado."),
            submitted_at=payment.submitted_at,
            reviewed_at=payment.reviewed_at,
            rejection_reason=payment.rejection_reason,
        )

    async def _resolve_eligible_order(self, customer_id: UUID, order_id: UUID | None = None):
        if order_id:
            order = await self._order_service.get_order_status(customer_id=customer_id, order_id=order_id)
            if order is None:
                raise PaymentError("order_not_found", "Pedido no encontrado.")
            if order.status in {OrderStatus.CANCELLED, OrderStatus.REJECTED}:
                raise PaymentError("invalid_order_state", "No se puede registrar pagos para pedidos cancelados o rechazados.")
            return order

        # Find latest customer order eligible for payment proof
        latest = await self._orders.latest(customer_id=customer_id)
        if latest is None:
            raise PaymentError("no_eligible_order", "No se encontró ningún pedido para este cliente.")
        if latest.status in {OrderStatus.CANCELLED, OrderStatus.REJECTED}:
            raise PaymentError("no_eligible_order", "No hay un pedido activo pendiente de pago.")
        return latest

    def _validate_transition(self, current: PaymentStatus, target: PaymentStatus) -> None:
        if current == target:
            return
        allowed = _VALID_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise PaymentError(
                "invalid_payment_transition",
                f"Transición de estado de pago no permitida: {current.value} -> {target.value}.",
            )

