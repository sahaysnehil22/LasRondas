from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import ReservationStatus, Rubro
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.payments import InMemoryPaymentRepository
from app.repositories.reservations import InMemoryReservationRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.reservations import (
    CreateReservationInput,
    ReservationCancelInput,
    ReservationChangeInput,
)
from app.services.cart import CartService
from app.services.menu import MenuService
from app.services.orders import OrderService
from app.services.payments import PaymentService
from app.services.reservations import ReservationError, ReservationService
from app.tools.cart import CartToolOperations
from app.tools.menu import MenuToolOperations
from app.tools.orders import OrderToolOperations
from app.tools.payments import PaymentToolOperations
from app.tools.registry import create_phase6_tool_registry
from app.tools.reservations import ReservationToolOperations


@pytest.fixture
def test_setup():
    settings = Settings(timezone="America/Lima")
    res_repo = InMemoryReservationRepository()
    orders_repo = InMemoryOrderRepository()
    payments_repo = InMemoryPaymentRepository()
    cart_repo = InMemoryCartRepository()
    menu_repo = InMemoryMenuRepository()
    sessions_repo = InMemoryWhatsAppRepository()

    res_svc = ReservationService(reservations=res_repo, settings=settings)
    return {
        "settings": settings,
        "res_repo": res_repo,
        "res_svc": res_svc,
        "sessions_repo": sessions_repo,
        "cart_repo": cart_repo,
        "menu_repo": menu_repo,
        "orders_repo": orders_repo,
        "payments_repo": payments_repo,
    }


def future_date_time(days_ahead: int = 1, hour: int = 19, minute: int = 0) -> tuple[str, str]:
    target = datetime.now(UTC) + timedelta(days=days_ahead)
    date_str = target.strftime("%Y-%m-%d")
    time_str = f"{hour:02d}:{minute:02d}"
    return date_str, time_str


@pytest.mark.asyncio
async def test_create_valid_reservation(test_setup):
    svc: ReservationService = test_setup["res_svc"]
    customer_id = uuid4()
    date_str, time_str = future_date_time(days_ahead=2)

    req = CreateReservationInput(
        customer_name="Juan",
        customer_phone="+51999111222",
        reservation_date=date_str,
        reservation_time=time_str,
        party_size=4,
        occasion="Cumpleaños",
        special_requests="Mesa cerca a la ventana",
        rubro=Rubro.CARNES,
    )

    res = await svc.create_reservation(customer_id=customer_id, request=req)
    assert res.customer_id == customer_id
    assert res.customer_name == "Juan"
    assert res.party_size == 4
    assert res.status == ReservationStatus.REQUESTED
    assert res.occasion == "Cumpleaños"
    assert res.special_requests == "Mesa cerca a la ventana"
    assert res.confirmed_at is None


@pytest.mark.asyncio
async def test_validation_errors(test_setup):
    svc: ReservationService = test_setup["res_svc"]
    customer_id = uuid4()
    date_str, time_str = future_date_time(days_ahead=1)

    # Missing name falls back to Cliente WhatsApp
    res_no_name = await svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name=" ",
            reservation_date=date_str,
            reservation_time=time_str,
            party_size=4,
        ),
    )
    assert res_no_name.customer_name == "Cliente WhatsApp"


    # Invalid party size (0 or negative)
    with pytest.raises((ReservationError, ValueError)):
        await svc.create_reservation(
            customer_id=customer_id,
            request=CreateReservationInput(
                customer_name="Maria",
                reservation_date=date_str,
                reservation_time=time_str,
                party_size=0,
            ),
        )

    # Past date
    with pytest.raises(ReservationError) as exc:
        await svc.create_reservation(
            customer_id=customer_id,
            request=CreateReservationInput(
                customer_name="Maria",
                reservation_date="2020-01-01",
                reservation_time="14:00",
                party_size=2,
            ),
        )
    assert exc.value.code == "past_reservation"


@pytest.mark.asyncio
async def test_no_automatic_table_engine(test_setup):
    svc: ReservationService = test_setup["res_svc"]
    customer_id = uuid4()
    date_str, time_str = future_date_time(days_ahead=3)

    # Large group of 50 people
    req = CreateReservationInput(
        customer_name="Empresa Corp",
        reservation_date=date_str,
        reservation_time=time_str,
        party_size=50,
        special_requests="Evento corporativo",
    )

    res = await svc.create_reservation(customer_id=customer_id, request=req)
    # Backend must NOT automatically confirm or reject based on assumed capacity
    assert res.status == ReservationStatus.REQUESTED
    assert res.party_size == 50


@pytest.mark.asyncio
async def test_staff_confirm_and_reject(test_setup):
    svc: ReservationService = test_setup["res_svc"]
    customer_id = uuid4()
    date_str, time_str = future_date_time(days_ahead=1)

    res1 = await svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name="Ana",
            reservation_date=date_str,
            reservation_time=time_str,
            party_size=2,
        ),
    )

    # Staff confirms
    confirmed = await svc.confirm_reservation(reservation_id=res1.id, reviewed_by="admin_user")
    assert confirmed.status == ReservationStatus.CONFIRMED
    assert confirmed.confirmed_at is not None
    assert confirmed.reviewed_by == "admin_user"

    # Duplicate confirmation
    with pytest.raises(ReservationError) as exc:
        await svc.confirm_reservation(reservation_id=res1.id)
    assert exc.value.code == "already_confirmed"

    # Staff rejects second reservation
    res2 = await svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name="Pedro",
            reservation_date=date_str,
            reservation_time=time_str,
            party_size=6,
        ),
    )

    rejected = await svc.reject_reservation(
        reservation_id=res2.id,
        rejection_reason="Sin mesas disponibles a esa hora",
        reviewed_by="admin_user",
    )
    assert rejected.status == ReservationStatus.REJECTED
    assert rejected.rejection_reason == "Sin mesas disponibles a esa hora"


@pytest.mark.asyncio
async def test_customer_status_change_and_cancellation(test_setup):
    svc: ReservationService = test_setup["res_svc"]
    customer1 = uuid4()
    customer2 = uuid4()
    date_str, time_str = future_date_time(days_ahead=2)

    res = await svc.create_reservation(
        customer_id=customer1,
        request=CreateReservationInput(
            customer_name="Carlos",
            reservation_date=date_str,
            reservation_time=time_str,
            party_size=4,
        ),
    )

    # Customer 1 retrieves status
    status = await svc.get_reservation_status(customer_id=customer1, reservation_id=res.id)
    assert status.status == ReservationStatus.REQUESTED

    # Customer 2 attempting access must fail
    with pytest.raises(ReservationError) as exc:
        await svc.get_reservation_status(customer_id=customer2, reservation_id=res.id)
    assert exc.value.code == "reservation_not_found"

    # Customer 1 changes reservation
    new_date, new_time = future_date_time(days_ahead=3)
    changed = await svc.request_reservation_change(
        customer_id=customer1,
        request=ReservationChangeInput(
            reservation_id=res.id,
            reservation_date=new_date,
            reservation_time=new_time,
            party_size=6,
        ),
    )
    assert changed.reservation_date == new_date
    assert changed.party_size == 6

    # Customer 1 cancels reservation
    cancelled = await svc.cancel_reservation_request(
        customer_id=customer1,
        request=ReservationCancelInput(reservation_id=res.id, reason="Cambio de planes"),
    )
    assert cancelled.status == ReservationStatus.CANCELLED
    assert cancelled.cancelled_at is not None

    # Cannot cancel terminal reservation again
    with pytest.raises(ReservationError) as exc:
        await svc.cancel_reservation_request(
            customer_id=customer1,
            request=ReservationCancelInput(reservation_id=res.id),
        )
    assert exc.value.code == "invalid_reservation_state"


@pytest.mark.asyncio
async def test_idempotency_protection(test_setup):
    svc: ReservationService = test_setup["res_svc"]
    customer_id = uuid4()
    date_str, time_str = future_date_time(days_ahead=2)

    req = CreateReservationInput(
        customer_name="Sofia",
        reservation_date=date_str,
        reservation_time=time_str,
        party_size=3,
        idempotency_key="idemp-key-12345",
    )

    res1 = await svc.create_reservation(customer_id=customer_id, request=req)
    res2 = await svc.create_reservation(customer_id=customer_id, request=req)

    assert res1.id == res2.id


@pytest.mark.asyncio
async def test_groq_phase6_tool_registry(test_setup):
    res_svc: ReservationService = test_setup["res_svc"]
    customer_id = uuid4()
    date_str, time_str = future_date_time(days_ahead=2)

    menu_svc = MenuService(test_setup["menu_repo"])
    menu_ops = MenuToolOperations(menu_svc, None, None)
    cart_svc = CartService(carts=test_setup["cart_repo"], menu=menu_svc, sessions=test_setup["sessions_repo"], max_quantity=20)
    cart_ops = CartToolOperations(cart_svc, customer_id)
    order_svc = OrderService(carts=cart_svc, cart_repository=test_setup["cart_repo"], menu=menu_svc, orders=test_setup["orders_repo"], change_window_minutes=5)
    order_ops = OrderToolOperations(order_svc, customer_id)
    payment_svc = PaymentService(payments=test_setup["payments_repo"], orders=test_setup["orders_repo"], order_service=order_svc, settings=test_setup["settings"])
    payment_ops = PaymentToolOperations(payment_svc, customer_id)
    res_ops = ReservationToolOperations(res_svc, customer_id)

    registry = create_phase6_tool_registry(menu_ops, cart_ops, order_ops, payment_ops, res_ops)
    tool_names = [t["function"]["name"] for t in registry.definitions()]

    assert "create_reservation_request" in tool_names
    assert "get_reservation_status" in tool_names
    assert "request_reservation_change" in tool_names
    assert "cancel_reservation_request" in tool_names

    # Staff operations must NOT be present
    assert "confirm_reservation" not in tool_names
    assert "reject_reservation" not in tool_names

    # Execute tool create_reservation_request
    res = await registry.execute(
        "create_reservation_request",
        {
            "customer_name": "Luis",
            "reservation_date": date_str,
            "reservation_time": time_str,
            "party_size": 2,
        },
    )
    assert res.ok is True
    assert res.data["status"] == "requested"
    assert "pendiente de revisión" in res.data["message"]
