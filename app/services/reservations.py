from datetime import UTC, date, datetime, time
from typing import Any
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import structlog

from app.core.config import Settings
from app.models.domain import ReservationStatus
from app.repositories.reservations import ReservationRepository
from app.schemas.reservations import (
    CreateReservationInput,
    ReservationCancelInput,
    ReservationChangeInput,
    ReservationResult,
)
from app.services.whatsapp import WhatsAppMessageSender

logger = structlog.get_logger(__name__)


class ReservationError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


_VALID_TRANSITIONS: dict[ReservationStatus, set[ReservationStatus]] = {
    ReservationStatus.REQUESTED: {
        ReservationStatus.UNDER_REVIEW,
        ReservationStatus.CONFIRMED,
        ReservationStatus.REJECTED,
        ReservationStatus.CANCELLED,
    },
    ReservationStatus.UNDER_REVIEW: {
        ReservationStatus.CONFIRMED,
        ReservationStatus.REJECTED,
        ReservationStatus.CANCELLED,
    },
    ReservationStatus.CONFIRMED: {
        ReservationStatus.CANCELLED,
        ReservationStatus.COMPLETED,
        ReservationStatus.UNDER_REVIEW,  # Re-review on customer change
    },
    ReservationStatus.REJECTED: set(),
    ReservationStatus.CANCELLED: set(),
    ReservationStatus.COMPLETED: set(),
}


class ReservationService:
    def __init__(
        self,
        *,
        reservations: ReservationRepository,
        settings: Settings,
        reporting_service: Any = None,
        sender: WhatsAppMessageSender | None = None,
    ) -> None:
        self._reservations = reservations
        self._settings = settings
        self._reporting = reporting_service
        self._sender = sender


    async def create_reservation(
        self, *, customer_id: UUID, request: CreateReservationInput
    ) -> ReservationResult:
        if request.idempotency_key:
            existing = await self._reservations.get_by_idempotency(
                customer_id=customer_id, idempotency_key=request.idempotency_key
            )
            if existing:
                await self._trigger_reporting(existing)
                return existing

        cust_name = request.customer_name.strip() if (request.customer_name and request.customer_name.strip()) else "Cliente WhatsApp"


        if request.party_size <= 0:
            raise ReservationError("invalid_party_size", "El número de personas debe ser mayor a cero.")

        reservation_at = self._parse_and_validate_datetime(request.reservation_date, request.reservation_time)
        now = datetime.now(UTC)

        new_reservation = ReservationResult(
            id=uuid4(),
            customer_id=customer_id,
            rubro=request.rubro,
            customer_name=cust_name,


            customer_phone=request.customer_phone or "",
            reservation_date=request.reservation_date,
            reservation_time=request.reservation_time,
            reservation_at=reservation_at,
            party_size=request.party_size,
            occasion=request.occasion,
            special_requests=request.special_requests,
            notes=request.special_requests,
            status=ReservationStatus.REQUESTED,
            idempotency_key=request.idempotency_key,
            created_at=now,
            updated_at=now,
        )

        saved = await self._reservations.create(new_reservation)
        await self._trigger_reporting(saved)
        await self._notify_staff_reservation(saved)
        return saved


    async def confirm_reservation(
        self, *, reservation_id: UUID, reviewed_by: str = "staff"
    ) -> ReservationResult:
        res = await self._reservations.get(reservation_id)
        if res is None:
            raise ReservationError("reservation_not_found", "No se encontró la reserva especificada.")

        if res.status is ReservationStatus.CONFIRMED:
            raise ReservationError("already_confirmed", "Esta reserva ya fue confirmada previamente.")

        self._validate_transition(res.status, ReservationStatus.CONFIRMED)
        now = datetime.now(UTC)

        updated = res.model_copy(
            update={
                "status": ReservationStatus.CONFIRMED,
                "confirmed_at": now,
                "reviewed_by": reviewed_by,
                "updated_at": now,
            }
        )
        saved = await self._reservations.update(updated)
        await self._trigger_reporting(saved)
        return saved

    async def reject_reservation(
        self, *, reservation_id: UUID, rejection_reason: str | None = None, reviewed_by: str = "staff"
    ) -> ReservationResult:
        res = await self._reservations.get(reservation_id)
        if res is None:
            raise ReservationError("reservation_not_found", "No se encontró la reserva especificada.")

        if res.status is ReservationStatus.CONFIRMED:
            raise ReservationError("invalid_reservation_transition", "No se puede rechazar una reserva que ya fue confirmada.")

        self._validate_transition(res.status, ReservationStatus.REJECTED)
        now = datetime.now(UTC)

        updated = res.model_copy(
            update={
                "status": ReservationStatus.REJECTED,
                "rejected_at": now,
                "rejection_reason": rejection_reason or "Capacidad no disponible para la fecha y hora solicitadas.",
                "reviewed_by": reviewed_by,
                "updated_at": now,
            }
        )
        saved = await self._reservations.update(updated)
        await self._trigger_reporting(saved)
        return saved

    async def get_reservation_status(
        self, *, customer_id: UUID, reservation_id: UUID | None = None
    ) -> ReservationResult:
        res = await self._resolve_reservation(customer_id=customer_id, reservation_id=reservation_id)
        return res

    async def request_reservation_change(
        self, *, customer_id: UUID, request: ReservationChangeInput
    ) -> ReservationResult:
        res = await self._resolve_reservation(customer_id=customer_id, reservation_id=request.reservation_id)

        if res.status in {ReservationStatus.CANCELLED, ReservationStatus.REJECTED, ReservationStatus.COMPLETED}:
            raise ReservationError("invalid_reservation_state", "No se puede modificar una reserva cancelada, rechazada o completada.")

        new_date = request.reservation_date or res.reservation_date
        new_time = request.reservation_time or res.reservation_time
        new_party = request.party_size or res.party_size

        if new_party <= 0:
            raise ReservationError("invalid_party_size", "El número de personas debe ser mayor a cero.")

        new_at = self._parse_and_validate_datetime(new_date, new_time)
        now = datetime.now(UTC)

        # If it was confirmed, change back to under_review for staff re-confirmation
        target_status = ReservationStatus.UNDER_REVIEW if res.status is ReservationStatus.CONFIRMED else res.status

        updated = res.model_copy(
            update={
                "reservation_date": new_date,
                "reservation_time": new_time,
                "reservation_at": new_at,
                "party_size": new_party,
                "occasion": request.occasion or res.occasion,
                "special_requests": request.special_requests or res.special_requests,
                "status": target_status,
                "updated_at": now,
            }
        )
        saved = await self._reservations.update(updated)
        await self._trigger_reporting(saved)
        if saved.status in {ReservationStatus.REQUESTED, ReservationStatus.UNDER_REVIEW}:
            await self._notify_staff_reservation(saved)
        return saved

    async def _notify_staff_reservation(self, reservation: ReservationResult) -> bool:
        recipient = self._settings.effective_staff_whatsapp_recipient
        if not recipient or not self._sender:
            return False
        rubro_name = reservation.rubro.value.upper() if reservation.rubro else "GENERAL"
        msg = (
            f"ALERTA RESERVA: Nueva solicitud de reserva ({rubro_name}). "
            f"Cliente: {reservation.customer_name} ({reservation.customer_phone}). "
            f"Fecha/Hora: {reservation.reservation_date} {reservation.reservation_time}. "
            f"Personas: {reservation.party_size}. Estado: {reservation.status.value.upper()}."
        )
        try:
            await self._sender.send_text(to=recipient, body=msg)
            logger.info("staff_reservation_notification_sent", recipient=recipient, reservation_id=str(reservation.id))
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("staff_reservation_notification_failed", recipient=recipient, error=str(exc))
            return False


    async def cancel_reservation_request(
        self, *, customer_id: UUID, request: ReservationCancelInput
    ) -> ReservationResult:
        res = await self._resolve_reservation(customer_id=customer_id, reservation_id=request.reservation_id)

        if res.status in {ReservationStatus.CANCELLED, ReservationStatus.REJECTED, ReservationStatus.COMPLETED}:
            raise ReservationError("invalid_reservation_state", "Esta reserva no puede ser cancelada.")

        self._validate_transition(res.status, ReservationStatus.CANCELLED)
        now = datetime.now(UTC)

        updated = res.model_copy(
            update={
                "status": ReservationStatus.CANCELLED,
                "cancelled_at": now,
                "notes": f"Cancelación por cliente: {request.reason}" if request.reason else res.notes,
                "updated_at": now,
            }
        )
        saved = await self._reservations.update(updated)
        await self._trigger_reporting(saved)
        return saved

    async def _trigger_reporting(self, reservation: ReservationResult) -> None:
        if self._reporting:
            try:
                await self._reporting.sync_reservation(reservation)
            except Exception:  # noqa: BLE001, S110
                pass



    async def get_pending_reviews(self) -> list[ReservationResult]:
        return await self._reservations.list_pending_reviews()

    async def _resolve_reservation(
        self, *, customer_id: UUID, reservation_id: UUID | None = None
    ) -> ReservationResult:
        if reservation_id:
            res = await self._reservations.get(reservation_id)
            if res is None or res.customer_id != customer_id:
                raise ReservationError("reservation_not_found", "No se encontró la reserva solicitada.")
            return res

        latest = await self._reservations.get_by_customer_latest(customer_id)
        if latest is None:
            raise ReservationError("no_reservation_found", "No tienes ninguna reserva registrada.")
        return latest

    def _parse_and_validate_datetime(self, date_str: str, time_str: str) -> datetime:
        d = None
        ds = date_str.strip()
        current_year = datetime.now().year

        try:
            d = date.fromisoformat(ds)
        except ValueError:
            pass

        if d is None:
            import re
            match = re.match(r"^(\d{1,2})[/\-](\d{1,2})[/\-](\d{4})$", ds)
            if match:
                d = date(int(match.group(3)), int(match.group(2)), int(match.group(1)))
            else:
                match2 = re.match(r"^(\d{1,2})[/\-](\d{1,2})$", ds)
                if match2:
                    d = date(current_year, int(match2.group(2)), int(match2.group(1)))

        if d is None:
            raise ReservationError("invalid_date", f"Formato de fecha inválido ('{date_str}'). Usa AAAA-MM-DD o DD/MM.")

        t = None
        ts = time_str.strip().lower()
        import re
        time_match = re.search(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", ts)
        if time_match:
            hr = int(time_match.group(1))
            mn = int(time_match.group(2)) if time_match.group(2) else 0
            ampm = time_match.group(3)
            if ampm:
                if ampm == "pm" and hr < 12:
                    hr += 12
                elif ampm == "am" and hr == 12:
                    hr = 0
            if 0 <= hr <= 23 and 0 <= mn <= 59:
                t = time(hour=hr, minute=mn)

        if t is None:
            raise ReservationError("invalid_time", f"Formato de hora inválido ('{time_str}'). Usa HH:MM o 5 PM.")

        try:
            tz = ZoneInfo(self._settings.timezone)
        except Exception:  # noqa: BLE001
            tz = UTC

        local_dt = datetime.combine(d, t, tzinfo=tz)
        now_local = datetime.now(tz)

        if local_dt < now_local:
            raise ReservationError("past_reservation", "La fecha y hora de la reserva no pueden ser en el pasado.")

        return local_dt.astimezone(UTC)

    def _validate_transition(self, current: ReservationStatus, target: ReservationStatus) -> None:
        allowed = _VALID_TRANSITIONS.get(current, set())
        if target not in allowed:
            raise ReservationError(
                "invalid_reservation_transition",
                f"Transición de reserva no permitida: {current.value} -> {target.value}.",
            )
