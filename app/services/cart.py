from decimal import ROUND_HALF_UP, Decimal
from uuid import UUID

from app.models.domain import FulfillmentType, Rubro
from app.repositories.cart import CartRepository
from app.repositories.whatsapp import CustomerSessionRepository
from app.schemas.cart import CartAddItemInput, CartResult, SelectedOptionSnapshot
from app.services.menu import InvalidItemOptionError, MenuItemNotFoundError, MenuService
from app.services.pricing import PENNY


class CartError(ValueError):
    """Business-safe cart error with a stable machine-readable code."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class CartNotFoundError(CartError):
    def __init__(self) -> None:
        super().__init__("cart_not_found", "No active cart was found.")


class CartRubroLockedError(CartError):
    def __init__(self) -> None:
        super().__init__("cart_rubro_locked", "The active cart belongs to another restaurant section.")


class CartService:
    def __init__(self, *, carts: CartRepository, menu: MenuService, sessions: CustomerSessionRepository,
                 max_quantity: int) -> None:
        self._carts = carts
        self._menu = menu
        self._sessions = sessions
        self._max_quantity = max_quantity

    async def get_active_cart(self, *, customer_id: UUID) -> CartResult | None:
        cart = await self._carts.get_active_cart(customer_id=customer_id)
        return self._with_totals(cart) if cart else None

    async def get_cart(self, *, customer_id: UUID, cart_id: UUID) -> CartResult:
        cart = await self._carts.get_cart(cart_id=cart_id, customer_id=customer_id)
        if cart is None:
            raise CartNotFoundError()
        return self._with_totals(cart)

    async def create_or_get_cart(self, *, customer_id: UUID,
                                 fulfillment_type: FulfillmentType = FulfillmentType.PICKUP) -> CartResult:
        cart = await self._carts.get_active_cart(customer_id=customer_id)
        if cart is None:
            cart = await self._carts.create_active_cart(
                customer_id=customer_id, rubro=Rubro.CEVICHERIA, fulfillment_type=fulfillment_type
            )
            await self._sessions.update_session(customer_id=customer_id, changes={"active_cart_id": str(cart.id)})
        elif not cart.items and cart.fulfillment_type is not fulfillment_type:
            await self._carts.update_cart_context(cart_id=cart.id, rubro=cart.rubro,
                                                  fulfillment_type=fulfillment_type)
        return await self.get_cart(customer_id=customer_id, cart_id=cart.id)

    async def add_item(self, *, customer_id: UUID, request: CartAddItemInput) -> CartResult:
        self._validate_quantity(request.quantity)
        item = None
        if request.menu_item_id is not None:
            try:
                item = await self._menu.get_menu_item(request.menu_item_id)
            except MenuItemNotFoundError:
                item = None

        if item is None and request.item_name and request.item_name.strip():
            try:
                item = await self._menu.get_menu_item(request.item_name.strip())
            except MenuItemNotFoundError:
                items = await self._menu.search_menu(request.item_name.strip())
                if items:
                    item = items[0]


        if item is None:
            raise CartError("item_not_found", "The menu item was not found.")

        if not item.orderable:
            raise CartError("item_unavailable", "The menu item is not currently available.")
        try:
            option_ids = await self._menu.validate_item_options(item.id, request.selected_option_ids)
        except InvalidItemOptionError as exc:
            raise CartError("invalid_options", "The selected options are not valid for this item.") from exc
        options = await self._selected_options(item.id, option_ids)
        base_price = item.pickup_price
        unit_price = (base_price + sum((option.price_delta for option in options), Decimal("0.00"))).quantize(
            PENNY, rounding=ROUND_HALF_UP
        )
        subtotal = (unit_price * request.quantity).quantize(PENNY, rounding=ROUND_HALF_UP)
        cart = await self._carts.get_active_cart(customer_id=customer_id)
        if cart is not None:
            if cart.items and cart.rubro is not item.rubro:
                raise CartRubroLockedError()
            if not cart.items and (cart.rubro is not item.rubro or cart.fulfillment_type is not request.fulfillment_type):
                await self._carts.update_cart_context(cart_id=cart.id, rubro=item.rubro,
                                                      fulfillment_type=request.fulfillment_type)
                cart = cart.model_copy(update={"rubro": item.rubro, "fulfillment_type": request.fulfillment_type})

        else:
            cart = await self._carts.create_active_cart(
                customer_id=customer_id, rubro=item.rubro, fulfillment_type=request.fulfillment_type
            )
        await self._sessions.update_session(customer_id=customer_id, changes={
            "active_cart_id": str(cart.id), "active_rubro": item.rubro.value,
        })
        await self._carts.add_item(cart_id=cart.id, menu_item_id=item.id, item_name=item.name,
                                   quantity=request.quantity, selected_options=options,
                                   unit_price_snapshot=unit_price, subtotal=subtotal)
        return await self.get_cart(customer_id=customer_id, cart_id=cart.id)

    async def update_item_quantity(self, *, customer_id: UUID, cart_item_id: UUID, quantity: int) -> CartResult:
        self._validate_quantity(quantity)
        cart = await self._require_active(customer_id)
        line = next((item for item in cart.items if item.id == cart_item_id), None)
        if line is None:
            raise CartError("cart_item_not_found", "That item is not in the active cart.")
        subtotal = (line.unit_price_snapshot * quantity).quantize(PENNY, rounding=ROUND_HALF_UP)
        await self._carts.update_item_quantity(cart_id=cart.id, cart_item_id=cart_item_id,
                                                quantity=quantity, subtotal=subtotal)
        return await self.get_cart(customer_id=customer_id, cart_id=cart.id)

    async def remove_item(self, *, customer_id: UUID, cart_item_id: UUID) -> CartResult:
        cart = await self._require_active(customer_id)
        if not await self._carts.remove_item(cart_id=cart.id, cart_item_id=cart_item_id):
            raise CartError("cart_item_not_found", "That item is not in the active cart.")
        return await self.get_cart(customer_id=customer_id, cart_id=cart.id)

    async def clear_cart(self, *, customer_id: UUID) -> CartResult:
        cart = await self._require_active(customer_id)
        await self._carts.clear_cart(cart_id=cart.id)
        return await self.get_cart(customer_id=customer_id, cart_id=cart.id)

    async def _require_active(self, customer_id: UUID) -> CartResult:
        cart = await self._carts.get_active_cart(customer_id=customer_id)
        if cart is None:
            raise CartNotFoundError()
        return cart

    def _validate_quantity(self, quantity: int) -> None:
        if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 1 or quantity > self._max_quantity:
            raise CartError("invalid_quantity", "The requested quantity is outside the allowed range.")

    async def _selected_options(self, item_id: UUID, option_ids: list[UUID]) -> list[SelectedOptionSnapshot]:
        all_options = [option for group in await self._menu.get_item_options(item_id) for option in group.options]
        by_id = {option.id: option for option in all_options}
        return [SelectedOptionSnapshot(id=option_id, name=by_id[option_id].name,
                                       price_delta=by_id[option_id].price_delta) for option_id in option_ids]

    @staticmethod
    def _base_price(pickup_price: Decimal, delivery_price: Decimal | None,
                    fulfillment_type: FulfillmentType) -> Decimal:
        return pickup_price

    @staticmethod
    def _with_totals(cart: CartResult, resolved_delivery_fee: Decimal | None = None) -> CartResult:
        subtotal = sum((item.subtotal for item in cart.items), Decimal("0.00")).quantize(PENNY, rounding=ROUND_HALF_UP)
        if cart.fulfillment_type is FulfillmentType.DELIVERY:
            fee = resolved_delivery_fee if resolved_delivery_fee is not None else cart.delivery_fee
            if fee is not None:
                total = (subtotal + fee).quantize(PENNY, rounding=ROUND_HALF_UP)
                pending = False
            else:
                total = subtotal
                pending = True
        else:
            fee = Decimal("0.00")
            total = subtotal
            pending = False
        return cart.model_copy(update={"subtotal": subtotal, "total": total,
                                       "delivery_fee": fee,
                                       "delivery_pricing_pending": pending})

