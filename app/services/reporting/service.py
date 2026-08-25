from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

import structlog

from app.repositories.orders import OrderRepository
from app.repositories.reporting import ReportingRepository
from app.repositories.reservations import ReservationRepository
from app.schemas.orders import OrderResult
from app.schemas.reporting import (
    OrderReportRow,
    ReportingSyncLogResult,
    ReservationReportRow,
)
from app.schemas.reservations import ReservationResult
from app.services.reporting.provider import ReportingProvider

logger = structlog.get_logger(__name__)


class ReportingService:
    def __init__(
        self,
        *,
        provider: ReportingProvider,
        reporting_repository: ReportingRepository,
        order_repository: OrderRepository | None = None,
        reservation_repository: ReservationRepository | None = None,
    ) -> None:
        self._provider = provider
        self._repo = reporting_repository
        self._orders = order_repository
        self._reservations = reservation_repository

    async def sync_order(self, order: OrderResult) -> ReportingSyncLogResult:
        row = self.transform_order(order)
        return await self._process_export("order", order.id, lambda: self._provider.export_order(row))

    async def sync_reservation(self, reservation: ReservationResult) -> ReportingSyncLogResult:
        row = self.transform_reservation(reservation)
        return await self._process_export("reservation", reservation.id, lambda: self._provider.export_reservation(row))

    async def retry_order_report(self, order_id: UUID) -> ReportingSyncLogResult:
        if self._orders is None:
            raise RuntimeError("OrderRepository is required for order report retries.")
        order = await self._orders.get(order_id)
        if order is None:
            raise ValueError(f"No order found with ID {order_id}.")
        return await self.sync_order(order)

    async def retry_reservation_report(self, reservation_id: UUID) -> ReportingSyncLogResult:
        if self._reservations is None:
            raise RuntimeError("ReservationRepository is required for reservation report retries.")
        reservation = await self._reservations.get(reservation_id)
        if reservation is None:
            raise ValueError(f"No reservation found with ID {reservation_id}.")
        return await self.sync_reservation(reservation)

    async def retry_all_failed(self) -> list[ReportingSyncLogResult]:
        failed = await self._repo.list_failed()
        results = []
        for log in failed:
            try:
                if log.entity_type == "order" and self._orders:
                    res = await self.retry_order_report(log.entity_id)
                    results.append(res)
                elif log.entity_type == "reservation" and self._reservations:
                    res = await self.retry_reservation_report(log.entity_id)
                    results.append(res)
            except Exception as exc:  # noqa: BLE001
                logger.warning("reporting_retry_failed", entity_type=log.entity_type, entity_id=str(log.entity_id), error=str(exc))
        return results

    async def _process_export(self, entity_type: str, entity_id: UUID, export_func: Any) -> ReportingSyncLogResult:
        now = datetime.now(UTC)
        existing = await self._repo.get(entity_type, entity_id)
        sync_log = existing or ReportingSyncLogResult(
            id=uuid4(),
            entity_type=entity_type,
            entity_id=entity_id,
            status="pending",
            attempt_count=0,
            created_at=now,
            updated_at=now,
        )

        attempts = sync_log.attempt_count + 1
        success = False
        error_msg = None

        try:
            success = await export_func()
        except Exception as exc:  # noqa: BLE001
            error_msg = str(exc)
            logger.warning("reporting_export_error", entity_type=entity_type, entity_id=str(entity_id), error=error_msg)

        updated_status = "synced" if success else "failed"
        updated_log = sync_log.model_copy(update={
            "status": updated_status,
            "attempt_count": attempts,
            "error_message": None if success else (error_msg or "Export returned false"),
            "last_attempt_at": now,
            "updated_at": now,
        })

        return await self._repo.upsert(updated_log)

    @staticmethod
    def transform_order(order: OrderResult) -> OrderReportRow:
        items_parts = []
        for item in order.items:
            opts = f" ({', '.join(o.name for o in item.selected_options)})" if item.selected_options else ""
            items_parts.append(f"{item.quantity}x {item.item_name}{opts}")
        items_summary = ", ".join(items_parts)
        if order.notes:
            items_summary += f" | Notas: {order.notes}"


        return OrderReportRow(
            order_id=order.id,
            created_at=order.confirmed_at,
            customer_name=order.customer_name,
            customer_phone=order.customer_phone,
            rubro=order.rubro.value if hasattr(order.rubro, "value") else str(order.rubro),
            items_summary=items_summary,
            fulfillment_type=order.fulfillment_type.value if hasattr(order.fulfillment_type, "value") else str(order.fulfillment_type),
            payment_method=order.payment_method.value if order.payment_method and hasattr(order.payment_method, "value") else (str(order.payment_method) if order.payment_method else None),
            payment_status=order.payment_status.value if hasattr(order.payment_status, "value") else str(order.payment_status),
            total=order.total,
            delivery_address=order.delivery_address,
            delivery_reference=order.delivery_reference,
            order_status=order.status.value if hasattr(order.status, "value") else str(order.status),
        )


    @staticmethod
    def transform_reservation(reservation: ReservationResult) -> ReservationReportRow:
        rubro_val = (
            reservation.rubro.value
            if reservation.rubro and hasattr(reservation.rubro, "value")
            else (str(reservation.rubro) if reservation.rubro else "general")
        )
        return ReservationReportRow(
            reservation_id=reservation.id,
            customer_name=reservation.customer_name,
            customer_phone=reservation.customer_phone,
            rubro=rubro_val,
            reservation_date=reservation.reservation_date,
            reservation_time=reservation.reservation_time,
            party_size=reservation.party_size,
            occasion=reservation.occasion,
            status=reservation.status.value if hasattr(reservation.status, "value") else str(reservation.status),
            notes=reservation.special_requests or reservation.notes,
        )
