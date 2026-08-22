from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import EscalationStatus, FulfillmentType, Rubro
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
from app.services.cart import CartError, CartService
from app.services.menu import MenuService
from app.services.operational import OperationalError, OperationalService
from app.services.orders import OrderError, OrderService
from app.services.payments import PaymentService
from app.services.promotions import PromotionService
from app.services.reservations import ReservationService
from app.tools.cart import CartToolOperations
from app.tools.menu import MenuToolOperations
from app.tools.operational import OperationalToolOperations
from app.tools.orders import OrderToolOperations
from app.tools.payments import PaymentToolOperations
from app.tools.registry import create_phase7_tool_registry
from app.tools.reservations import ReservationToolOperations


@pytest.fixture
def op_setup():
    settings = Settings(
        STAFF_WHATSAPP_RECIPIENT=None,
        WHATSAPP_ADMIN_RECIPIENT=None,
        timezone="America/Lima",
        max_cart_item_quantity=20,
    )

    menu_repo = InMemoryMenuRepository()
    menu_svc = MenuService(menu_repo)
    status_repo = InMemoryOperationalStatusRepository()
    escalation_repo = InMemoryEscalationRepository()
    sessions_repo = InMemoryWhatsAppRepository()
    cart_repo = InMemoryCartRepository()
    orders_repo = InMemoryOrderRepository()
    payments_repo = InMemoryPaymentRepository()
    reservations_repo = InMemoryReservationRepository()

    op_svc = OperationalService(
        status_repository=status_repo,
        escalation_repository=escalation_repo,
        menu_service=menu_svc,
        settings=settings,
    )
    cart_svc = CartService(carts=cart_repo, menu=menu_svc, sessions=sessions_repo, max_quantity=20)
    order_svc = OrderService(carts=cart_svc, cart_repository=cart_repo, menu=menu_svc, orders=orders_repo, change_window_minutes=5)
    payment_svc = PaymentService(payments=payments_repo, orders=orders_repo, order_service=order_svc, settings=settings)
    reservation_svc = ReservationService(reservations=reservations_repo, settings=settings)
    promo_svc = PromotionService()

    return {
        "settings": settings,
        "menu_repo": menu_repo,
        "menu_svc": menu_svc,
        "status_repo": status_repo,
        "escalation_repo": escalation_repo,
        "sessions_repo": sessions_repo,
        "cart_repo": cart_repo,
        "orders_repo": orders_repo,
        "payments_repo": payments_repo,
        "reservations_repo": reservations_repo,
        "op_svc": op_svc,
        "cart_svc": cart_svc,
        "order_svc": order_svc,
        "payment_svc": payment_svc,
        "reservation_svc": reservation_svc,
        "promo_svc": promo_svc,
    }


@pytest.mark.asyncio
async def test_item_availability_controls(op_setup):
    op_svc: OperationalService = op_setup["op_svc"]
    menu_svc: MenuService = op_setup["menu_svc"]
    cart_svc: CartService = op_setup["cart_svc"]
    order_svc: OrderService = op_setup["order_svc"]

    # Search for an item
    items = await menu_svc.search_menu("Ceviche", Rubro.CEVICHERIA)
    assert len(items) > 0
    target_item = items[0]

    # Initially available
    avail = await op_svc.get_item_availability(target_item.id)
    assert avail.available is True

    # Mark unavailable
    unavail = await op_svc.mark_item_unavailable(target_item.id)
    assert unavail.available is False
    assert unavail.orderable is False

    # Marking unavailable again is idempotent
    unavail2 = await op_svc.mark_item_unavailable(target_item.id)
    assert unavail2.available is False

    # Attempt to add to cart fails
    customer_id = uuid4()
    from app.schemas.cart import CartAddItemInput
    with pytest.raises(CartError) as exc:
        await cart_svc.add_item(
            customer_id=customer_id,
            request=CartAddItemInput(
                fulfillment_type=FulfillmentType.PICKUP,
                menu_item_id=target_item.id,
                quantity=1,
                selected_option_ids=[],
            ),
        )
    assert exc.value.code in {"item_unavailable", "cart_validation_failed"}

    # Mark available again
    avail_again = await op_svc.mark_item_available(target_item.id)
    assert avail_again.available is True
    assert avail_again.orderable is True

    # Now adding to cart succeeds
    cart = await cart_svc.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(
            fulfillment_type=FulfillmentType.PICKUP,
            menu_item_id=target_item.id,
            quantity=1,
            selected_option_ids=[],
        ),
    )
    assert len(cart.items) == 1



    # Now mark item unavailable while it is in active cart
    await op_svc.mark_item_unavailable(target_item.id)

    # Checkout revalidation must fail
    from app.schemas.orders import CheckoutRequest
    with pytest.raises(OrderError) as exc:
        await order_svc.start_checkout(
            customer_id=customer_id,
            request=CheckoutRequest(
                customer_name="Juan",
                customer_phone="+51999111222",
                fulfillment_type=FulfillmentType.PICKUP,
                idempotency_key="chk-key-1",
            ),
        )
    assert exc.value.code in {"item_unavailable", "cart_validation_failed"}



    # Invalid item ID
    with pytest.raises(OperationalError) as exc:
        await op_svc.mark_item_unavailable(uuid4())
    assert exc.value.code == "item_not_found"


@pytest.mark.asyncio
async def test_busy_mode_controls(op_setup):
    op_svc: OperationalService = op_setup["op_svc"]

    # Initial status is normal
    status1 = await op_svc.get_operational_status()
    assert status1.busy_mode is False

    # Enable busy mode
    status2 = await op_svc.enable_busy_mode(estimated_delay_minutes=45, updated_by="manager")
    assert status2.busy_mode is True
    assert status2.estimated_delay_minutes == 45
    assert "alta demanda" in status2.message

    # Repeated enable is idempotent
    status3 = await op_svc.enable_busy_mode(estimated_delay_minutes=45, updated_by="manager")
    assert status3.busy_mode is True

    # Disable busy mode
    status4 = await op_svc.disable_busy_mode()
    assert status4.busy_mode is False
    assert "normalidad" in status4.message


@pytest.mark.asyncio
async def test_staff_escalation_system(op_setup):
    op_svc: OperationalService = op_setup["op_svc"]
    customer_id = uuid4()

    # Create escalation
    esc = await op_svc.create_escalation(
        customer_id=customer_id,
        reason="Consulta especial de evento",
        details={"party_size": 30},
        idempotency_key="esc-key-1001",
    )
    assert esc.customer_id == customer_id
    assert esc.status == EscalationStatus.OPEN
    assert esc.reason == "Consulta especial de evento"

    # Repeated creation with same idempotency key is deduplicated
    esc_dup = await op_svc.create_escalation(
        customer_id=customer_id,
        reason="Consulta especial de evento",
        details={"party_size": 30},
        idempotency_key="esc-key-1001",
    )
    assert esc_dup.id == esc.id

    # Acknowledge escalation
    ack = await op_svc.acknowledge_escalation(esc.id, assigned_to="staff_juan")
    assert ack.status == EscalationStatus.ACKNOWLEDGED
    assert ack.assigned_to == "staff_juan"

    # Resolve escalation
    resolved = await op_svc.resolve_escalation(esc.id, assigned_to="staff_juan")
    assert resolved.status == EscalationStatus.RESOLVED
    assert resolved.resolved_at is not None

    # Invalid state transition from RESOLVED
    with pytest.raises(OperationalError) as exc:
        await op_svc.acknowledge_escalation(esc.id)
    assert exc.value.code == "invalid_escalation_transition"


@pytest.mark.asyncio
async def test_notification_abstraction_handles_missing_config(op_setup):
    op_svc: OperationalService = op_setup["op_svc"]
    customer_id = uuid4()

    # Unconfigured admin recipient should skip notification gracefully without failing escalation creation
    res = await op_svc.request_staff_assistance(
        customer_id=customer_id,
        reason="Problema con el pago Yape",
    )
    assert res.status == EscalationStatus.OPEN
    assert res.notification_sent is False
    assert "enviada al equipo" in res.message


@pytest.mark.asyncio
async def test_groq_phase7_tool_registry(op_setup):
    op_svc: OperationalService = op_setup["op_svc"]
    menu_svc: MenuService = op_setup["menu_svc"]
    cart_svc: CartService = op_setup["cart_svc"]
    order_svc: OrderService = op_setup["order_svc"]
    payment_svc: PaymentService = op_setup["payment_svc"]
    res_svc: ReservationService = op_setup["reservation_svc"]
    customer_id = uuid4()

    menu_ops = MenuToolOperations(menu_svc, None, None)
    cart_ops = CartToolOperations(cart_svc, customer_id)
    order_ops = OrderToolOperations(order_svc, customer_id)
    payment_ops = PaymentToolOperations(payment_svc, customer_id)
    res_ops = ReservationToolOperations(res_svc, customer_id)
    op_ops = OperationalToolOperations(op_svc, customer_id)

    registry = create_phase7_tool_registry(menu_ops, cart_ops, order_ops, payment_ops, res_ops, op_ops)
    tools = [t["function"]["name"] for t in registry.definitions()]

    # Customer tools present
    assert "get_operational_status" in tools
    assert "request_staff_assistance" in tools

    # Staff operations strictly excluded
    assert "mark_item_unavailable" not in tools
    assert "enable_busy_mode" not in tools
    assert "acknowledge_escalation" not in tools

    # Execute get_operational_status tool
    res1 = await registry.execute("get_operational_status", {})
    assert res1.ok is True
    assert res1.data["busy_mode"] is False

    # Execute request_staff_assistance tool
    res2 = await registry.execute("request_staff_assistance", {"reason": "Necesito asistencia personalizada"})
    assert res2.ok is True
    assert res2.data["status"] == "open"


@pytest.mark.asyncio
async def test_promotions_framework_preserves_pricing(op_setup):
    promo_svc: PromotionService = op_setup["promo_svc"]
    promos = await promo_svc.list_active_promotions()
    assert promos == []
