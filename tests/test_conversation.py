import json
from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.models.conversation import AssistantTurn, ChatMessage, ToolCall
from app.models.domain import Customer, Rubro
from app.models.whatsapp import IncomingMessageType, IncomingWhatsAppMessage, NormalizedWebhookEvent
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.services.business_hours import BusinessHoursService
from app.services.cart import CartService
from app.services.conversation import MAX_ROUNDS_FALLBACK, SAFE_FALLBACK, ConversationOrchestrator
from app.services.groq import GroqProviderError
from app.services.menu import MenuService
from app.services.rubro_resolution import RubroResolver
from app.services.webhook_processor import WebhookProcessor
from app.services.whatsapp import SendResult
from app.tools.menu import MenuToolOperations
from app.tools.registry import (
    EmptyInput,
    ToolRegistry,
    create_phase4_tool_registry,
)


class FakeProvider:
    def __init__(self, turns: list[AssistantTurn]) -> None:
        self.turns = turns
        self.requests: list[list[ChatMessage]] = []

    async def complete(self, *, messages: Sequence[ChatMessage], tools: list[dict]) -> AssistantTurn:
        self.requests.append(list(messages))
        return self.turns.pop(0)


class FailingProvider:
    async def complete(self, *, messages: Sequence[ChatMessage], tools: list[dict]) -> AssistantTurn:
        raise GroqProviderError("timeout", "timeout")


class CartActionProvider:
    def __init__(self, item_id: str) -> None:
        self.item_id = item_id
        self.calls = 0
        self.cart_item_id: str | None = None

    async def complete(self, *, messages: Sequence[ChatMessage], tools: list[dict]) -> AssistantTurn:
        self.calls += 1
        if self.calls == 1:
            return AssistantTurn(tool_calls=[ToolCall(id="add", name="add_to_cart",
                arguments=f'{{"menu_item_id":"{self.item_id}","quantity":1}}')])
        if self.calls == 2:
            tool_result = json.loads(messages[-1].content or "{}")
            self.cart_item_id = tool_result["data"]["items"][0]["id"]
            return AssistantTurn(tool_calls=[ToolCall(id="update", name="update_cart_item",
                arguments=f'{{"cart_item_id":"{self.cart_item_id}","quantity":2}}')])
        if self.calls == 3:
            assert self.cart_item_id
            return AssistantTurn(tool_calls=[ToolCall(id="remove", name="remove_from_cart",
                arguments=f'{{"cart_item_id":"{self.cart_item_id}"}}')])
        return AssistantTurn(content="Listo, actualicé tu carrito.")


class FakeSender:
    def __init__(self) -> None:
        self.sent: list[tuple[str, str]] = []

    async def send_text(self, *, to: str, body: str) -> SendResult:
        self.sent.append((to, body))
        return SendResult(message_id="wamid.response")

    async def send_media(self, **kwargs):  # pragma: no cover - protocol completeness for this test double.
        raise AssertionError("Not used")


def incoming(text: str = "Hola", event_id: str = "wamid.in") -> IncomingWhatsAppMessage:
    return IncomingWhatsAppMessage(
        event_id=event_id, whatsapp_id="51955169886", message_type=IncomingMessageType.TEXT,
        occurred_at=datetime(2025, 1, 3, 20, tzinfo=UTC), text=text,
    )


def make_orchestrator(provider, *, max_rounds: int = 4, history: int = 6):
    repository = InMemoryWhatsAppRepository()
    operations = MenuToolOperations(MenuService(InMemoryMenuRepository()), BusinessHoursService(), RubroResolver())
    return (
        ConversationOrchestrator(
            provider=provider, tools=create_phase4_tool_registry(operations), menu_operations=operations,
            sessions=repository, max_tool_rounds=max_rounds, max_history_messages=history,
        ), repository,
    )


async def persisted_customer(repository: InMemoryWhatsAppRepository) -> tuple[Customer, dict]:
    customer = await repository.upsert_customer(whatsapp_id="51955169886", customer_name="Ana", metadata={})
    assert customer.id
    return customer, await repository.get_or_create_session(customer_id=customer.id)


@pytest.mark.asyncio
async def test_simple_conversation_returns_final_response_without_tools() -> None:
    provider = FakeProvider([AssistantTurn(content="¡Hola! ¿Cómo te ayudo?")])
    orchestrator, repository = make_orchestrator(provider)
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming(), customer=customer, session=session) == "¡Hola! ¿Cómo te ayudo?"
    assert len(provider.requests) == 1


@pytest.mark.asyncio
async def test_menu_search_tool_result_returns_to_provider_then_final_response() -> None:
    provider = FakeProvider([
        AssistantTurn(tool_calls=[ToolCall(id="call-1", name="search_menu", arguments='{"query":"ceviche"}')]),
        AssistantTurn(content="Tenemos ceviches en la carta."),
    ])
    orchestrator, repository = make_orchestrator(provider)
    customer, session = await persisted_customer(repository)
    reply = await orchestrator.respond(incoming=incoming("¿Tienen ceviche?"), customer=customer, session=session)
    assert reply == "Tenemos ceviches en la carta."
    assert any(message.role == "tool" and "Ceviche de pescado" in (message.content or "") for message in provider.requests[1])


@pytest.mark.asyncio
async def test_multiple_sequential_and_parallel_tool_calls_are_supported() -> None:
    provider = FakeProvider([
        AssistantTurn(tool_calls=[
            ToolCall(id="call-1", name="search_menu", arguments='{"query":"ceviche"}'),
            ToolCall(id="call-2", name="get_menu_categories", arguments='{"rubro":"cevicheria"}'),
        ]),
        AssistantTurn(tool_calls=[ToolCall(id="call-3", name="get_business_status", arguments="{}")] ),
        AssistantTurn(content="Listo."),
    ])
    orchestrator, repository = make_orchestrator(provider)
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming("Consulta"), customer=customer, session=session) == "Listo."
    assert len([message for message in provider.requests[1] if message.role == "tool"]) == 2


@pytest.mark.asyncio
async def test_invalid_and_unknown_tools_are_safe_and_recoverable() -> None:
    provider = FakeProvider([
        AssistantTurn(tool_calls=[ToolCall(id="bad", name="search_menu", arguments='{"query": 3}')]),
        AssistantTurn(tool_calls=[ToolCall(id="unknown", name="sql", arguments="{}")]),
        AssistantTurn(content="¿Qué plato deseas buscar?"),
    ])
    orchestrator, repository = make_orchestrator(provider)
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming("x"), customer=customer, session=session) == "¿Qué plato deseas buscar?"
    assert "invalid_arguments" in (provider.requests[1][-1].content or "")
    assert "unknown_tool" in (provider.requests[2][-1].content or "")


@pytest.mark.asyncio
async def test_tool_execution_failure_and_repeated_failure_are_bounded() -> None:
    registry = ToolRegistry()

    async def broken(_: EmptyInput):
        raise RuntimeError("internal")

    registry.register("broken", "Broken test tool", EmptyInput, broken)
    provider = FakeProvider([
        AssistantTurn(tool_calls=[ToolCall(id="one", name="broken", arguments="{}")]),
        AssistantTurn(tool_calls=[ToolCall(id="two", name="broken", arguments="{}")]),
    ])
    repository = InMemoryWhatsAppRepository()
    operations = MenuToolOperations(MenuService(InMemoryMenuRepository()), BusinessHoursService(), RubroResolver())
    orchestrator = ConversationOrchestrator(provider=provider, tools=registry, menu_operations=operations, sessions=repository, max_tool_rounds=4, max_history_messages=6)
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming(), customer=customer, session=session) == MAX_ROUNDS_FALLBACK


@pytest.mark.asyncio
async def test_max_rounds_provider_failure_and_empty_response_use_safe_fallbacks() -> None:
    calls = [AssistantTurn(tool_calls=[ToolCall(id=str(number), name="get_business_status", arguments="{}")]) for number in range(3)]
    orchestrator, repository = make_orchestrator(FakeProvider(calls), max_rounds=2)
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming(), customer=customer, session=session) == MAX_ROUNDS_FALLBACK
    orchestrator, repository = make_orchestrator(FailingProvider())
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming(), customer=customer, session=session) == SAFE_FALLBACK
    orchestrator, repository = make_orchestrator(FakeProvider([AssistantTurn()]))
    customer, session = await persisted_customer(repository)
    assert await orchestrator.respond(incoming=incoming(), customer=customer, session=session) == SAFE_FALLBACK


@pytest.mark.asyncio
async def test_context_is_bounded_and_rubro_context_is_persisted() -> None:
    provider = FakeProvider([AssistantTurn(content="ok"), AssistantTurn(content="ok")])
    orchestrator, repository = make_orchestrator(provider, history=2)
    customer, session = await persisted_customer(repository)
    assert customer.id
    await repository.update_session(customer_id=customer.id, changes={"context": {"history": [
        {"role": "user", "content": "old 1"}, {"role": "assistant", "content": "old 2"}, {"role": "user", "content": "old 3"},
    ]}})
    session = await repository.get_or_create_session(customer_id=customer.id)
    await orchestrator.respond(incoming=incoming("ceviche", "one"), customer=customer, session=session)
    session = await repository.get_or_create_session(customer_id=customer.id)
    assert session["active_rubro"] == Rubro.CEVICHERIA.value
    assert len(session["context"]["history"]) == 2


@pytest.mark.asyncio
async def test_ambiguous_rubro_and_active_cart_lock_are_respected() -> None:
    provider = FakeProvider([AssistantTurn(content="Elige un rubro."), AssistantTurn(content="Mantengo tu rubro.")])
    orchestrator, repository = make_orchestrator(provider)
    customer, session = await persisted_customer(repository)
    assert customer.id
    await orchestrator.respond(incoming=incoming("Quiero ver el menú", "ambiguous"), customer=customer, session=session)
    assert (await repository.get_or_create_session(customer_id=customer.id))["conversation_state"] == "awaiting_rubro_selection"
    locked = await repository.update_session(customer_id=customer.id, changes={"active_rubro": "cevicheria", "active_cart_id": str(uuid4())})
    await orchestrator.respond(incoming=incoming("picaña", "locked"), customer=customer, session=locked)
    assert (await repository.get_or_create_session(customer_id=customer.id))["active_rubro"] == "cevicheria"


@pytest.mark.asyncio
async def test_webhook_text_integration_sends_once_after_idempotent_claim() -> None:
    provider = FakeProvider([AssistantTurn(content="Hola Ana")])
    orchestrator, repository = make_orchestrator(provider)
    sender = FakeSender()
    processor = WebhookProcessor(repository, repository, orchestrator, sender)
    event = NormalizedWebhookEvent(incoming_message=incoming("Hola", "webhook-id"))
    assert await processor.process(event)
    assert not await processor.process(event)
    assert sender.sent == [("51955169886", "Hola Ana")]


@pytest.mark.asyncio
async def test_conversation_cart_add_update_remove_actions_use_phase5a_tools() -> None:
    repository = InMemoryWhatsAppRepository()
    menu = MenuService(InMemoryMenuRepository())
    operations = MenuToolOperations(menu, BusinessHoursService(), RubroResolver())
    cart_service = CartService(carts=InMemoryCartRepository(), menu=menu, sessions=repository, max_quantity=5)
    customer = await repository.upsert_customer(whatsapp_id="51955169886", customer_name="Ana", metadata={})
    assert customer.id
    item = await menu.get_menu_item("Ceviche de pescado")
    provider = CartActionProvider(str(item.id))
    orchestrator = ConversationOrchestrator(
        provider=provider, tools=create_phase4_tool_registry(operations), menu_operations=operations,
        sessions=repository, max_tool_rounds=5, max_history_messages=6, cart_service=cart_service,
    )

    reply = await orchestrator.respond(incoming=incoming("Agrega y actualiza un ceviche"), customer=customer,
                                       session=await repository.get_or_create_session(customer_id=customer.id))
    assert reply == "Listo, actualicé tu carrito."
    cart = await cart_service.get_active_cart(customer_id=customer.id)
    assert cart is not None and cart.items == []
    assert provider.calls == 4
