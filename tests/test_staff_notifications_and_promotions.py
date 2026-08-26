from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import FulfillmentType, PaymentStatus, ReservationStatus, Rubro
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.operational import (
    InMemoryEscalationRepository,
    InMemoryOperationalStatusRepository,
)
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.payments import InMemoryPaymentRepository
from app.repositories.reservations import InMemoryReservationRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import CartAddItemInput
from app.schemas.orders import CreateOrderInput
from app.schemas.reservations import CreateReservationInput
from app.services.cart import CartService
from app.services.conversation import SYSTEM_INSTRUCTIONS
from app.services.menu import MenuService
from app.services.operational import OperationalService
from app.services.orders import OrderService
from app.services.payments import PaymentService
from app.services.promotions import PromotionService
from app.services.reservations import ReservationService
from app.services.whatsapp import SendResult, WhatsAppSendError


class MockWhatsAppSender:
    def __init__(self, fail: bool = False) -> None:
        self.sent_messages: list[dict[str, str]] = []
        self.fail = fail

    async def send_text(self, *, to: str, body: str) -> SendResult:
        if self.fail:
            raise WhatsAppSendError("Network failure")
        self.sent_messages.append({"to": to, "body": body})
        return SendResult(message_id=str(uuid4()))


def test_staff_whatsapp_recipient_settings():
    settings = Settings(STAFF_WHATSAPP_RECIPIENT="+51999888777")
    assert settings.effective_staff_whatsapp_recipient == "51999888777"

    settings_fallback = Settings(STAFF_WHATSAPP_RECIPIENT=None, WHATSAPP_ADMIN_RECIPIENT="51911222333")
    assert settings_fallback.effective_staff_whatsapp_recipient == "51911222333"



@pytest.mark.asyncio
async def test_promotions_service_returns_empty_by_default():
    promo_service = PromotionService()
    promos = await promo_service.list_active_promotions(Rubro.CEVICHERIA)
    assert promos == []
    assert "reservas y promociones se coordinan directamente con el personal" in SYSTEM_INSTRUCTIONS


@pytest.mark.asyncio
async def test_staff_notification_on_payment_proof_submission():
    settings = Settings(STAFF_WHATSAPP_RECIPIENT="+51999888777")
    sender = MockWhatsAppSender()
    menu = MenuService(InMemoryMenuRepository())
    sessions = InMemoryWhatsAppRepository()
    carts = InMemoryCartRepository()
    orders_repo = InMemoryOrderRepository()
    payments_repo = InMemoryPaymentRepository()

    customer = await sessions.upsert_customer(whatsapp_id="51955169886", customer_name="Juan Perez", metadata={})
    assert customer.id

    cart_service = CartService(carts=carts, menu=menu, sessions=sessions, max_quantity=10)
    order_service = OrderService(carts=cart_service, cart_repository=carts, menu=menu, orders=orders_repo, change_window_minutes=5)
    payment_service = PaymentService(payments=payments_repo, orders=orders_repo, order_service=order_service, settings=settings, sender=sender)

    item = await menu.get_menu_item("Ceviche de pescado")
    await cart_service.add_item(customer_id=customer.id, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    order = await order_service.create_order(customer_id=customer.id, request=CreateOrderInput(customer_name="Juan Perez", customer_phone="51955169886", fulfillment_type=FulfillmentType.PICKUP, idempotency_key=str(uuid4()), confirmed=True))

    proof = await payment_service.submit_payment_proof(customer_id=customer.id, order_id=order.id, proof_media_id="media-123")
    assert proof.status is PaymentStatus.PENDING_STAFF_APPROVAL
    assert len(sender.sent_messages) == 1
    assert sender.sent_messages[0]["to"] == "51999888777"
    assert "ALERTA PAGO" in sender.sent_messages[0]["body"]


@pytest.mark.asyncio
async def test_staff_notification_failure_does_not_break_payment_submission():
    settings = Settings(STAFF_WHATSAPP_RECIPIENT="+51999888777")
    sender = MockWhatsAppSender(fail=True)  # WhatsApp sender fails
    menu = MenuService(InMemoryMenuRepository())
    sessions = InMemoryWhatsAppRepository()
    carts = InMemoryCartRepository()
    orders_repo = InMemoryOrderRepository()
    payments_repo = InMemoryPaymentRepository()

    customer = await sessions.upsert_customer(whatsapp_id="51955169886", customer_name="Juan Perez", metadata={})
    assert customer.id

    cart_service = CartService(carts=carts, menu=menu, sessions=sessions, max_quantity=10)
    order_service = OrderService(carts=cart_service, cart_repository=carts, menu=menu, orders=orders_repo, change_window_minutes=5)
    payment_service = PaymentService(payments=payments_repo, orders=orders_repo, order_service=order_service, settings=settings, sender=sender)

    item = await menu.get_menu_item("Ceviche de pescado")
    await cart_service.add_item(customer_id=customer.id, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    order = await order_service.create_order(customer_id=customer.id, request=CreateOrderInput(customer_name="Juan Perez", customer_phone="51955169886", fulfillment_type=FulfillmentType.PICKUP, idempotency_key=str(uuid4()), confirmed=True))

    # Payment submission succeeds even when WhatsApp notification fails
    proof = await payment_service.submit_payment_proof(customer_id=customer.id, order_id=order.id, proof_media_id="media-123")
    assert proof.status is PaymentStatus.PENDING_STAFF_APPROVAL


@pytest.mark.asyncio
async def test_staff_notification_on_reservation_creation():
    settings = Settings(STAFF_WHATSAPP_RECIPIENT="+51999888777")
    sender = MockWhatsAppSender()
    reservation_repo = InMemoryReservationRepository()
    reservation_service = ReservationService(reservations=reservation_repo, settings=settings, sender=sender)

    req = CreateReservationInput(
        rubro=Rubro.CEVICHERIA,
        customer_name="Carlos Gomez",
        customer_phone="999333444",
        reservation_date="2026-12-25",
        reservation_time="14:00",
        party_size=4,
        idempotency_key=str(uuid4()),
    )
    res = await reservation_service.create_reservation(customer_id=uuid4(), request=req)
    assert res.status is ReservationStatus.REQUESTED
    assert len(sender.sent_messages) == 1
    assert sender.sent_messages[0]["to"] == "51999888777"
    assert "ALERTA RESERVA" in sender.sent_messages[0]["body"]
    assert "Carlos Gomez" in sender.sent_messages[0]["body"]


@pytest.mark.asyncio
async def test_staff_notification_on_escalation():
    settings = Settings(STAFF_WHATSAPP_RECIPIENT="+51999888777")
    sender = MockWhatsAppSender()
    op_service = OperationalService(
        status_repository=InMemoryOperationalStatusRepository(),
        escalation_repository=InMemoryEscalationRepository(),
        menu_service=MenuService(InMemoryMenuRepository()),
        settings=settings,
        sender=sender,
    )

    customer_id = uuid4()
    assistance = await op_service.request_staff_assistance(customer_id=customer_id, reason="Cliente solicita hablar con el dueño")
    assert assistance.notification_sent is True
    assert len(sender.sent_messages) == 1
    assert sender.sent_messages[0]["to"] == "51999888777"
    assert "ALERTA STAFF" in sender.sent_messages[0]["body"]

