import asyncio
from typing import Any, Protocol
from uuid import UUID

from app.models.domain import PaymentStatus
from app.schemas.payments import PaymentResult


class PaymentRepository(Protocol):
    async def create(self, payment: PaymentResult) -> PaymentResult: ...
    async def get(self, payment_id: UUID) -> PaymentResult | None: ...
    async def get_by_order(self, order_id: UUID) -> PaymentResult | None: ...
    async def get_by_customer_latest(self, customer_id: UUID) -> PaymentResult | None: ...
    async def list_pending_reviews(self) -> list[PaymentResult]: ...
    async def update(self, payment: PaymentResult) -> PaymentResult: ...


class InMemoryPaymentRepository(PaymentRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.payments: dict[UUID, PaymentResult] = {}

    async def create(self, payment: PaymentResult) -> PaymentResult:
        async with self._lock:
            existing = next((p for p in self.payments.values() if p.order_id == payment.order_id), None)
            if existing:
                return existing.model_copy(deep=True)
            self.payments[payment.id] = payment.model_copy(deep=True)
            return payment.model_copy(deep=True)

    async def get(self, payment_id: UUID) -> PaymentResult | None:
        async with self._lock:
            payment = self.payments.get(payment_id)
            return payment.model_copy(deep=True) if payment else None

    async def get_by_order(self, order_id: UUID) -> PaymentResult | None:
        async with self._lock:
            payment = next((p for p in self.payments.values() if p.order_id == order_id), None)
            return payment.model_copy(deep=True) if payment else None

    async def get_by_customer_latest(self, customer_id: UUID) -> PaymentResult | None:
        async with self._lock:
            matches = [p for p in self.payments.values() if p.customer_id == customer_id]
            if not matches:
                return None
            return max(matches, key=lambda p: p.created_at).model_copy(deep=True)

    async def list_pending_reviews(self) -> list[PaymentResult]:
        async with self._lock:
            pending_statuses = {PaymentStatus.PROOF_SUBMITTED, PaymentStatus.PENDING_STAFF_APPROVAL, PaymentStatus.UNDER_REVIEW}
            return [p.model_copy(deep=True) for p in self.payments.values() if p.status in pending_statuses]

    async def update(self, payment: PaymentResult) -> PaymentResult:
        async with self._lock:
            self.payments[payment.id] = payment.model_copy(deep=True)
            return payment.model_copy(deep=True)


class SupabasePaymentRepository(PaymentRepository):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def create(self, payment: PaymentResult) -> PaymentResult:
        def query() -> PaymentResult:
            data = payment.model_dump(mode="json")
            response = self._client.table("payments").insert(data).execute()
            return PaymentResult.model_validate(response.data[0])
        return await asyncio.to_thread(query)

    async def get(self, payment_id: UUID) -> PaymentResult | None:
        def query() -> PaymentResult | None:
            response = self._client.table("payments").select("*").eq("id", str(payment_id)).execute()
            return PaymentResult.model_validate(response.data[0]) if response.data else None
        return await asyncio.to_thread(query)

    async def get_by_order(self, order_id: UUID) -> PaymentResult | None:
        def query() -> PaymentResult | None:
            response = self._client.table("payments").select("*").eq("order_id", str(order_id)).execute()
            return PaymentResult.model_validate(response.data[0]) if response.data else None
        return await asyncio.to_thread(query)

    async def get_by_customer_latest(self, customer_id: UUID) -> PaymentResult | None:
        def query() -> PaymentResult | None:
            response = (
                self._client.table("payments")
                .select("*")
                .eq("customer_id", str(customer_id))
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            return PaymentResult.model_validate(response.data[0]) if response.data else None
        return await asyncio.to_thread(query)

    async def list_pending_reviews(self) -> list[PaymentResult]:
        def query() -> list[PaymentResult]:
            response = (
                self._client.table("payments")
                .select("*")
                .in_("status", ["proof_submitted", "pending_staff_approval"])
                .execute()
            )
            return [PaymentResult.model_validate(row) for row in response.data]
        return await asyncio.to_thread(query)

    async def update(self, payment: PaymentResult) -> PaymentResult:
        def query() -> PaymentResult:
            data = payment.model_dump(mode="json")
            response = self._client.table("payments").update(data).eq("id", str(payment.id)).execute()
            return PaymentResult.model_validate(response.data[0])
        return await asyncio.to_thread(query)

