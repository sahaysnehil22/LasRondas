import asyncio
from typing import Any, Protocol
from uuid import UUID

from app.models.domain import ReservationStatus
from app.schemas.reservations import ReservationResult


class ReservationRepository(Protocol):
    async def create(self, reservation: ReservationResult) -> ReservationResult: ...
    async def get(self, reservation_id: UUID) -> ReservationResult | None: ...
    async def get_by_customer_latest(self, customer_id: UUID) -> ReservationResult | None: ...
    async def list_by_customer(self, customer_id: UUID) -> list[ReservationResult]: ...
    async def list_pending_reviews(self) -> list[ReservationResult]: ...
    async def update(self, reservation: ReservationResult) -> ReservationResult: ...
    async def get_by_idempotency(self, customer_id: UUID, idempotency_key: str) -> ReservationResult | None: ...


class InMemoryReservationRepository(ReservationRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.reservations: dict[UUID, ReservationResult] = {}

    async def create(self, reservation: ReservationResult) -> ReservationResult:
        async with self._lock:
            if reservation.idempotency_key:
                existing = next(
                    (
                        r for r in self.reservations.values()
                        if r.customer_id == reservation.customer_id and r.idempotency_key == reservation.idempotency_key
                    ),
                    None,
                )
                if existing:
                    return existing.model_copy(deep=True)
            self.reservations[reservation.id] = reservation.model_copy(deep=True)
            return reservation.model_copy(deep=True)

    async def get(self, reservation_id: UUID) -> ReservationResult | None:
        async with self._lock:
            res = self.reservations.get(reservation_id)
            return res.model_copy(deep=True) if res else None

    async def get_by_customer_latest(self, customer_id: UUID) -> ReservationResult | None:
        async with self._lock:
            matches = [r for r in self.reservations.values() if r.customer_id == customer_id]
            if not matches:
                return None
            return max(matches, key=lambda r: r.created_at).model_copy(deep=True)

    async def list_by_customer(self, customer_id: UUID) -> list[ReservationResult]:
        async with self._lock:
            matches = [r for r in self.reservations.values() if r.customer_id == customer_id]
            return [r.model_copy(deep=True) for r in sorted(matches, key=lambda x: x.created_at, reverse=True)]

    async def list_pending_reviews(self) -> list[ReservationResult]:
        async with self._lock:
            pending_statuses = {ReservationStatus.REQUESTED, ReservationStatus.UNDER_REVIEW}
            matches = [r for r in self.reservations.values() if r.status in pending_statuses]
            return [r.model_copy(deep=True) for r in sorted(matches, key=lambda x: x.created_at, reverse=True)]

    async def update(self, reservation: ReservationResult) -> ReservationResult:
        async with self._lock:
            self.reservations[reservation.id] = reservation.model_copy(deep=True)
            return reservation.model_copy(deep=True)

    async def get_by_idempotency(self, customer_id: UUID, idempotency_key: str) -> ReservationResult | None:
        async with self._lock:
            match = next(
                (
                    r for r in self.reservations.values()
                    if r.customer_id == customer_id and r.idempotency_key == idempotency_key
                ),
                None,
            )
            return match.model_copy(deep=True) if match else None


class SupabaseReservationRepository(ReservationRepository):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def create(self, reservation: ReservationResult) -> ReservationResult:
        def query() -> ReservationResult:
            data = reservation.model_dump(mode="json")
            response = self._client.table("reservations").insert(data).execute()
            return ReservationResult.model_validate(response.data[0])
        return await asyncio.to_thread(query)

    async def get(self, reservation_id: UUID) -> ReservationResult | None:
        def query() -> ReservationResult | None:
            response = self._client.table("reservations").select("*").eq("id", str(reservation_id)).execute()
            return ReservationResult.model_validate(response.data[0]) if response.data else None
        return await asyncio.to_thread(query)

    async def get_by_customer_latest(self, customer_id: UUID) -> ReservationResult | None:
        def query() -> ReservationResult | None:
            response = (
                self._client.table("reservations")
                .select("*")
                .eq("customer_id", str(customer_id))
                .order("created_at", desc=True)
                .limit(1)
                .execute()
            )
            return ReservationResult.model_validate(response.data[0]) if response.data else None
        return await asyncio.to_thread(query)

    async def list_by_customer(self, customer_id: UUID) -> list[ReservationResult]:
        def query() -> list[ReservationResult]:
            response = (
                self._client.table("reservations")
                .select("*")
                .eq("customer_id", str(customer_id))
                .order("created_at", desc=True)
                .execute()
            )
            return [ReservationResult.model_validate(row) for row in response.data]
        return await asyncio.to_thread(query)

    async def list_pending_reviews(self) -> list[ReservationResult]:
        def query() -> list[ReservationResult]:
            response = (
                self._client.table("reservations")
                .select("*")
                .in_("status", ["requested", "under_review"])
                .order("created_at", desc=True)
                .execute()
            )
            return [ReservationResult.model_validate(row) for row in response.data]
        return await asyncio.to_thread(query)

    async def update(self, reservation: ReservationResult) -> ReservationResult:
        def query() -> ReservationResult:
            data = reservation.model_dump(mode="json")
            response = self._client.table("reservations").update(data).eq("id", str(reservation.id)).execute()
            return ReservationResult.model_validate(response.data[0])
        return await asyncio.to_thread(query)

    async def get_by_idempotency(self, customer_id: UUID, idempotency_key: str) -> ReservationResult | None:
        def query() -> ReservationResult | None:
            response = (
                self._client.table("reservations")
                .select("*")
                .eq("customer_id", str(customer_id))
                .eq("idempotency_key", idempotency_key)
                .maybe_single()
                .execute()
            )
            return ReservationResult.model_validate(response.data) if response.data else None
        return await asyncio.to_thread(query)

