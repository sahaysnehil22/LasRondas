from datetime import UTC, datetime
from uuid import UUID, uuid4

import structlog

from app.core.config import Settings
from app.models.domain import EscalationStatus
from app.repositories.operational import EscalationRepository, OperationalStatusRepository
from app.schemas.menu import MenuItemResult
from app.schemas.operational import (
    EscalationResult,
    OperationalStatusResult,
    StaffAssistanceResult,
)
from app.services.menu import MenuItemNotFoundError, MenuService
from app.services.whatsapp import WhatsAppMessageSender

logger = structlog.get_logger(__name__)


class OperationalError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_ESCALATION_TRANSITIONS: dict[EscalationStatus, set[EscalationStatus]] = {
    EscalationStatus.OPEN: {EscalationStatus.ACKNOWLEDGED, EscalationStatus.RESOLVED, EscalationStatus.CANCELLED},
    EscalationStatus.ACKNOWLEDGED: {EscalationStatus.RESOLVED, EscalationStatus.CANCELLED},
    EscalationStatus.RESOLVED: set(),
    EscalationStatus.CANCELLED: set(),
}


class OperationalService:
    def __init__(
        self,
        *,
        status_repository: OperationalStatusRepository,
        escalation_repository: EscalationRepository,
        menu_service: MenuService,
        settings: Settings,
        sender: WhatsAppMessageSender | None = None,
    ) -> None:
        self._status_repo = status_repository
        self._escalation_repo = escalation_repository
        self._menu = menu_service
        self._settings = settings
        self._sender = sender

    # --- Item Availability ---
    async def mark_item_unavailable(self, item_id: UUID) -> MenuItemResult:
        try:
            return await self._menu.set_item_availability(item_id, available=False)
        except MenuItemNotFoundError as exc:
            raise OperationalError("item_not_found", "El ítem de menú no existe.") from exc

    async def mark_item_available(self, item_id: UUID) -> MenuItemResult:
        try:
            return await self._menu.set_item_availability(item_id, available=True)
        except MenuItemNotFoundError as exc:
            raise OperationalError("item_not_found", "El ítem de menú no existe.") from exc


    async def get_item_availability(self, item_id: UUID) -> MenuItemResult:
        try:
            return await self._menu.get_menu_item(item_id)
        except MenuItemNotFoundError as exc:
            raise OperationalError("item_not_found", "El ítem de menú no existe.") from exc

    # --- Busy Mode & Operational Status ---
    async def enable_busy_mode(
        self, estimated_delay_minutes: int = 60, updated_by: str = "staff"
    ) -> OperationalStatusResult:
        raw = await self._status_repo.update_status({
            "busy_mode": True,
            "estimated_delay_minutes": estimated_delay_minutes,
            "updated_by": updated_by,
        })
        return self._format_status(raw)

    async def disable_busy_mode(self, updated_by: str = "staff") -> OperationalStatusResult:
        raw = await self._status_repo.update_status({
            "busy_mode": False,
            "updated_by": updated_by,
        })
        return self._format_status(raw)

    async def get_operational_status(self) -> OperationalStatusResult:
        raw = await self._status_repo.get_status()
        return self._format_status(raw)

    async def is_busy_mode_enabled(self) -> bool:
        status = await self.get_operational_status()
        return status.busy_mode


    # --- Staff Escalation ---
    async def create_escalation(
        self,
        *,
        customer_id: UUID | None = None,
        reason: str,
        details: dict | None = None,
        order_id: UUID | None = None,
        reservation_id: UUID | None = None,
        idempotency_key: str | None = None,
    ) -> EscalationResult:
        if idempotency_key and customer_id:
            existing = await self._escalation_repo.get_by_idempotency(customer_id, idempotency_key)
            if existing:
                return existing

        now = datetime.now(UTC)
        new_escalation = EscalationResult(
            id=uuid4(),
            customer_id=customer_id,
            order_id=order_id,
            reservation_id=reservation_id,
            reason=reason,
            details=details or {},
            status=EscalationStatus.OPEN,
            idempotency_key=idempotency_key,
            created_at=now,
            updated_at=now,
        )
        saved = await self._escalation_repo.create(new_escalation)
        await self._notify_staff(saved)
        return saved

    async def acknowledge_escalation(
        self, escalation_id: UUID, assigned_to: str = "staff"
    ) -> EscalationResult:
        esc = await self._escalation_repo.get(escalation_id)
        if esc is None:
            raise OperationalError("escalation_not_found", "Escalación no encontrada.")

        self._validate_escalation_transition(esc.status, EscalationStatus.ACKNOWLEDGED)
        now = datetime.now(UTC)

        updated = esc.model_copy(update={
            "status": EscalationStatus.ACKNOWLEDGED,
            "assigned_to": assigned_to,
            "updated_at": now,
        })
        return await self._escalation_repo.update(updated)

    async def resolve_escalation(
        self, escalation_id: UUID, assigned_to: str = "staff"
    ) -> EscalationResult:
        esc = await self._escalation_repo.get(escalation_id)
        if esc is None:
            raise OperationalError("escalation_not_found", "Escalación no encontrada.")

        self._validate_escalation_transition(esc.status, EscalationStatus.RESOLVED)
        now = datetime.now(UTC)

        updated = esc.model_copy(update={
            "status": EscalationStatus.RESOLVED,
            "assigned_to": assigned_to or esc.assigned_to,
            "resolved_at": now,
            "updated_at": now,
        })
        return await self._escalation_repo.update(updated)

    async def list_escalations(
        self, status: EscalationStatus | None = None
    ) -> list[EscalationResult]:
        return await self._escalation_repo.list_by_status(status)

    # --- Customer Staff Assistance ---
    async def request_staff_assistance(
        self,
        *,
        customer_id: UUID,
        reason: str,
        order_id: UUID | None = None,
        reservation_id: UUID | None = None,
        idempotency_key: str | None = None,
    ) -> StaffAssistanceResult:
        escalation = await self.create_escalation(
            customer_id=customer_id,
            reason=reason,
            order_id=order_id,
            reservation_id=reservation_id,
            idempotency_key=idempotency_key,
        )
        notification_sent = bool(self._settings.effective_staff_whatsapp_recipient)
        return StaffAssistanceResult(
            escalation_id=escalation.id,
            status=escalation.status,
            message="Tu solicitud ha sido enviada al equipo de atención. Un representante revisará tu caso.",
            notification_sent=notification_sent,
        )


    # --- Notification Abstraction ---
    async def _notify_staff(self, escalation: EscalationResult) -> bool:
        recipient = self._settings.effective_staff_whatsapp_recipient
        if not recipient:
            logger.info("staff_notification_skipped", reason="staff_recipient_unconfigured", escalation_id=str(escalation.id))
            return False

        if self._sender:
            try:
                msg = f"ALERTA STAFF: Nueva escalación ({escalation.reason}). ID: {escalation.id}"
                await self._sender.send_text(to=recipient, body=msg)
                logger.info("staff_notification_sent", recipient=recipient, escalation_id=str(escalation.id))
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("staff_notification_failed", recipient=recipient, error=str(exc))
                return False


        logger.info("staff_notification_simulated", recipient=recipient, escalation_id=str(escalation.id))
        return True

    @staticmethod
    def _format_status(raw: dict) -> OperationalStatusResult:
        busy = bool(raw.get("busy_mode", False))
        delay = int(raw.get("estimated_delay_minutes", 60))
        msg = (
            f"El restaurante está operando con alta demanda. Los pedidos pueden tomar hasta {delay} minutos adicionales."
            if busy else "El restaurante está operando con normalidad."
        )
        return OperationalStatusResult(
            busy_mode=busy,
            estimated_delay_minutes=delay,
            message=msg,
            updated_at=raw.get("updated_at") or datetime.now(UTC),
            updated_by=raw.get("updated_by"),
        )

    def _validate_escalation_transition(self, current: EscalationStatus, target: EscalationStatus) -> None:
        allowed = _ESCALATION_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise OperationalError(
                "invalid_escalation_transition",
                f"Transición de escalación no permitida: {current.value} -> {target.value}.",
            )
