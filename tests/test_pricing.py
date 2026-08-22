from decimal import Decimal

import pytest

from app.models.domain import FulfillmentType, MenuItem, Rubro
from app.services.pricing import DeliveryPriceUnavailableError, quote_item


def item(delivery_price: Decimal | None = None) -> MenuItem:
    return MenuItem(
        rubro=Rubro.CEVICHERIA,
        category_slug="refrescantes",
        name="Ceviche de pescado",
        dine_in_price=Decimal("64.00"),
        pickup_price=Decimal("64.00"),
        delivery_price=delivery_price,
    )


def test_pickup_uses_configured_pickup_price() -> None:
    quote = quote_item(item(), FulfillmentType.PICKUP, 2)
    assert quote.unit_price == Decimal("64.00")
    assert quote.subtotal == Decimal("128.00")


def test_delivery_price_is_never_guessed() -> None:
    with pytest.raises(DeliveryPriceUnavailableError):
        quote_item(item(), FulfillmentType.DELIVERY, 1)


def test_delivery_uses_only_explicit_delivery_price() -> None:
    quote = quote_item(item(Decimal("70.00")), FulfillmentType.DELIVERY, 3)
    assert quote.subtotal == Decimal("210.00")


def test_quantity_must_be_positive() -> None:
    with pytest.raises(ValueError, match="at least one"):
        quote_item(item(), FulfillmentType.PICKUP, 0)
