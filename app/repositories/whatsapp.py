import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID, uuid4

from app.models.domain import Customer


class WebhookEventRepository(Protocol):
    async def claim_event(self, *, provider: str, event_id: str, payload: Mapping[str, object]) -> bool: ...

    async def mark_event_processed(self, *, provider: str, event_id: str) -> None: ...

    async def mark_event_failed(self, *, provider: str, event_id: str) -> None: ...


class CustomerSessionRepository(Protocol):
    async def upsert_customer(
        self, *, whatsapp_id: str, customer_name: str | None, metadata: Mapping[str, object]
    ) -> Customer: ...

    async def get_customer(self, customer_id: UUID) -> Customer | None: ...

    async def get_or_create_session(self, *, customer_id: UUID) -> dict[str, object]: ...

    async def update_session(self, *, customer_id: UUID, changes: Mapping[str, object]) -> dict[str, object]: ...


class InMemoryWhatsAppRepository(WebhookEventRepository, CustomerSessionRepository):
    """Test/dev repository with the same idempotency semantics as the database implementation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self.events: dict[tuple[str, str], dict[str, object]] = {}
        self.customers: dict[str, Customer] = {}
        self.sessions: dict[UUID, dict[str, object]] = {}

    async def claim_event(self, *, provider: str, event_id: str, payload: Mapping[str, object]) -> bool:
        async with self._lock:
            key = (provider, event_id)
            if key in self.events:
                return False
            self.events[key] = {"payload": dict(payload), "processing_status": "processing"}
            return True

    async def mark_event_processed(self, *, provider: str, event_id: str) -> None:
        self.events[(provider, event_id)]["processing_status"] = "processed"

    async def mark_event_failed(self, *, provider: str, event_id: str) -> None:
        self.events[(provider, event_id)]["processing_status"] = "failed"

    async def upsert_customer(
        self, *, whatsapp_id: str, customer_name: str | None, metadata: Mapping[str, object]
    ) -> Customer:
        now = datetime.now(UTC)
        existing = self.customers.get(whatsapp_id)
        if existing is None:
            customer = Customer(
                id=uuid4(),
                whatsapp_id=whatsapp_id,
                phone_number=whatsapp_id,
                display_name=customer_name,
                created_at=now,
                updated_at=now,
            )
        else:
            customer = existing.model_copy(update={
                "display_name": customer_name or existing.display_name,
                "updated_at": now,
            })
        self.customers[whatsapp_id] = customer
        return customer

    async def get_customer(self, customer_id: UUID) -> Customer | None:
        async with self._lock:
            return next((c for c in self.customers.values() if c.id == customer_id), None)

    async def get_or_create_session(self, *, customer_id: UUID) -> dict[str, object]:
        return self.sessions.setdefault(
            customer_id,
            {"customer_id": customer_id, "active_rubro": None, "active_cart_id": None,
             "explicit_selected_rubro": None, "conversation_state": "idle", "context": {}},
        )

    async def update_session(self, *, customer_id: UUID, changes: Mapping[str, object]) -> dict[str, object]:
        session = await self.get_or_create_session(customer_id=customer_id)
        session.update(changes)
        return session


class SupabaseWhatsAppRepository(WebhookEventRepository, CustomerSessionRepository):
    """Supabase adapter. Each synchronous provider call is isolated from the async request loop."""

    def __init__(self, client: object) -> None:
        self._client = client

    async def claim_event(self, *, provider: str, event_id: str, payload: Mapping[str, object]) -> bool:
        def insert() -> bool:
            try:
                self._client.table("webhook_events").insert({
                    "provider": provider, "event_id": event_id, "payload": dict(payload),
                    "processing_status": "processing",
                }).execute()
                return True
            except Exception as exc:  # PostgREST exposes conflict details inconsistently by version.
                if "23505" in str(exc) or "duplicate key" in str(exc).lower():
                    return False
                raise
        return await asyncio.to_thread(insert)

    async def _set_event_status(self, *, provider: str, event_id: str, status: str) -> None:
        await asyncio.to_thread(
            lambda: self._client.table("webhook_events").update({
                "processing_status": status,
                "processed_at": datetime.now(UTC).isoformat(),
            }).eq("provider", provider).eq("event_id", event_id).execute()
        )

    async def mark_event_processed(self, *, provider: str, event_id: str) -> None:
        await self._set_event_status(provider=provider, event_id=event_id, status="processed")

    async def mark_event_failed(self, *, provider: str, event_id: str) -> None:
        await self._set_event_status(provider=provider, event_id=event_id, status="failed")

    async def upsert_customer(
        self, *, whatsapp_id: str, customer_name: str | None, metadata: Mapping[str, object]
    ) -> Customer:
        def persist() -> Customer:
            resp = self._client.table("customers").select("*").eq("whatsapp_id", whatsapp_id).maybe_single().execute()
            existing = resp.data if resp is not None else None
            data = {
                "whatsapp_id": whatsapp_id, "phone_number": whatsapp_id, "metadata": dict(metadata),
                "updated_at": datetime.now(UTC).isoformat(),
            }
            if customer_name:
                data["display_name"] = customer_name
            if existing:
                row = self._client.table("customers").update(data).eq("id", existing["id"]).execute().data[0]
            else:
                row = self._client.table("customers").insert(data).execute().data[0]
            return Customer.model_validate(row)
        return await asyncio.to_thread(persist)

    async def get_customer(self, customer_id: UUID) -> Customer | None:
        def query() -> Customer | None:
            resp = self._client.table("customers").select("*").eq("id", str(customer_id)).maybe_single().execute()
            return Customer.model_validate(resp.data) if (resp and resp.data) else None
        return await asyncio.to_thread(query)

    async def get_or_create_session(self, *, customer_id: UUID) -> dict[str, object]:
        def persist() -> dict[str, object]:
            resp = self._client.table("sessions").select("*").eq("customer_id", str(customer_id)).maybe_single().execute()
            existing = resp.data if resp is not None else None
            if existing:
                return existing
            return self._client.table("sessions").insert({"customer_id": str(customer_id)}).execute().data[0]
        return await asyncio.to_thread(persist)


    async def update_session(self, *, customer_id: UUID, changes: Mapping[str, object]) -> dict[str, object]:
        await self.get_or_create_session(customer_id=customer_id)
        data = {**changes, "updated_at": datetime.now(UTC).isoformat()}
        return await asyncio.to_thread(
            lambda: self._client.table("sessions").update(data).eq("customer_id", str(customer_id)).execute().data[0]
        )

