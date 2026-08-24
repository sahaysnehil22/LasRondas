import asyncio
from typing import Any, Protocol
from uuid import UUID

from app.schemas.reporting import ReportingSyncLogResult


class ReportingRepository(Protocol):
    async def get(self, entity_type: str, entity_id: UUID) -> ReportingSyncLogResult | None: ...
    async def upsert(self, sync_log: ReportingSyncLogResult) -> ReportingSyncLogResult: ...
    async def list_failed(self) -> list[ReportingSyncLogResult]: ...


class InMemoryReportingRepository(ReportingRepository):
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.logs: dict[tuple[str, UUID], ReportingSyncLogResult] = {}

    async def get(self, entity_type: str, entity_id: UUID) -> ReportingSyncLogResult | None:
        async with self._lock:
            log = self.logs.get((entity_type, entity_id))
            return log.model_copy(deep=True) if log else None

    async def upsert(self, sync_log: ReportingSyncLogResult) -> ReportingSyncLogResult:
        async with self._lock:
            key = (sync_log.entity_type, sync_log.entity_id)
            self.logs[key] = sync_log.model_copy(deep=True)
            return sync_log.model_copy(deep=True)

    async def list_failed(self) -> list[ReportingSyncLogResult]:
        async with self._lock:
            failed = [l for l in self.logs.values() if l.status == "failed"]
            return [l.model_copy(deep=True) for l in sorted(failed, key=lambda x: x.created_at, reverse=True)]


class SupabaseReportingRepository(ReportingRepository):
    def __init__(self, client: Any) -> None:
        self._client = client

    async def get(self, entity_type: str, entity_id: UUID) -> ReportingSyncLogResult | None:
        def query() -> ReportingSyncLogResult | None:
            res = (
                self._client.table("reporting_sync_log")
                .select("*")
                .eq("entity_type", entity_type)
                .eq("entity_id", str(entity_id))
                .maybe_single()
                .execute()
            )
            raw = res.data if res else None
            return ReportingSyncLogResult.model_validate(raw) if raw else None

        return await asyncio.to_thread(query)

    async def upsert(self, sync_log: ReportingSyncLogResult) -> ReportingSyncLogResult:
        def save() -> ReportingSyncLogResult:
            data = sync_log.model_dump(mode="json")
            res = (
                self._client.table("reporting_sync_log")
                .upsert(data, on_conflict="entity_type,entity_id")
                .execute()
            )
            return ReportingSyncLogResult.model_validate(res.data[0])
        return await asyncio.to_thread(save)

    async def list_failed(self) -> list[ReportingSyncLogResult]:
        def query() -> list[ReportingSyncLogResult]:
            raw = (
                self._client.table("reporting_sync_log")
                .select("*")
                .eq("status", "failed")
                .order("created_at", desc=True)
                .execute()
                .data
            )
            return [ReportingSyncLogResult.model_validate(row) for row in raw]
        return await asyncio.to_thread(query)
