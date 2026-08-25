from decimal import Decimal
from uuid import uuid4

import pytest

from app.models.domain import FulfillmentType, MenuItem, PaymentMethod, Rubro
from app.repositories.cart import InMemoryCartRepository
from app.repositories.delivery_zone import InMemoryDeliveryZoneRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import CartAddItemInput
from app.schemas.orders import CheckoutRequest, CreateOrderInput
from app.services.cart import CartService
from app.services.delivery_zone import DeliveryZoneService
from app.services.menu import MenuService
from app.services.orders import OrderError, OrderService
from app.services.pricing import item_unit_price


@pytest.fixture
def test_setup():
    customer_id = uuid4()
    menu_repo = InMemoryMenuRepository()
    cart_repo = InMemoryCartRepository()
    order_repo = InMemoryOrderRepository()
    session_repo = InMemoryWhatsAppRepository()
    zone_repo = InMemoryDeliveryZoneRepository()

    menu_service = MenuService(menu_repo)
    cart_service = CartService(carts=cart_repo, menu=menu_service, sessions=session_repo, max_quantity=20)
    zone_service = DeliveryZoneService(zone_repo)
    order_service = OrderService(
        carts=cart_service,
        cart_repository=cart_repo,
        menu=menu_service,
        orders=order_repo,
        change_window_minutes=5,
        delivery_zone_service=zone_service,
    )

    return {
        "customer_id": customer_id,
        "menu_repo": menu_repo,
        "cart_repo": cart_repo,
        "order_repo": order_repo,
        "cart_service": cart_service,
        "zone_service": zone_service,
        "order_service": order_service,
    }


def test_uniform_item_pricing_across_fulfillment_types():
    item = MenuItem(
        id=uuid4(),
        category_id=uuid4(),
        category_slug="ceviches",
        rubro=Rubro.CEVICHERIA,
        name="Ceviche de pescado",
        normalized_name="ceviche de pescado",
        dine_in_price=Decimal("64.00"),
        pickup_price=Decimal("64.00"),
        delivery_price=None,  # Delivery price is None
    )


    assert item_unit_price(item, FulfillmentType.DINE_IN) == Decimal("64.00")
    assert item_unit_price(item, FulfillmentType.PICKUP) == Decimal("64.00")
    assert item_unit_price(item, FulfillmentType.DELIVERY) == Decimal("64.00")


@pytest.mark.asyncio
async def test_dine_in_order_pricing(test_setup):
    menu_service = MenuService(test_setup["menu_repo"])
    dish = await menu_service.get_menu_item("Ceviche de pescado")
    assert item_unit_price(dish, FulfillmentType.DINE_IN) == Decimal("64.00")



@pytest.mark.asyncio
async def test_pickup_order_pricing(test_setup):
    customer_id = test_setup["customer_id"]
    cart_service = test_setup["cart_service"]
    order_service = test_setup["order_service"]
    menu_service = MenuService(test_setup["menu_repo"])

    dish = await menu_service.get_menu_item("Ceviche de pescado")

    await cart_service.create_or_get_cart(customer_id=customer_id, fulfillment_type=FulfillmentType.PICKUP)
    cart = await cart_service.add_item(customer_id=customer_id, request=CartAddItemInput(menu_item_id=dish.id, quantity=1, fulfillment_type=FulfillmentType.PICKUP))

    assert cart.delivery_fee == Decimal("0.00")
    assert cart.subtotal == dish.pickup_price
    assert cart.total == dish.pickup_price

    request = CheckoutRequest(
        fulfillment_type=FulfillmentType.PICKUP,
        payment_method=PaymentMethod.CASH,
        customer_name="Cliente Pickup",
        customer_phone="999888777",
        idempotency_key=str(uuid4()),
    )
    summary = await order_service.start_checkout(customer_id=customer_id, request=request)
    order_data = summary["summary"]

    assert order_data["delivery_fee"] == "0.00"
    assert Decimal(order_data["total"]) == dish.pickup_price


@pytest.mark.asyncio
async def test_delivery_order_s5_zone(test_setup):
    customer_id = test_setup["customer_id"]
    cart_service = test_setup["cart_service"]
    order_service = test_setup["order_service"]
    menu_service = MenuService(test_setup["menu_repo"])

    dish = await menu_service.get_menu_item("Ceviche de pescado")

    await cart_service.create_or_get_cart(customer_id=customer_id, fulfillment_type=FulfillmentType.DELIVERY)
    cart = await cart_service.add_item(customer_id=customer_id, request=CartAddItemInput(menu_item_id=dish.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY))

    # Add item with delivery_price=None succeeds without error
    assert cart.subtotal == dish.pickup_price

    # Checkout in a known S/5 zone (e.g., Zoológico)
    request = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Juan Perez",
        customer_phone="999111222",
        delivery_address="Av. Zoológico 123",
        delivery_reference="Portón verde",
        idempotency_key=str(uuid4()),
    )

    summary = await order_service.start_checkout(customer_id=customer_id, request=request)
    order_data = summary["summary"]

    assert Decimal(order_data["delivery_fee"]) == Decimal("5.00")
    assert Decimal(order_data["subtotal"]) == dish.pickup_price
    assert Decimal(order_data["total"]) == dish.pickup_price + Decimal("5.00")

    # Confirm order
    create_input = CreateOrderInput(
        confirmed=True,
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Juan Perez",
        customer_phone="999111222",
        delivery_address="Av. Zoológico 123",
        delivery_reference="Portón verde",
        idempotency_key=order_data["idempotency_key"],
    )

    created = await order_service.create_order(customer_id=customer_id, request=create_input)

    assert created.delivery_fee == Decimal("5.00")
    assert created.total == dish.pickup_price + Decimal("5.00")


@pytest.mark.asyncio
async def test_delivery_order_s6_and_s7_zones(test_setup):
    customer_id = test_setup["customer_id"]
    cart_service = test_setup["cart_service"]
    order_service = test_setup["order_service"]
    menu_service = MenuService(test_setup["menu_repo"])

    dish = await menu_service.get_menu_item("Ceviche de pescado")

    # Test S/6 zone (Nazarenas)
    await cart_service.create_or_get_cart(customer_id=customer_id, fulfillment_type=FulfillmentType.DELIVERY)
    await cart_service.add_item(customer_id=customer_id, request=CartAddItemInput(menu_item_id=dish.id, quantity=2, fulfillment_type=FulfillmentType.DELIVERY))

    req_s6 = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Ana",
        customer_phone="999222333",
        delivery_address="Av Nazarenas 123",
        delivery_reference="Frente a la posta",
        idempotency_key=str(uuid4()),
    )
    summary_s6 = await order_service.start_checkout(customer_id=customer_id, request=req_s6)
    assert Decimal(summary_s6["summary"]["delivery_fee"]) == Decimal("6.00")
    assert Decimal(summary_s6["summary"]["total"]) == (dish.pickup_price * 2) + Decimal("6.00")

    # Test S/7 zone (Covadonga)
    req_s7 = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Carlos",
        customer_phone="999333444",
        delivery_address="Barrio Covadonga",
        delivery_reference="Entrada Principal",
        idempotency_key=str(uuid4()),
    )
    summary_s7 = await order_service.start_checkout(customer_id=customer_id, request=req_s7)
    assert Decimal(summary_s7["summary"]["delivery_fee"]) == Decimal("7.00")
    assert Decimal(summary_s7["summary"]["total"]) == (dish.pickup_price * 2) + Decimal("7.00")


@pytest.mark.asyncio
async def test_delivery_order_upper_limit_range_fee(test_setup):
    customer_id = test_setup["customer_id"]
    cart_service = test_setup["cart_service"]
    order_service = test_setup["order_service"]
    menu_service = MenuService(test_setup["menu_repo"])

    dish = await menu_service.get_menu_item("Ceviche de pescado")

    await cart_service.create_or_get_cart(customer_id=customer_id, fulfillment_type=FulfillmentType.DELIVERY)
    await cart_service.add_item(customer_id=customer_id, request=CartAddItemInput(menu_item_id=dish.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY))

    # San Carlos is in range S/8-9 -> upper limit S/9.00
    req_san_carlos = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Pedro",
        customer_phone="999444555",
        delivery_address="Urb San Carlos Mz B Lote 4",
        delivery_reference="Frente al parque",
        idempotency_key=str(uuid4()),
    )
    summary_san_carlos = await order_service.start_checkout(customer_id=customer_id, request=req_san_carlos)
    assert Decimal(summary_san_carlos["summary"]["delivery_fee"]) == Decimal("9.00")
    assert Decimal(summary_san_carlos["summary"]["total"]) == dish.pickup_price + Decimal("9.00")

    # Penal Yanamilla is in range S/10-12 -> upper limit S/12.00
    req_yanamilla = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="María",
        customer_phone="999555444",
        delivery_address="Frente a Penal Yanamilla",
        delivery_reference="Puerta Principal",
        idempotency_key=str(uuid4()),
    )
    summary_yanamilla = await order_service.start_checkout(customer_id=customer_id, request=req_yanamilla)
    assert Decimal(summary_yanamilla["summary"]["delivery_fee"]) == Decimal("12.00")

    # Totora is in range S/11-13 -> upper limit S/13.00
    req_totora = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Diego",
        customer_phone="999666777",
        delivery_address="Barrio Totora",
        delivery_reference="Carretera",
        idempotency_key=str(uuid4()),
    )
    summary_totora = await order_service.start_checkout(customer_id=customer_id, request=req_totora)
    assert Decimal(summary_totora["summary"]["delivery_fee"]) == Decimal("13.00")

    # Yanama is in range S/15-18 -> upper limit S/18.00
    req_yanama = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Sofia",
        customer_phone="999777888",
        delivery_address="Sector Yanama",
        delivery_reference="Cerca al grifo",
        idempotency_key=str(uuid4()),
    )
    summary_yanama = await order_service.start_checkout(customer_id=customer_id, request=req_yanama)
    assert Decimal(summary_yanama["summary"]["delivery_fee"]) == Decimal("18.00")



@pytest.mark.asyncio
async def test_unknown_location_no_fabricated_fee(test_setup):
    zone_service = test_setup["zone_service"]
    match = await zone_service.resolve_location("Direccion desconocida 12345 xyz")

    assert match.matched is False
    assert match.zone is None


@pytest.mark.asyncio
async def test_outside_huamanga_delivery_rejected(test_setup):
    customer_id = test_setup["customer_id"]
    cart_service = test_setup["cart_service"]
    order_service = test_setup["order_service"]
    menu_service = MenuService(test_setup["menu_repo"])

    dish = await menu_service.get_menu_item("Ceviche de pescado")

    await cart_service.create_or_get_cart(customer_id=customer_id, fulfillment_type=FulfillmentType.DELIVERY)
    await cart_service.add_item(customer_id=customer_id, request=CartAddItemInput(menu_item_id=dish.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY))

    req_outside = CheckoutRequest(
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.CASH,
        customer_name="Luis",
        customer_phone="999555666",
        delivery_address="Av. Arequipa 1230, Lima",
        delivery_reference="Miraflores",
        idempotency_key=str(uuid4()),
    )
    with pytest.raises(OrderError) as exc_info:
        await order_service.start_checkout(customer_id=customer_id, request=req_outside)
    assert exc_info.value.code == "delivery_outside_coverage"



@pytest.mark.asyncio
async def test_quechua_phoneme_normalization(test_setup):

    zone_service = test_setup["zone_service"]

    # Test Quechua phoneme matching: Pucacruz / Quicapata
    res1 = await zone_service.resolve_location("Urb. Pucacruz")
    assert res1.matched is True
    assert "Puca Cruz" in res1.zone.name

    res2 = await zone_service.resolve_location("Av. Quicapata s/n")
    assert res2.matched is True
    assert "Quicapata" in res2.zone.name


@pytest.mark.asyncio
async def test_operational_service_is_busy_mode_enabled():
    from app.core.config import Settings
    from app.repositories.operational import (
        InMemoryEscalationRepository,
        InMemoryOperationalStatusRepository,
    )
    from app.services.operational import OperationalService

    status_repo = InMemoryOperationalStatusRepository()
    esc_repo = InMemoryEscalationRepository()
    menu_repo = InMemoryMenuRepository()
    menu_service = MenuService(menu_repo)
    settings = Settings()

    op_service = OperationalService(
        status_repository=status_repo,
        escalation_repository=esc_repo,
        menu_service=menu_service,
        settings=settings,
    )

    assert await op_service.is_busy_mode_enabled() is False
    await op_service.enable_busy_mode()
    assert await op_service.is_busy_mode_enabled() is True
    await op_service.disable_busy_mode()
    assert await op_service.is_busy_mode_enabled() is False


@pytest.mark.asyncio
async def test_unlisted_address_creates_order_with_pending_staff_fee(test_setup):
    customer_id = test_setup["customer_id"]
    cart_service = test_setup["cart_service"]
    order_service = test_setup["order_service"]
    menu_service = MenuService(test_setup["menu_repo"])

    dish = await menu_service.get_menu_item("Ceviche de pescado")

    await cart_service.create_or_get_cart(customer_id=customer_id, fulfillment_type=FulfillmentType.DELIVERY)
    await cart_service.add_item(customer_id=customer_id, request=CartAddItemInput(menu_item_id=dish.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY))

    # Unlisted address in Huamanga -> Creates order with delivery_fee=0.00 (pending staff quote)
    req_unlisted = CreateOrderInput(
        confirmed=True,
        fulfillment_type=FulfillmentType.DELIVERY,
        payment_method=PaymentMethod.YAPE,
        customer_name="Carlos Gomez",
        customer_phone="999888999",
        delivery_address="Urb. Santa Isabel Lote 99",
        delivery_reference="Cerca al parque",
        idempotency_key=str(uuid4()),
    )
    created = await order_service.create_order(customer_id=customer_id, request=req_unlisted)

    assert created.delivery_address == "Urb. Santa Isabel Lote 99"
    assert created.delivery_fee == Decimal("0.00")
    assert created.subtotal == dish.pickup_price

    # Staff assigns fee via update_delivery_fee (e.g. TARIFA ea26cd90 6.50)
    updated = await order_service.update_delivery_fee(order_id=created.id, delivery_fee=Decimal("6.50"))
    assert updated.delivery_fee == Decimal("6.50")
    assert updated.total == dish.pickup_price + Decimal("6.50")



