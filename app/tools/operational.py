from uuid import UUID

from app.schemas.operational import (
    OperationalStatusInput,
    OperationalStatusResult,
    StaffAssistanceInput,
    StaffAssistanceResult,
)
from app.services.operational import OperationalService


class OperationalToolOperations:
    def __init__(self, service: OperationalService, customer_id: UUID) -> None:
        self._service = service
        self._customer_id = customer_id

    async def get_operational_status(self, input: OperationalStatusInput) -> OperationalStatusResult:
        return await self._service.get_operational_status()

    async def request_staff_assistance(self, input: StaffAssistanceInput) -> StaffAssistanceResult:
        return await self._service.request_staff_assistance(
            customer_id=self._customer_id,
            reason=input.reason,
            order_id=input.order_id,
            reservation_id=input.reservation_id,
            idempotency_key=input.idempotency_key,
        )
