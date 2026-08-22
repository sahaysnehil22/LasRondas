import asyncio
from datetime import UTC, datetime
from typing import Any, Protocol
from uuid import UUID

from app.models.domain import EscalationStatus
from app.schemas.operational import EscalationResult


class OperationalStatusRepository(Protocol):
    async def get_status(self) -> dict: ...
    async def update_status(self, changes: dict) -> dict: ...


class EscalationRepository(Protocol):
    async def create(self, escalation: EscalationResult) -> EscalationResult: ...
    async def get(self, escalation_id: UUID) -> EscalationResult | None: ...
    async def get_by_idempotency(self, customer_id: UUID, idempotency_key: str) -> EscalationResult | None: ...
    async def list_by_status(self, status: EscalationStatus | None = None) -> list[EscalationResult]: ...
    async def update(self, escalation: EscalationResult) -> EscalationResult: ...


class InMemoryOperationalStatusRepository(OperationalStatusRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._state = {
            "busy_mode": False,
            "estimated_delay_minutes": 60,
            "updated_at": datetime.now(UTC),
            "updated_by": "system",
        }

    async def get_status(self) -> dict:
        async with self._lock:
            return dict(self._state)

    async def update_status(self, changes: dict) -> dict:
        async with self._lock:
            self._state.update(changes)
            self._state["updated_at"] = datetime.now(UTC)
            return dict(self._state)


class SupabaseOperationalStatusRepository(OperationalStatusRepository):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def get_status(self) -> dict:
        def query() -> dict:
            raw = (
                self._client.table("business_config")
                .select("*")
                .eq("key", "busy_mode")
                .maybe_single()
                .execute()
                .data
            )
            if raw and isinstance(raw.get("value"), dict):
                val = raw["value"]
                return {
                    "busy_mode": bool(val.get("enabled", False)),
                    "estimated_delay_minutes": int(val.get("estimated_delay_minutes", 60)),
                    "updated_at": datetime.fromisoformat(raw.get("updated_at") or datetime.now(UTC).isoformat()),
                    "updated_by": raw.get("updated_by"),
                }
            return {
                "busy_mode": False,
                "estimated_delay_minutes": 60,
                "updated_at": datetime.now(UTC),
                "updated_by": "system",
            }
        return await asyncio.to_thread(query)

    async def update_status(self, changes: dict) -> dict:
        def update() -> dict:
            now_iso = datetime.now(UTC).isoformat()
            val = {
                "enabled": changes.get("busy_mode", False),
                "estimated_delay_minutes": changes.get("estimated_delay_minutes", 60),
            }
            data = {
                "key": "busy_mode",
                "value": val,
                "updated_at": now_iso,
                "updated_by": changes.get("updated_by", "staff"),
            }
            self._client.table("business_config").upsert(data).execute()
            return {
                "busy_mode": val["enabled"],
                "estimated_delay_minutes": val["estimated_delay_minutes"],
                "updated_at": datetime.now(UTC),
                "updated_by": data["updated_by"],
            }
        return await asyncio.to_thread(update)


class InMemoryEscalationRepository(EscalationRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.escalations: dict[UUID, EscalationResult] = {}

    async def create(self, escalation: EscalationResult) -> EscalationResult:
        async with self._lock:
            if escalation.idempotency_key and escalation.customer_id:
                existing = next(
                    (
                        e for e in self.escalations.values()
                        if e.customer_id == escalation.customer_id and e.idempotency_key == escalation.idempotency_key
                    ),
                    None,
                )
                if existing:
                    return existing.model_copy(deep=True)
            self.escalations[escalation.id] = escalation.model_copy(deep=True)
            return escalation.model_copy(deep=True)

    async def get(self, escalation_id: UUID) -> EscalationResult | None:
        async with self._lock:
            esc = self.escalations.get(escalation_id)
            return esc.model_copy(deep=True) if esc else None

    async def get_by_idempotency(self, customer_id: UUID, idempotency_key: str) -> EscalationResult | None:
        async with self._lock:
            match = next(
                (
                    e for e in self.escalations.values()
                    if e.customer_id == customer_id and e.idempotency_key == idempotency_key
                ),
                None,
            )
            return match.model_copy(deep=True) if match else None

    async def list_by_status(self, status: EscalationStatus | None = None) -> list[EscalationResult]:
        async with self._lock:
            matches = [e for e in self.escalations.values() if status is None or e.status == status]
            return [e.model_copy(deep=True) for e in sorted(matches, key=lambda x: x.created_at, reverse=True)]

    async def update(self, escalation: EscalationResult) -> EscalationResult:
        async with self._lock:
            self.escalations[escalation.id] = escalation.model_copy(deep=True)
            return escalation.model_copy(deep=True)


class SupabaseEscalationRepository(EscalationRepository):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def create(self, escalation: EscalationResult) -> EscalationResult:
        def query() -> EscalationResult:
            data = escalation.model_dump(mode="json")
            response = self._client.table("escalations").insert(data).execute()
            return EscalationResult.model_validate(response.data[0])
        return await asyncio.to_thread(query)

    async def get(self, escalation_id: UUID) -> EscalationResult | None:
        def query() -> EscalationResult | None:
            response = self._client.table("escalations").select("*").eq("id", str(escalation_id)).execute()
            return EscalationResult.model_validate(response.data[0]) if response.data else None
        return await asyncio.to_thread(query)

    async def get_by_idempotency(self, customer_id: UUID, idempotency_key: str) -> EscalationResult | None:
        def query() -> EscalationResult | None:
            response = (
                self._client.table("escalations")
                .select("*")
                .eq("customer_id", str(customer_id))
                .eq("idempotency_key", idempotency_key)
                .maybe_single()
                .execute()
            )
            return EscalationResult.model_validate(response.data) if response.data else None
        return await asyncio.to_thread(query)

    async def list_by_status(self, status: EscalationStatus | None = None) -> list[EscalationResult]:
        def query() -> list[EscalationResult]:
            req = self._client.table("escalations").select("*").order("created_at", desc=True)
            if status:
                req = req.eq("status", status.value)
            return [EscalationResult.model_validate(row) for row in req.execute().data]
        return await asyncio.to_thread(query)

    async def update(self, escalation: EscalationResult) -> EscalationResult:
        def query() -> EscalationResult:
            data = escalation.model_dump(mode="json")
            response = self._client.table("escalations").update(data).eq("id", str(escalation.id)).execute()
            return EscalationResult.model_validate(response.data[0])
        return await asyncio.to_thread(query)

