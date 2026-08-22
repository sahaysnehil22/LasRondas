import asyncio
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from app.schemas.feedback import FeedbackResult, FeedbackStatus


class FeedbackRepository(Protocol):
    async def create(self, feedback: FeedbackResult) -> FeedbackResult: ...
    async def update(self, feedback: FeedbackResult) -> FeedbackResult: ...
    async def get(self, feedback_id: UUID) -> FeedbackResult | None: ...
    async def get_by_order(self, order_id: UUID) -> FeedbackResult | None: ...
    async def get_active_by_customer(self, customer_id: UUID) -> FeedbackResult | None: ...
    async def get_by_idempotency(self, idempotency_key: str) -> FeedbackResult | None: ...
    async def get_due_pending(self, now: datetime | None = None, limit: int = 50) -> list[FeedbackResult]: ...
    async def claim_feedback(self, feedback_id: UUID, new_scheduled_for: datetime, now: datetime | None = None) -> bool: ...


class InMemoryFeedbackRepository(FeedbackRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._items: dict[UUID, FeedbackResult] = {}

    async def create(self, feedback: FeedbackResult) -> FeedbackResult:
        async with self._lock:
            # Enforce unique order_id constraint
            for existing in self._items.values():
                if existing.order_id == feedback.order_id:
                    return existing.model_copy(deep=True)
                if feedback.idempotency_key and existing.idempotency_key == feedback.idempotency_key:
                    return existing.model_copy(deep=True)

            self._items[feedback.id] = feedback.model_copy(deep=True)
            return feedback.model_copy(deep=True)

    async def update(self, feedback: FeedbackResult) -> FeedbackResult:
        async with self._lock:
            self._items[feedback.id] = feedback.model_copy(deep=True)
            return feedback.model_copy(deep=True)

    async def get(self, feedback_id: UUID) -> FeedbackResult | None:
        async with self._lock:
            item = self._items.get(feedback_id)
            return item.model_copy(deep=True) if item else None

    async def get_by_order(self, order_id: UUID) -> FeedbackResult | None:
        async with self._lock:
            for item in self._items.values():
                if item.order_id == order_id:
                    return item.model_copy(deep=True)
            return None

    async def get_active_by_customer(self, customer_id: UUID) -> FeedbackResult | None:
        async with self._lock:
            active_statuses = {FeedbackStatus.PENDING, FeedbackStatus.REQUESTED}
            # Return latest active feedback for customer
            active = [
                i for i in self._items.values()
                if i.customer_id == customer_id and i.status in active_statuses
            ]
            if not active:
                return None
            active.sort(key=lambda x: x.created_at, reverse=True)
            return active[0].model_copy(deep=True)

    async def get_by_idempotency(self, idempotency_key: str) -> FeedbackResult | None:
        async with self._lock:
            for item in self._items.values():
                if item.idempotency_key == idempotency_key:
                    return item.model_copy(deep=True)
            return None

    async def get_due_pending(self, now: datetime | None = None, limit: int = 50) -> list[FeedbackResult]:
        async with self._lock:
            current = now or datetime.now(UTC)
            due = [
                item.model_copy(deep=True) for item in self._items.values()
                if item.status == FeedbackStatus.PENDING and (item.scheduled_for is None or item.scheduled_for <= current)
            ]
            due.sort(key=lambda x: x.scheduled_for or x.created_at)
            return due[:limit]

    async def claim_feedback(self, feedback_id: UUID, new_scheduled_for: datetime, now: datetime | None = None) -> bool:
        async with self._lock:
            current = now or datetime.now(UTC)
            item = self._items.get(feedback_id)
            if not item or item.status != FeedbackStatus.PENDING:
                return False
            if item.scheduled_for and item.scheduled_for > current:
                return False
            updated = item.model_copy(update={"scheduled_for": new_scheduled_for, "updated_at": current})
            self._items[feedback_id] = updated
            return True


class SupabaseFeedbackRepository(FeedbackRepository):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def create(self, feedback: FeedbackResult) -> FeedbackResult:
        def query() -> FeedbackResult:
            data = feedback.model_dump(mode="json")
            res = (
                self._client.table("customer_feedback")
                .upsert(data, on_conflict="order_id")
                .execute()
            )
            return FeedbackResult.model_validate(res.data[0])
        return await asyncio.to_thread(query)

    async def update(self, feedback: FeedbackResult) -> FeedbackResult:
        def query() -> FeedbackResult:
            data = feedback.model_dump(mode="json")
            res = (
                self._client.table("customer_feedback")
                .update(data)
                .eq("id", str(feedback.id))
                .execute()
            )
            return FeedbackResult.model_validate(res.data[0])
        return await asyncio.to_thread(query)

    async def get(self, feedback_id: UUID) -> FeedbackResult | None:
        def query() -> FeedbackResult | None:
            raw = (
                self._client.table("customer_feedback")
                .select("*")
                .eq("id", str(feedback_id))
                .maybe_single()
                .execute()
                .data
            )
            return FeedbackResult.model_validate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get_by_order(self, order_id: UUID) -> FeedbackResult | None:
        def query() -> FeedbackResult | None:
            raw = (
                self._client.table("customer_feedback")
                .select("*")
                .eq("order_id", str(order_id))
                .maybe_single()
                .execute()
                .data
            )
            return FeedbackResult.model_validate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get_active_by_customer(self, customer_id: UUID) -> FeedbackResult | None:
        def query() -> FeedbackResult | None:
            raw = (
                self._client.table("customer_feedback")
                .select("*")
                .eq("customer_id", str(customer_id))
                .in_("status", ["pending", "requested"])
                .order("created_at", desc=True)
                .limit(1)
                .execute()
                .data
            )
            return FeedbackResult.model_validate(raw[0]) if raw else None
        return await asyncio.to_thread(query)

    async def get_by_idempotency(self, idempotency_key: str) -> FeedbackResult | None:
        def query() -> FeedbackResult | None:
            raw = (
                self._client.table("customer_feedback")
                .select("*")
                .eq("idempotency_key", idempotency_key)
                .maybe_single()
                .execute()
                .data
            )
            return FeedbackResult.model_validate(raw) if raw else None
        return await asyncio.to_thread(query)

    async def get_due_pending(self, now: datetime | None = None, limit: int = 50) -> list[FeedbackResult]:
        def query() -> list[FeedbackResult]:
            current = (now or datetime.now(UTC)).isoformat()
            raw = (
                self._client.table("customer_feedback")
                .select("*")
                .eq("status", "pending")
                .lte("scheduled_for", current)
                .order("scheduled_for", desc=False)
                .limit(limit)
                .execute()
                .data
            )
            return [FeedbackResult.model_validate(row) for row in raw]
        return await asyncio.to_thread(query)

    async def claim_feedback(self, feedback_id: UUID, new_scheduled_for: datetime, now: datetime | None = None) -> bool:
        def query() -> bool:
            current = (now or datetime.now(UTC)).isoformat()
            res = (
                self._client.table("customer_feedback")
                .update({
                    "scheduled_for": new_scheduled_for.isoformat(),
                    "updated_at": current,
                })
                .eq("id", str(feedback_id))
                .eq("status", "pending")
                .lte("scheduled_for", current)
                .execute()
            )
            return bool(res.data)
        return await asyncio.to_thread(query)
