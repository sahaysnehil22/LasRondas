from decimal import ROUND_HALF_UP, Decimal

from app.models.domain import FulfillmentType, MenuItem, PriceQuote

PENNY = Decimal("0.01")


class DeliveryPriceUnavailableError(ValueError):
    """Delivery-specific prices are intentionally never inferred from another channel."""


def item_unit_price(item: MenuItem, fulfillment_type: FulfillmentType) -> Decimal:
    if fulfillment_type is FulfillmentType.DELIVERY:
        if item.delivery_price is None:
            raise DeliveryPriceUnavailableError(
                f"Delivery price for {item.name!r} requires staff configuration."
            )
        return item.delivery_price
    # Las Rondas currently uses the same authoritative menu price for dine-in
    # and pickup. Delivery is intentionally separate and is never inferred.
    return item.pickup_price


def quote_item(item: MenuItem, fulfillment_type: FulfillmentType, quantity: int) -> PriceQuote:
    if quantity < 1:
        raise ValueError("Quantity must be at least one.")
    unit_price = item_unit_price(item, fulfillment_type)
    return PriceQuote(
        item_name=item.name,
        fulfillment_type=fulfillment_type,
        unit_price=unit_price.quantize(PENNY, rounding=ROUND_HALF_UP),
        quantity=quantity,
        subtotal=(unit_price * quantity).quantize(PENNY, rounding=ROUND_HALF_UP),
    )
