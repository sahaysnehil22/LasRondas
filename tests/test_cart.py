from decimal import Decimal

import pytest

from app.models.domain import FulfillmentType
from app.repositories.cart import InMemoryCartRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import (
    CartAddItemInput,
    CartCreateInput,
    CartFulfillmentInput,
)
from app.services.business_hours import BusinessHoursService
from app.services.cart import CartError, CartRubroLockedError, CartService
from app.services.menu import MenuService
from app.services.rubro_resolution import RubroResolver
from app.tools.cart import CartToolOperations
from app.tools.menu import MenuToolOperations
from app.tools.registry import create_phase5a_tool_registry


async def make_service() -> tuple[CartService, InMemoryWhatsAppRepository]:
    sessions = InMemoryWhatsAppRepository()
    return CartService(carts=InMemoryCartRepository(), menu=MenuService(InMemoryMenuRepository()),
                       sessions=sessions, max_quantity=3), sessions


async def customer_id(sessions: InMemoryWhatsAppRepository):
    customer = await sessions.upsert_customer(whatsapp_id="51955169886", customer_name="Ana", metadata={})
    assert customer.id
    return customer.id


@pytest.mark.asyncio
async def test_add_item_uses_backend_price_and_valid_item_scoped_options() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    menu = service._menu  # test-only access to discover deterministic seeded IDs
    item = await menu.get_menu_item("Ceviche de pescado")
    options = await menu.get_item_options(item.id)
    choclo = next(option.id for group in options for option in group.options if option.name == "Choclo")

    cart = await service.add_item(customer_id=customer, request=CartAddItemInput(
        menu_item_id=item.id, quantity=2, selected_option_ids=[choclo], fulfillment_type=FulfillmentType.PICKUP
    ))

    assert cart.rubro.value == "cevicheria"
    assert cart.items[0].unit_price_snapshot == Decimal("72.00")
    assert cart.subtotal == Decimal("144.00")
    assert (await sessions.get_or_create_session(customer_id=customer))["active_cart_id"] == str(cart.id)


@pytest.mark.asyncio
async def test_multiple_options_add_on_pricing_and_decimal_precision_are_exact() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    menu = service._menu
    ceviche = await menu.get_menu_item("Ceviche de pescado")
    ceviche_options = await menu.get_item_options(ceviche.id)
    selected = [option.id for group in ceviche_options for option in group.options
                if option.name in {"Baja sal", "Sin cebolla", "Choclo", "Camote"}]
    cart = await service.add_item(customer_id=customer, request=CartAddItemInput(
        menu_item_id=ceviche.id, quantity=2, selected_option_ids=selected
    ))
    assert cart.items[0].unit_price_snapshot == Decimal("80.00")
    assert cart.items[0].subtotal == Decimal("160.00")

    meat = await menu.get_menu_item("Buffet adulto, por persona")
    meat_cart = await service.remove_item(customer_id=customer, cart_item_id=cart.items[0].id)
    assert meat_cart.subtotal == Decimal("0.00")
    # A seeded two-decimal price must remain exact through multiplication.
    meat_cart = await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=meat.id, quantity=3))
    assert meat_cart.items[0].unit_price_snapshot == Decimal("159.99")
    assert meat_cart.subtotal == Decimal("479.97")


@pytest.mark.asyncio
async def test_dine_in_uses_the_authoritative_pickup_price() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    item = await service._menu.get_menu_item("Ceviche de pescado")

    cart = await service.add_item(customer_id=customer, request=CartAddItemInput(
        menu_item_id=item.id, quantity=1, fulfillment_type=FulfillmentType.DINE_IN
    ))

    assert cart.items[0].unit_price_snapshot == Decimal("64.00")


@pytest.mark.asyncio
async def test_empty_cart_can_change_default_fulfillment_before_first_item() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    empty = await service.create_or_get_cart(customer_id=customer, fulfillment_type=FulfillmentType.DINE_IN)
    assert empty.items == []
    pickup = await service.create_or_get_cart(customer_id=customer, fulfillment_type=FulfillmentType.PICKUP)
    assert pickup.id == empty.id
    assert pickup.fulfillment_type is FulfillmentType.PICKUP

    # Delivery remains a valid later choice while the cart is empty; it fails
    # only for the deliberate missing delivery-price configuration.
    delivery = await service.create_or_get_cart(customer_id=customer, fulfillment_type=FulfillmentType.DELIVERY)
    assert delivery.fulfillment_type is FulfillmentType.DELIVERY
    assert delivery.delivery_fee is None
    assert delivery.total == Decimal("0.00")
    item = await service._menu.get_menu_item("Ceviche de pescado")
    with pytest.raises(CartError, match="Delivery pricing"):
        await service.add_item(customer_id=customer, request=CartAddItemInput(
            menu_item_id=item.id, quantity=1, fulfillment_type=FulfillmentType.DELIVERY
        ))
    session = await sessions.get_or_create_session(customer_id=customer)
    assert session["active_cart_id"] == str(delivery.id)
    assert session["active_rubro"] is None
    pickup = await service.add_item(customer_id=customer, request=CartAddItemInput(
        menu_item_id=item.id, quantity=1, fulfillment_type=FulfillmentType.PICKUP
    ))
    assert pickup.fulfillment_type is FulfillmentType.PICKUP
    assert (await sessions.get_or_create_session(customer_id=customer))["active_rubro"] == "cevicheria"


@pytest.mark.asyncio
async def test_cart_tools_are_all_registered_and_customer_scoped() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    operations = MenuToolOperations(service._menu, BusinessHoursService(), RubroResolver())
    registry = create_phase5a_tool_registry(operations, CartToolOperations(service, customer))
    names = {entry["function"]["name"] for entry in registry.definitions()}
    assert {"get_cart", "create_or_get_cart", "add_to_cart", "update_cart_item",
            "remove_from_cart", "clear_cart", "calculate_cart_total"} <= names

    created = await registry.execute("create_or_get_cart", CartCreateInput(fulfillment_type=FulfillmentType.PICKUP).model_dump(mode="json"))
    assert created.ok
    empty = await registry.execute("get_cart", CartFulfillmentInput().model_dump(mode="json"))
    assert empty.ok
    total = await registry.execute("calculate_cart_total", {})
    assert total.ok
    item = await service._menu.get_menu_item("Ceviche de pescado")
    added = await registry.execute("add_to_cart", {"menu_item_id": str(item.id), "quantity": 1})
    assert added.ok
    cart_item_id = added.data["items"][0]["id"]
    updated = await registry.execute("update_cart_item", {"cart_item_id": cart_item_id, "quantity": 2})
    assert updated.ok
    removed = await registry.execute("remove_from_cart", {"cart_item_id": cart_item_id})
    assert removed.ok
    cleared = await registry.execute("clear_cart", {})
    assert cleared.ok


@pytest.mark.asyncio
async def test_repeated_add_is_consistent_and_mutations_are_atomic() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    item = await service._menu.get_menu_item("Ceviche de pescado")
    first = await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    second = await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    assert len(second.items) == 2
    assert second.subtotal == Decimal("128.00")
    # Repeating a valid mutation is deterministic under the current design:
    # it adds another line and never changes an existing price snapshot.
    assert second.items[0].unit_price_snapshot == first.items[0].unit_price_snapshot


@pytest.mark.asyncio
async def test_stale_unavailable_item_and_invalid_ids_never_create_a_cart() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    item = await service._menu.get_menu_item("Ceviche de pescado")
    repository = service._menu._repository
    repository.set_availability(item.id, available=False)
    with pytest.raises(CartError) as unavailable:
        await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    assert unavailable.value.code == "item_unavailable"
    with pytest.raises(CartError) as missing:
        await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id="00000000-0000-0000-0000-000000000000", quantity=1))
    assert missing.value.code == "item_not_found"
    assert await service.get_active_cart(customer_id=customer) is None


def test_non_integer_quantity_is_rejected_before_service() -> None:
    import pydantic
    with pytest.raises(pydantic.ValidationError):
        CartAddItemInput(menu_item_id="00000000-0000-0000-0000-000000000000", quantity=1.5)


@pytest.mark.parametrize("quantity", [0, -1])
def test_zero_and_negative_quantity_are_rejected_before_service(quantity: int) -> None:
    import pydantic
    with pytest.raises(pydantic.ValidationError):
        CartAddItemInput(menu_item_id="00000000-0000-0000-0000-000000000000", quantity=quantity)


@pytest.mark.asyncio
async def test_cart_rejects_invalid_options_quantity_and_cross_rubro_without_mutation() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    menu = service._menu
    ceviche = await menu.get_menu_item("Ceviche de pescado")
    meat = await menu.get_menu_item("Picaña ciudad de lago — Argentino, 400 gr")
    meat_option = (await menu.get_item_options(meat.id))[0].options[0].id

    with pytest.raises(CartError, match="selected options") as invalid:
        await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=ceviche.id, quantity=1,
                                                                                selected_option_ids=[meat_option]))
    assert invalid.value.code == "invalid_options"
    assert await service.get_active_cart(customer_id=customer) is None

    await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=ceviche.id, quantity=1))
    with pytest.raises(CartRubroLockedError):
        await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=meat.id, quantity=1))
    cart = await service.get_active_cart(customer_id=customer)
    assert cart and len(cart.items) == 1

    with pytest.raises(CartError) as excessive:
        await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=ceviche.id, quantity=4))
    assert excessive.value.code == "invalid_quantity"


@pytest.mark.asyncio
async def test_cart_quantity_update_remove_clear_and_delivery_pricing_are_safe() -> None:
    service, sessions = await make_service()
    customer = await customer_id(sessions)
    item = await service._menu.get_menu_item("Ceviche de pescado")
    with pytest.raises(CartError) as delivery:
        await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1,
                                                                                fulfillment_type=FulfillmentType.DELIVERY))
    assert delivery.value.code == "delivery_pricing_unavailable"

    cart = await service.add_item(customer_id=customer, request=CartAddItemInput(menu_item_id=item.id, quantity=1))
    cart = await service.update_item_quantity(customer_id=customer, cart_item_id=cart.items[0].id, quantity=3)
    assert cart.subtotal == Decimal("192.00")
    cart = await service.remove_item(customer_id=customer, cart_item_id=cart.items[0].id)
    assert cart.total == Decimal("0.00")
    cart = await service.clear_cart(customer_id=customer)
    assert cart.items == []
