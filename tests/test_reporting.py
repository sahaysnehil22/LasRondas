import asyncio
from datetime import UTC, datetime
from uuid import uuid4

import pytest

from app.core.config import Settings
from app.models.domain import FulfillmentType, ReservationStatus, Rubro
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.reporting import InMemoryReportingRepository
from app.repositories.reservations import InMemoryReservationRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import CartAddItemInput
from app.schemas.orders import CreateOrderInput
from app.schemas.reservations import CreateReservationInput
from app.services.cart import CartService
from app.services.jobs import InMemoryBackgroundJobQueue
from app.services.menu import MenuService
from app.services.orders import OrderService
from app.services.reporting.provider import MockReportingProvider
from app.services.reporting.service import ReportingService
from app.services.reservations import ReservationService


class FailingReportingProvider(MockReportingProvider):
    async def export_order(self, row):
        raise RuntimeError("Simulated Google Sheets API network timeout")

    async def export_reservation(self, row):
        return False


@pytest.fixture
def reporting_setup():
    settings = Settings(timezone="America/Lima", max_cart_item_quantity=20)
    menu_repo = InMemoryMenuRepository()
    menu_svc = MenuService(menu_repo)
    sessions_repo = InMemoryWhatsAppRepository()
    cart_repo = InMemoryCartRepository()
    orders_repo = InMemoryOrderRepository()
    res_repo = InMemoryReservationRepository()
    reporting_repo = InMemoryReportingRepository()
    provider = MockReportingProvider()

    reporting_svc = ReportingService(
        provider=provider,
        reporting_repository=reporting_repo,
        order_repository=orders_repo,
        reservation_repository=res_repo,
    )
    cart_svc = CartService(carts=cart_repo, menu=menu_svc, sessions=sessions_repo, max_quantity=20)
    order_svc = OrderService(
        carts=cart_svc,
        cart_repository=cart_repo,
        menu=menu_svc,
        orders=orders_repo,
        change_window_minutes=5,
        reporting_service=reporting_svc,
    )
    res_svc = ReservationService(
        reservations=res_repo,
        settings=settings,
        reporting_service=reporting_svc,
    )
    job_queue = InMemoryBackgroundJobQueue()

    return {
        "settings": settings,
        "menu_svc": menu_svc,
        "cart_svc": cart_svc,
        "order_svc": order_svc,
        "res_svc": res_svc,
        "reporting_svc": reporting_svc,
        "provider": provider,
        "reporting_repo": reporting_repo,
        "job_queue": job_queue,
    }


@pytest.mark.asyncio
async def test_order_reporting_and_transformation(reporting_setup):
    cart_svc: CartService = reporting_setup["cart_svc"]
    order_svc: OrderService = reporting_setup["order_svc"]
    menu_svc: MenuService = reporting_setup["menu_svc"]
    provider: MockReportingProvider = reporting_setup["provider"]
    customer_id = uuid4()

    # Prepare cart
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

    # Create order
    order = await order_svc.create_order(
        customer_id=customer_id,
        request=CreateOrderInput(
            customer_name="Juan Perez",
            customer_phone="+51999888777",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="order-key-7b1",
        ),
    )

    assert len(provider.exported_orders) == 1
    exported = provider.exported_orders[0]
    assert exported.order_id == order.id
    assert exported.customer_name == "Juan Perez"
    assert exported.customer_phone == "+51999888777"
    assert exported.order_status == "confirmed"
    assert "2x" in exported.items_summary


@pytest.mark.asyncio
async def test_reservation_reporting_and_transformation(reporting_setup):
    res_svc: ReservationService = reporting_setup["res_svc"]
    provider: MockReportingProvider = reporting_setup["provider"]
    customer_id = uuid4()

    target = datetime.now(UTC)
    date_str = target.strftime("%Y-%m-%d")
    time_str = "19:30"

    res = await res_svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name="Maria",
            customer_phone="+51999111222",
            reservation_date=date_str,
            reservation_time=time_str,
            party_size=4,
            rubro=Rubro.CARNES,
        ),
    )

    assert len(provider.exported_reservations) == 1
    exported = provider.exported_reservations[0]
    assert exported.reservation_id == res.id
    assert exported.customer_name == "Maria"
    assert exported.rubro == "carnes"
    assert exported.party_size == 4
    assert exported.status == "requested"


@pytest.mark.asyncio
async def test_idempotent_reporting(reporting_setup):
    reporting_svc: ReportingService = reporting_setup["reporting_svc"]
    provider: MockReportingProvider = reporting_setup["provider"]

    # Manually trigger order sync twice for same order

    cart_svc: CartService = reporting_setup["cart_svc"]
    order_svc: OrderService = reporting_setup["order_svc"]
    menu_svc: MenuService = reporting_setup["menu_svc"]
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
            customer_name="Lucia",
            customer_phone="+51999000111",
            fulfillment_type=FulfillmentType.PICKUP,
            confirmed=True,
            idempotency_key="order-key-7b2",
        ),
    )

    log1 = await reporting_svc.sync_order(order)
    log2 = await reporting_svc.sync_order(order)

    assert log1.id == log2.id
    assert len(provider.exported_orders) == 1


@pytest.mark.asyncio
async def test_provider_failure_does_not_fail_business_operation(reporting_setup):
    failing_provider = FailingReportingProvider()
    reporting_repo: InMemoryReportingRepository = reporting_setup["reporting_repo"]

    failing_svc = ReportingService(
        provider=failing_provider,
        reporting_repository=reporting_repo,
        order_repository=reporting_setup["order_svc"]._orders,
        reservation_repository=reporting_setup["res_svc"]._reservations,
    )

    res_svc = ReservationService(
        reservations=reporting_setup["res_svc"]._reservations,
        settings=reporting_setup["settings"],
        reporting_service=failing_svc,
    )

    customer_id = uuid4()
    target = datetime.now(UTC)
    date_str = target.strftime("%Y-%m-%d")

    # Creating reservation MUST still succeed cleanly!
    res = await res_svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name="Carlos",
            customer_phone="+51999222333",
            reservation_date=date_str,
            reservation_time="20:00",
            party_size=2,
        ),
    )
    assert res.id is not None
    assert res.status == ReservationStatus.REQUESTED

    # Reporting sync log must record status="failed"
    sync_log = await reporting_repo.get("reservation", res.id)
    assert sync_log is not None
    assert sync_log.status == "failed"


@pytest.mark.asyncio
async def test_background_job_queue(reporting_setup):
    job_queue: InMemoryBackgroundJobQueue = reporting_setup["job_queue"]
    execution_record = []

    async def handle_task(payload: dict):
        execution_record.append(payload.get("data"))

    job_queue.register_handler("test_reporting_task", handle_task)
    job_id = await job_queue.enqueue("test_reporting_task", {"data": "hello_world"})

    assert job_id.startswith("job-")
    await asyncio.sleep(0.05)
    assert execution_record == ["hello_world"]


@pytest.mark.asyncio
async def test_staff_retry_operations(reporting_setup):
    reporting_svc: ReportingService = reporting_setup["reporting_svc"]
    res_svc: ReservationService = reporting_setup["res_svc"]
    customer_id = uuid4()


    target = datetime.now(UTC)
    date_str = target.strftime("%Y-%m-%d")

    res = await res_svc.create_reservation(
        customer_id=customer_id,
        request=CreateReservationInput(
            customer_name="Elena",
            customer_phone="+51999333444",
            reservation_date=date_str,
            reservation_time="21:00",
            party_size=6,
        ),
    )

    # Retry reservation report
    retry_log = await reporting_svc.retry_reservation_report(res.id)
    assert retry_log.status == "synced"
    assert retry_log.attempt_count >= 1
