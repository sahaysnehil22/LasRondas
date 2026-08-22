from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import FulfillmentType, OrderStatus, PaymentMethod, PaymentStatus, Rubro
from app.models.whatsapp import (
    IncomingMessageType,
    IncomingWhatsAppMessage,
    MediaAttachment,
    NormalizedWebhookEvent,
)
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.payments import InMemoryPaymentRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.orders import OrderItemResult, OrderResult
from app.services.cart import CartService
from app.services.menu import MenuService
from app.services.orders import OrderService
from app.services.payments import PaymentError, PaymentService
from app.services.webhook_processor import WebhookProcessor
from app.tools.cart import CartToolOperations
from app.tools.menu import MenuToolOperations
from app.tools.orders import OrderToolOperations
from app.tools.payments import PaymentToolOperations
from app.tools.registry import create_phase5c_tool_registry


def make_test_order(
    customer_id,
    order_id=None,
    total=Decimal("45.00"),
    status=OrderStatus.CONFIRMED,
    payment_status=PaymentStatus.PENDING_PAYMENT,
    payment_method=PaymentMethod.YAPE,
):
    now = datetime.now(UTC)
    oid = order_id or uuid4()
    return OrderResult(
        id=oid,
        customer_id=customer_id,
        cart_id=uuid4(),
        rubro=Rubro.CEVICHERIA,
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=payment_method,
        payment_status=payment_status,
        status=status,
        customer_name="Juan Perez",
        customer_phone="+51999888777",
        delivery_address="Av. Larco 123",
        delivery_reference="Piso 2",
        items=[
            OrderItemResult(
                menu_item_id=uuid4(),
                item_name="Ceviche Clasico",
                quantity=1,
                selected_options=[],
                unit_price=total,
                subtotal=total,
            )
        ],
        subtotal=total,
        delivery_fee=Decimal("0.00"),
        total=total,
        idempotency_key=f"idempotency-{oid}",
        confirmed_at=now,
        modification_deadline=now,
        cancellation_deadline=now,
    )


@pytest.fixture
def test_setup():
    settings = Settings(yape_number="912057138", bank_transfer_details="BCP CCI 002-123456789")
    payments_repo = InMemoryPaymentRepository()
    orders_repo = InMemoryOrderRepository()
    cart_repo = InMemoryCartRepository()
    menu_repo = InMemoryMenuRepository()
    sessions_repo = InMemoryWhatsAppRepository()

    menu_svc = MenuService(menu_repo)
    cart_svc = CartService(carts=cart_repo, menu=menu_svc, sessions=sessions_repo, max_quantity=20)
    order_svc = OrderService(
        carts=cart_svc,
        cart_repository=cart_repo,
        menu=menu_svc,
        orders=orders_repo,
        change_window_minutes=5,
    )
    payment_svc = PaymentService(
        payments=payments_repo,
        orders=orders_repo,
        order_service=order_svc,
        settings=settings,
    )
    return {
        "settings": settings,
        "payments_repo": payments_repo,
        "orders_repo": orders_repo,
        "cart_svc": cart_svc,
        "order_svc": order_svc,
        "payment_svc": payment_svc,
        "sessions_repo": sessions_repo,
    }


@pytest.mark.asyncio
async def test_get_payment_instructions_yape(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    res = await svc.get_payment_instructions(PaymentMethod.YAPE)
    assert res.available is True
    assert res.payment_method == PaymentMethod.YAPE
    assert res.yape_number == "912057138"
    assert "912057138" in res.instructions


@pytest.mark.asyncio
async def test_get_payment_instructions_missing_config():
    settings = Settings(yape_number="", bank_transfer_details=None)
    payments_repo = InMemoryPaymentRepository()
    orders_repo = InMemoryOrderRepository()
    cart_repo = InMemoryCartRepository()
    menu_repo = InMemoryMenuRepository()
    sessions_repo = InMemoryWhatsAppRepository()
    menu_svc = MenuService(menu_repo)
    cart_svc = CartService(carts=cart_repo, menu=menu_svc, sessions=sessions_repo, max_quantity=20)
    order_svc = OrderService(carts=cart_svc, cart_repository=cart_repo, menu=menu_svc, orders=orders_repo, change_window_minutes=5)
    payment_svc = PaymentService(payments=payments_repo, orders=orders_repo, order_service=order_svc, settings=settings)

    res_yape = await payment_svc.get_payment_instructions(PaymentMethod.YAPE)
    assert res_yape.available is False
    assert res_yape.code == "payment_config_missing"

    res_bank = await payment_svc.get_payment_instructions(PaymentMethod.BANK_TRANSFER)
    assert res_bank.available is False
    assert res_bank.code == "payment_config_missing"


@pytest.mark.asyncio
async def test_submit_payment_proof_flow(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer_id = uuid4()

    order = make_test_order(customer_id)
    await orders_repo.create(order)

    res = await svc.submit_payment_proof(
        customer_id=customer_id,
        order_id=order.id,
        payment_reference="YAPE-123456",
        proof_media_id="media_999",
        proof_media_path="whatsapp_media/media_999",
    )
    assert res.order_id == order.id
    assert res.status == PaymentStatus.PENDING_STAFF_APPROVAL
    assert res.proof_media_id == "media_999"

    # Check order status synced
    updated_order = await orders_repo.get(order_id=order.id, customer_id=customer_id)
    assert updated_order.payment_status == PaymentStatus.PENDING_STAFF_APPROVAL


@pytest.mark.asyncio
async def test_staff_approve_payment(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer_id = uuid4()

    order = make_test_order(customer_id)
    await orders_repo.create(order)

    proof_res = await svc.submit_payment_proof(
        customer_id=customer_id,
        order_id=order.id,
        proof_media_id="media_111",
    )

    approved = await svc.approve_payment(payment_id=proof_res.payment_id, reviewed_by="admin_user")
    assert approved.status == PaymentStatus.APPROVED
    assert approved.reviewed_by == "admin_user"
    assert approved.reviewed_at is not None

    # Check order synced
    updated_order = await orders_repo.get(order_id=order.id, customer_id=customer_id)
    assert updated_order.payment_status == PaymentStatus.APPROVED

    # Duplicate approval must fail
    with pytest.raises(PaymentError) as exc_info:
        await svc.approve_payment(payment_id=proof_res.payment_id)
    assert exc_info.value.code == "already_approved"


@pytest.mark.asyncio
async def test_staff_reject_payment(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer_id = uuid4()

    order = make_test_order(customer_id)
    await orders_repo.create(order)

    proof_res = await svc.submit_payment_proof(
        customer_id=customer_id,
        order_id=order.id,
        proof_media_id="media_222",
    )

    rejected = await svc.reject_payment(
        payment_id=proof_res.payment_id,
        rejection_reason="Monto incompleto en el voucher",
        reviewed_by="admin_user",
    )
    assert rejected.status == PaymentStatus.REJECTED
    assert rejected.rejection_reason == "Monto incompleto en el voucher"

    # Check order synced
    updated_order = await orders_repo.get(order_id=order.id, customer_id=customer_id)
    assert updated_order.payment_status == PaymentStatus.REJECTED


@pytest.mark.asyncio
async def test_state_machine_invalid_transitions(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer_id = uuid4()

    order = make_test_order(customer_id)
    await orders_repo.create(order)

    proof_res = await svc.submit_payment_proof(customer_id=customer_id, order_id=order.id)
    await svc.approve_payment(payment_id=proof_res.payment_id)

    # APPROVED -> REJECTED is forbidden
    with pytest.raises(PaymentError) as exc_info:
        await svc.reject_payment(payment_id=proof_res.payment_id)
    assert exc_info.value.code == "already_approved"


@pytest.mark.asyncio
async def test_customer_payment_status_retrieval(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer_id = uuid4()

    order = make_test_order(customer_id)
    await orders_repo.create(order)

    # Initial status
    status_initial = await svc.get_payment_status(customer_id=customer_id, order_id=order.id)
    assert status_initial.status == PaymentStatus.PENDING_PAYMENT

    # After proof submission
    proof_res = await svc.submit_payment_proof(customer_id=customer_id, order_id=order.id)
    status_after_proof = await svc.get_payment_status(customer_id=customer_id, order_id=order.id)
    assert status_after_proof.status == PaymentStatus.PENDING_STAFF_APPROVAL

    # After approval
    await svc.approve_payment(payment_id=proof_res.payment_id)
    status_approved = await svc.get_payment_status(customer_id=customer_id, order_id=order.id)
    assert status_approved.status == PaymentStatus.APPROVED


@pytest.mark.asyncio
async def test_customer_ownership_enforcement(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer1 = uuid4()
    customer2 = uuid4()

    order1 = make_test_order(customer1)
    await orders_repo.create(order1)

    # Customer 2 attempting to view or submit proof for Customer 1's order must fail
    with pytest.raises(ValueError):
        await svc.get_payment_status(customer_id=customer2, order_id=order1.id)

    with pytest.raises(ValueError):
        await svc.submit_payment_proof(customer_id=customer2, order_id=order1.id)


@pytest.mark.asyncio
async def test_groq_phase5c_tool_registry(test_setup):
    svc: PaymentService = test_setup["payment_svc"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    customer_id = uuid4()
    order = make_test_order(customer_id)
    await orders_repo.create(order)

    menu_ops = MenuToolOperations(MenuService(InMemoryMenuRepository()), None, None)
    cart_ops = CartToolOperations(test_setup["cart_svc"], customer_id)
    payment_ops = PaymentToolOperations(svc, customer_id)
    order_ops = OrderToolOperations(test_setup["order_svc"], customer_id)

    registry = create_phase5c_tool_registry(menu_ops, cart_ops, order_ops, payment_ops)

    # Verify tool definitions exist
    tool_names = [t["function"]["name"] for t in registry.definitions()]
    assert "get_payment_instructions" in tool_names
    assert "submit_payment_proof" in tool_names
    assert "get_payment_status" in tool_names
    # Ensure staff approval tools are NOT in customer registry
    assert "approve_payment" not in tool_names
    assert "reject_payment" not in tool_names

    # Test executing get_payment_instructions tool
    res_inst = await registry.execute("get_payment_instructions", {"payment_method": "yape"})
    assert res_inst.ok is True
    assert res_inst.data["available"] is True

    # Test executing get_payment_status tool
    res_stat = await registry.execute("get_payment_status", {"order_id": str(order.id)})
    assert res_stat.ok is True
    assert res_stat.data["status"] == "pending_payment"


@pytest.mark.asyncio
async def test_webhook_media_payment_proof_end_to_end(test_setup):
    sessions_repo: InMemoryWhatsAppRepository = test_setup["sessions_repo"]
    orders_repo: InMemoryOrderRepository = test_setup["orders_repo"]
    payment_svc: PaymentService = test_setup["payment_svc"]

    processor = WebhookProcessor(
        events=sessions_repo,
        customers=sessions_repo,
        conversation=None,
        sender=None,
        payment_service=payment_svc,
    )

    # Create customer and confirmed order
    customer = await sessions_repo.upsert_customer(whatsapp_id="+51911223344", customer_name="Maria", metadata={})
    order = make_test_order(customer.id)
    await orders_repo.create(order)

    # Simulate inbound WhatsApp image webhook
    event = NormalizedWebhookEvent(
        provider="meta_whatsapp",
        incoming_message=IncomingWhatsAppMessage(
            event_id="wamid.image_proof_001",
            whatsapp_id="+51911223344",
            message_type=IncomingMessageType.IMAGE,
            occurred_at=datetime.now(UTC),
            customer_name="Maria",
            media=MediaAttachment(
                media_id="meta_media_12345",
                mime_type="image/jpeg",
                caption="Voucher Yape",
            ),
        ),
    )

    processed = await processor.process(event)
    assert processed is True

    # Verify payment proof record was attached to order
    payment_status = await payment_svc.get_payment_status(customer_id=customer.id, order_id=order.id)
    assert payment_status.status == PaymentStatus.PENDING_STAFF_APPROVAL

    # Duplicate webhook event processing must return False (idempotent)
    dup_processed = await processor.process(event)
    assert dup_processed is False
