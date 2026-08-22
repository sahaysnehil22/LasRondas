from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import FulfillmentType, OrderStatus, PaymentStatus, ReservationStatus, Rubro
from app.models.whatsapp import IncomingMessageType, IncomingWhatsAppMessage, NormalizedWebhookEvent
from app.repositories.cart import InMemoryCartRepository
from app.repositories.feedback import InMemoryFeedbackRepository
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
from app.services.feedback import FeedbackService
from app.services.jobs import InMemoryBackgroundJobQueue
from app.services.menu import MenuService
from app.services.operational import OperationalService
from app.services.orders import OrderService
from app.services.payments import PaymentService
from app.services.reservations import ReservationService
from app.services.webhook_processor import WebhookProcessor


class DummyWhatsAppSender:
    def __init__(self):
        self.sent = []

    async def send_text(self, *, to: str, body: str):
        from app.models.whatsapp import SentMessageResult
        res = SentMessageResult(message_id=f"msg-{uuid4()}")
        self.sent.append({"to": to, "body": body})
        return res


@pytest.fixture
def e2e_setup():
    settings = Settings(
        timezone="America/Lima",
        max_cart_item_quantity=20,
        yape_number="999888777",
        order_change_window_minutes=15,
        delivery_fee_cevicheria=Decimal("5.00"),
    )
    whatsapp_repo = InMemoryWhatsAppRepository()
    menu_repo = InMemoryMenuRepository()
    cart_repo = InMemoryCartRepository()
    orders_repo = InMemoryOrderRepository()
    payments_repo = InMemoryPaymentRepository()
    reservations_repo = InMemoryReservationRepository()
    status_repo = InMemoryOperationalStatusRepository()
    escalation_repo = InMemoryEscalationRepository()
    feedback_repo = InMemoryFeedbackRepository()

    sender = DummyWhatsAppSender()
    job_queue = InMemoryBackgroundJobQueue()

    menu_svc = MenuService(menu_repo)
    cart_svc = CartService(carts=cart_repo, menu=menu_svc, sessions=whatsapp_repo, max_quantity=20)

    operational_svc = OperationalService(
        status_repository=status_repo,
        escalation_repository=escalation_repo,
        menu_service=menu_svc,
        settings=settings,
        sender=sender,
    )

    feedback_svc = FeedbackService(
        feedback_repository=feedback_repo,
        job_queue=job_queue,
        operational_service=operational_svc,
        sender=sender,
        settings=settings,
        feedback_delay_seconds=0.0,
    )

    order_svc = OrderService(
        carts=cart_svc,
        cart_repository=cart_repo,
        menu=menu_svc,
        orders=orders_repo,
        change_window_minutes=15,
        delivery_fee=Decimal("5.00"),
        feedback_service=feedback_svc,
    )

    payment_svc = PaymentService(
        payments=payments_repo,
        orders=orders_repo,
        order_service=order_svc,
        settings=settings,
    )

    res_svc = ReservationService(
        reservations=reservations_repo,
        settings=settings,
    )

    processor = WebhookProcessor(
        events=whatsapp_repo,
        customers=whatsapp_repo,
        conversation=None,
        sender=sender,
        payment_service=payment_svc,
        feedback_service=feedback_svc,
    )

    return {
        "settings": settings,
        "menu_svc": menu_svc,
        "cart_svc": cart_svc,
        "order_svc": order_svc,
        "payment_svc": payment_svc,
        "res_svc": res_svc,
        "operational_svc": operational_svc,
        "feedback_svc": feedback_svc,
        "processor": processor,
        "whatsapp_repo": whatsapp_repo,
        "orders_repo": orders_repo,
        "payments_repo": payments_repo,
        "reservations_repo": reservations_repo,
        "escalation_repo": escalation_repo,
        "feedback_repo": feedback_repo,
        "sender": sender,
    }


@pytest.mark.asyncio
async def test_e2e_flow_1_order(e2e_setup):
    """FLOW 1 — ORDER: Cart -> Checkout -> Order Creation -> Verification."""
    cart_svc: CartService = e2e_setup["cart_svc"]
    order_svc: OrderService = e2e_setup["order_svc"]
    menu_svc: MenuService = e2e_setup["menu_svc"]
    orders_repo: InMemoryOrderRepository = e2e_setup["orders_repo"]
    customer_id = uuid4()

    items = await menu_svc.search_menu("Ceviche", Rubro.CEVICHERIA)
    item = items[0]

    await cart_svc.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(
            fulfillment_type=FulfillmentType.PICKUP,
            menu_item_id=item.id,
            quantity=2,
            selected_option_ids=[],
        ),
    )

    order = await order_svc.create_order(
        customer_id=customer_id,
        request=CreateOrderInput(
            customer_name="E2E Customer",
            customer_phone="+51900111222",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="e2e-order-idempotency-1",
        ),
    )


    assert order.id is not None
    assert order.customer_id == customer_id
    assert order.status == OrderStatus.CONFIRMED

    # Verify single order stored in repo
    latest = await orders_repo.latest(customer_id=customer_id)
    assert latest is not None
    assert latest.id == order.id



@pytest.mark.asyncio
async def test_e2e_flow_2_payment(e2e_setup):
    """FLOW 2 — PAYMENT: Order -> Instructions -> Proof Submission -> Staff Approval."""
    cart_svc: CartService = e2e_setup["cart_svc"]
    order_svc: OrderService = e2e_setup["order_svc"]
    menu_svc: MenuService = e2e_setup["menu_svc"]
    payment_svc: PaymentService = e2e_setup["payment_svc"]
    customer_id = uuid4()

    items = await menu_svc.search_menu("Ceviche", Rubro.CEVICHERIA)
    await cart_svc.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(
            fulfillment_type=FulfillmentType.PICKUP,
            menu_item_id=items[0].id,
            quantity=1,
            selected_option_ids=[],
        ),
    )
    order = await order_svc.create_order(
        customer_id=customer_id,
        request=CreateOrderInput(
            customer_name="Payment User",
            customer_phone="+51900333444",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="e2e-order-idempotency-2",
        ),
    )

    # 1. Get payment instructions
    instructions = await payment_svc.get_payment_instructions()
    assert instructions.available is True

    # 2. Submit payment proof
    proof = await payment_svc.submit_payment_proof(
        customer_id=customer_id,
        order_id=order.id,
        proof_media_id="media-proof-123",
        proof_media_path="whatsapp_media/media-proof-123",
    )
    assert proof.status == PaymentStatus.PENDING_STAFF_APPROVAL

    # 3. Staff approves payment
    approved = await payment_svc.approve_payment(payment_id=proof.payment_id, reviewed_by="admin_staff")
    assert approved.status == PaymentStatus.APPROVED


@pytest.mark.asyncio
async def test_e2e_flow_3_reservation(e2e_setup):
    """FLOW 3 — RESERVATION: Request -> Under Review -> Staff Confirmation."""
    res_svc: ReservationService = e2e_setup["res_svc"]
    customer_id = uuid4()

    target = datetime.now(UTC)
    date_str = target.strftime("%Y-%m-%d")

    # Request reservation
    res = await res_svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name="Reservation Customer",
            customer_phone="+51900555666",
            reservation_date=date_str,
            reservation_time="20:30",
            party_size=4,
            rubro=Rubro.CARNES,
        ),
    )
    assert res.status == ReservationStatus.REQUESTED

    # Staff confirms reservation
    confirmed = await res_svc.confirm_reservation(reservation_id=res.id, reviewed_by="staff_user")
    assert confirmed.status == ReservationStatus.CONFIRMED


@pytest.mark.asyncio
async def test_e2e_flow_4_sold_out(e2e_setup):
    """FLOW 4 — SOLD OUT: Add item to cart -> Staff marks unavailable -> Checkout revalidation fails."""
    cart_svc: CartService = e2e_setup["cart_svc"]
    order_svc: OrderService = e2e_setup["order_svc"]
    menu_svc: MenuService = e2e_setup["menu_svc"]
    operational_svc: OperationalService = e2e_setup["operational_svc"]
    customer_id = uuid4()

    items = await menu_svc.search_menu("Ceviche", Rubro.CEVICHERIA)
    item = items[0]

    # Add available item to cart
    await cart_svc.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(
            fulfillment_type=FulfillmentType.PICKUP,
            menu_item_id=item.id,
            quantity=1,
            selected_option_ids=[],
        ),
    )

    # Staff marks item unavailable (sold out)
    await operational_svc.mark_item_unavailable(item.id)

    # Checkout must revalidate and reject order creation
    with pytest.raises(ValueError) as exc_info:
        await order_svc.create_order(
            customer_id=customer_id,
            request=CreateOrderInput(
                customer_name="Sold Out User",
                customer_phone="+51900777888",
                fulfillment_type=FulfillmentType.PICKUP,
                confirmed=True,
                idempotency_key="e2e-order-idempotency-4",
            ),
        )
    assert "no longer available" in str(exc_info.value)


@pytest.mark.asyncio
async def test_e2e_flow_5_feedback_high_rating(e2e_setup):
    """FLOW 5 — FEEDBACK: Order delivered -> Feedback request -> Rating 5 (No escalation)."""
    cart_svc: CartService = e2e_setup["cart_svc"]
    order_svc: OrderService = e2e_setup["order_svc"]
    menu_svc: MenuService = e2e_setup["menu_svc"]
    feedback_svc: FeedbackService = e2e_setup["feedback_svc"]
    escalation_repo: InMemoryEscalationRepository = e2e_setup["escalation_repo"]
    customer_id = uuid4()

    items = await menu_svc.search_menu("Ceviche", Rubro.CEVICHERIA)
    await cart_svc.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(
            fulfillment_type=FulfillmentType.PICKUP,
            menu_item_id=items[0].id,
            quantity=1,
            selected_option_ids=[],
        ),
    )
    order = await order_svc.create_order(
        customer_id=customer_id,
        request=CreateOrderInput(
            customer_name="Happy Customer",
            customer_phone="+51900999000",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="e2e-order-idempotency-5",
        ),
    )

    # Transition order state machine to PICKED_UP
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.PREPARING)
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.READY_FOR_PICKUP)
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.PICKED_UP)

    # Process rating 5
    res = await feedback_svc.process_incoming_feedback(customer_id=customer_id, text="5")
    assert res.handled is True
    assert res.feedback.rating == 5
    assert len(await escalation_repo.list_by_status()) == 0


@pytest.mark.asyncio
async def test_e2e_flow_6_low_rating_escalation(e2e_setup):
    """FLOW 6 — LOW RATING: Order delivered -> Feedback request -> Rating 2 -> Escalation created."""
    cart_svc: CartService = e2e_setup["cart_svc"]
    order_svc: OrderService = e2e_setup["order_svc"]
    menu_svc: MenuService = e2e_setup["menu_svc"]
    feedback_svc: FeedbackService = e2e_setup["feedback_svc"]
    escalation_repo: InMemoryEscalationRepository = e2e_setup["escalation_repo"]
    customer_id = uuid4()

    items = await menu_svc.search_menu("Ceviche", Rubro.CEVICHERIA)
    await cart_svc.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(
            fulfillment_type=FulfillmentType.PICKUP,
            menu_item_id=items[0].id,
            quantity=1,
            selected_option_ids=[],
        ),
    )
    order = await order_svc.create_order(
        customer_id=customer_id,
        request=CreateOrderInput(
            customer_name="Unhappy Customer",
            customer_phone="+51900888999",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="e2e-order-idempotency-6",
        ),
    )

    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.PREPARING)
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.READY_FOR_PICKUP)
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.PICKED_UP)

    res = await feedback_svc.process_incoming_feedback(customer_id=customer_id, text="2")
    assert res.handled is True
    assert res.feedback.rating == 2

    # Check escalation created
    escs = await escalation_repo.list_by_status()
    assert len(escs) == 1
    assert escs[0].customer_id == customer_id



@pytest.mark.asyncio
async def test_e2e_flow_7_duplicate_webhook(e2e_setup):
    """FLOW 7 — DUPLICATE WEBHOOK: Send same webhook twice, verify exact idempotency."""
    processor: WebhookProcessor = e2e_setup["processor"]

    now = datetime.now(UTC)
    incoming = IncomingWhatsAppMessage(
        event_id="meta-evt-dup-100",
        whatsapp_id="51999888999",
        message_type=IncomingMessageType.TEXT,
        customer_name="Dup Customer",
        text="Hola",
        occurred_at=now,
    )
    event = NormalizedWebhookEvent(
        provider="meta_whatsapp",
        incoming_message=incoming,
    )


    # First event processing claims event
    claimed1 = await processor.process(event)
    assert claimed1 is True

    # Duplicate event processing returns False and skips processing
    claimed2 = await processor.process(event)
    assert claimed2 is False
