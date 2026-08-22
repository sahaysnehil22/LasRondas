from decimal import ROUND_HALF_UP, Decimal

from app.models.domain import FulfillmentType, MenuItem, PriceQuote

PENNY = Decimal("0.01")


class DeliveryPriceUnavailableError(ValueError):
    """Delivery-specific prices are intentionally never inferred from another channel."""


def item_unit_price(item: MenuItem, fulfillment_type: FulfillmentType) -> Decimal:
    # Per business rules, menu item prices are fixed across Dine-in, Pickup, and Delivery.
    # Delivery fee is applied separately at the order/cart level based on delivery zone.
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
