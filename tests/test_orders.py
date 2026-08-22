from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from app.models.domain import FulfillmentType, OrderStatus
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.orders import InMemoryOrderRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import CartAddItemInput
from app.schemas.orders import CreateOrderInput
from app.services.cart import CartError, CartService
from app.services.menu import MenuService
from app.services.orders import OrderError, OrderService


async def services(*, delivery_fee: Decimal | None = None):
    sessions = InMemoryWhatsAppRepository()
    menu = MenuService(InMemoryMenuRepository())
    carts = InMemoryCartRepository()
    cart_service = CartService(carts=carts, menu=menu, sessions=sessions, max_quantity=10)
    order_service = OrderService(carts=cart_service, cart_repository=carts, menu=menu,
                                 orders=InMemoryOrderRepository(), change_window_minutes=5,
                                 delivery_fee=delivery_fee)
    customer = await sessions.upsert_customer(whatsapp_id="51955169886", customer_name="Ana", metadata={})
    assert customer.id
    return cart_service, order_service, menu, customer.id


def pickup_request(key: str = "checkout-123") -> CreateOrderInput:
    return CreateOrderInput(customer_name="Ana", customer_phone="51955169886",
                            fulfillment_type=FulfillmentType.PICKUP, idempotency_key=key, confirmed=True)


@pytest.mark.asyncio
async def test_pickup_checkout_creates_immutable_snapshot_and_checks_out_cart() -> None:
    cart_service, orders, menu, customer = await services()
    item = await menu.get_menu_item("Ceviche de pescado")
    await cart_service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=2))
    order = await orders.create_order(customer_id=customer, request=pickup_request())
    assert order.status is OrderStatus.CONFIRMED
    assert order.subtotal == order.total == Decimal("128.00")
    assert order.delivery_fee == Decimal("0.00")
    assert order.items[0].unit_price == Decimal("64.00")
    assert await cart_service.get_active_cart(customer_id=customer) is None


@pytest.mark.asyncio
async def test_checkout_revalidates_availability_and_is_idempotent() -> None:
    cart_service, orders, menu, customer = await services()
    item = await menu.get_menu_item("Ceviche de pescado")
    await cart_service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    menu._repository.set_availability(item.id, available=False)
    with pytest.raises(OrderError, match="no longer available"):
        await orders.create_order(customer_id=customer, request=pickup_request())
    menu._repository.set_availability(item.id, available=True)
    first = await orders.create_order(customer_id=customer, request=pickup_request())
    repeated = await orders.create_order(customer_id=customer, request=pickup_request())
    assert repeated.id == first.id


@pytest.mark.asyncio
async def test_delivery_requires_configured_item_prices_and_delivery_fee() -> None:
    cart_service, orders, menu, customer = await services()
    item = await menu.get_menu_item("Ceviche de pescado")
    with pytest.raises(CartError):
        await cart_service.add_item(customer_id=customer, request=CartAddItemInput(
            menu_item_id=item.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY
        ))
    repo = menu._repository
    repo.items[item.id] = repo.items[item.id].model_copy(update={"delivery_price": Decimal("70.00")})
    await cart_service.add_item(customer_id=customer, request=CartAddItemInput(
        menu_item_id=item.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY
    ))
    request = CreateOrderInput(customer_name="Ana", customer_phone="51955169886", fulfillment_type=FulfillmentType.DELIVERY,
                               delivery_address="Av. Lima 123", delivery_reference="Puerta azul", idempotency_key="delivery-123", confirmed=True)
    with pytest.raises(OrderError) as missing_fee:
        await orders.create_order(customer_id=customer, request=request)
    assert missing_fee.value.code == "delivery_fee_unavailable"


@pytest.mark.asyncio
async def test_state_machine_cancellation_and_customer_ownership() -> None:
    cart_service, orders, menu, customer = await services()
    item = await menu.get_menu_item("Ceviche de pescado")
    await cart_service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    order = await orders.create_order(customer_id=customer, request=pickup_request())
    preparing = await orders.transition(customer_id=customer, order_id=order.id, target=OrderStatus.PREPARING)
    ready = await orders.transition(customer_id=customer, order_id=order.id, target=OrderStatus.READY_FOR_PICKUP)
    assert ready.status is OrderStatus.READY_FOR_PICKUP
    with pytest.raises(OrderError):
        await orders.transition(customer_id=customer, order_id=order.id, target=OrderStatus.DELIVERED)
    with pytest.raises(OrderError):
        await orders.request_cancellation(customer_id=customer, order_id=order.id)
    assert preparing.status is OrderStatus.PREPARING


@pytest.mark.asyncio
async def test_modification_window_requires_clarification_and_expiry_requires_manual_handling() -> None:
    cart_service, orders, menu, customer = await services()
    item = await menu.get_menu_item("Ceviche de pescado")
    await cart_service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    order = await orders.create_order(customer_id=customer, request=pickup_request())
    result = await orders.request_modification(customer_id=customer, order_id=order.id, request="sin cebolla")
    assert result["requires_clarification"]
    with pytest.raises(OrderError) as expired:
        await orders.request_modification(customer_id=customer, order_id=order.id, request="cambio",
                                          now=datetime.now(UTC) + timedelta(minutes=6))
    assert expired.value.code == "manual_handling_required"
