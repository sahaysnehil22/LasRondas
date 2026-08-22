import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import FulfillmentType, OrderStatus, Rubro
from app.repositories.cart import InMemoryCartRepository
from app.repositories.feedback import InMemoryFeedbackRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.operational import (
    InMemoryEscalationRepository,
    InMemoryOperationalStatusRepository,
)
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import CartAddItemInput
from app.schemas.feedback import FeedbackStatus
from app.schemas.orders import CreateOrderInput
from app.services.cart import CartService
from app.services.feedback import FeedbackService
from app.services.jobs import InMemoryBackgroundJobQueue
from app.services.menu import MenuService
from app.services.operational import OperationalService
from app.services.orders import OrderService


class MockWhatsAppSender:
    def __init__(self):
        self.sent_messages = []

    async def send_text(self, *, to: str, body: str):
        from app.services.whatsapp import SendResult
        res = SendResult(message_id=f"msg-{uuid4()}")
        self.sent_messages.append({"to": to, "body": body})
        return res


@pytest.fixture
def feedback_setup():
    settings = Settings(timezone="America/Lima", max_cart_item_quantity=20)
    menu_repo = InMemoryMenuRepository()
    menu_svc = MenuService(menu_repo)
    sessions_repo = InMemoryWhatsAppRepository()
    cart_repo = InMemoryCartRepository()
    orders_repo = InMemoryOrderRepository()
    feedback_repo = InMemoryFeedbackRepository()
    status_repo = InMemoryOperationalStatusRepository()
    escalation_repo = InMemoryEscalationRepository()

    sender = MockWhatsAppSender()
    job_queue = InMemoryBackgroundJobQueue()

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

    cart_svc = CartService(carts=cart_repo, menu=menu_svc, sessions=sessions_repo, max_quantity=20)
    order_svc = OrderService(
        carts=cart_svc,
        cart_repository=cart_repo,
        menu=menu_svc,
        orders=orders_repo,
        change_window_minutes=5,
        feedback_service=feedback_svc,
    )

    return {
        "settings": settings,
        "menu_svc": menu_svc,
        "cart_svc": cart_svc,
        "order_svc": order_svc,
        "feedback_svc": feedback_svc,
        "feedback_repo": feedback_repo,
        "escalation_repo": escalation_repo,
        "sender": sender,
        "job_queue": job_queue,
    }


@pytest.mark.asyncio
async def test_feedback_scheduled_on_delivery(feedback_setup):
    cart_svc: CartService = feedback_setup["cart_svc"]
    order_svc: OrderService = feedback_setup["order_svc"]
    menu_svc: MenuService = feedback_setup["menu_svc"]
    feedback_repo: InMemoryFeedbackRepository = feedback_setup["feedback_repo"]
    customer_id = uuid4()

    # Add item and create order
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
            customer_name="Pedro",
            customer_phone="+51999444555",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="order-key-fb-1",
        ),
    )

    # Transition order state machine: CONFIRMED -> PREPARING -> READY_FOR_PICKUP -> PICKED_UP
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.PREPARING)
    await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.READY_FOR_PICKUP)
    delim = await order_svc.transition(customer_id=customer_id, order_id=order.id, target=OrderStatus.PICKED_UP)

    assert delim.status == OrderStatus.PICKED_UP


    # Give in-memory job queue a moment to run task handler
    await asyncio.sleep(0.05)

    fb = await feedback_repo.get_by_order(order.id)
    assert fb is not None
    assert fb.order_id == order.id
    assert fb.customer_id == customer_id
    assert fb.status == FeedbackStatus.REQUESTED


@pytest.mark.asyncio
async def test_low_rating_creates_escalation(feedback_setup):
    feedback_svc: FeedbackService = feedback_setup["feedback_svc"]
    feedback_repo: InMemoryFeedbackRepository = feedback_setup["feedback_repo"]
    escalation_repo: InMemoryEscalationRepository = feedback_setup["escalation_repo"]
    customer_id = uuid4()
    order_id = uuid4()

    # Pre-populate feedback in REQUESTED state
    fb = await feedback_repo.create(
        feedback_svc._repo.create.__self__.logs.get(None) if hasattr(feedback_repo, "logs") else
        type("Fb", (), {})()
    ) if False else None

    from app.schemas.feedback import FeedbackResult
    now = datetime.now(UTC)
    fb = FeedbackResult(
        id=uuid4(),
        order_id=order_id,
        customer_id=customer_id,
        status=FeedbackStatus.REQUESTED,
        created_at=now,
        updated_at=now,
    )
    await feedback_repo.create(fb)

    # Process rating 2
    res = await feedback_svc.process_incoming_feedback(customer_id=customer_id, text="2")
    assert res.handled is True
    assert "Lamentamos mucho" in res.reply_text
    assert res.feedback.rating == 2
    assert res.feedback.status == FeedbackStatus.SUBMITTED
    assert res.feedback.escalation_id is not None

    # Check escalation created
    esc = await escalation_repo.get(res.feedback.escalation_id)
    assert esc is not None
    assert esc.customer_id == customer_id
    assert "2/5" in esc.reason


@pytest.mark.asyncio
async def test_high_rating_does_not_create_escalation(feedback_setup):
    feedback_svc: FeedbackService = feedback_setup["feedback_svc"]
    feedback_repo: InMemoryFeedbackRepository = feedback_setup["feedback_repo"]
    escalation_repo: InMemoryEscalationRepository = feedback_setup["escalation_repo"]
    customer_id = uuid4()
    order_id = uuid4()

    from app.schemas.feedback import FeedbackResult
    now = datetime.now(UTC)
    fb = FeedbackResult(
        id=uuid4(),
        order_id=order_id,
        customer_id=customer_id,
        status=FeedbackStatus.REQUESTED,
        created_at=now,
        updated_at=now,
    )
    await feedback_repo.create(fb)

    # Process rating 5
    res = await feedback_svc.process_incoming_feedback(customer_id=customer_id, text="5")
    assert res.handled is True
    assert "Muchas gracias" in res.reply_text
    assert res.feedback.rating == 5
    assert res.feedback.escalation_id is None

    # Verify no escalations exist
    active_escs = await escalation_repo.list_by_status()
    assert len(active_escs) == 0



@pytest.mark.asyncio
async def test_no_active_feedback_passes_through(feedback_setup):
    feedback_svc: FeedbackService = feedback_setup["feedback_svc"]
    customer_id = uuid4()

    res = await feedback_svc.process_incoming_feedback(customer_id=customer_id, text="5")
    assert res.handled is False
    assert res.reply_text is None
