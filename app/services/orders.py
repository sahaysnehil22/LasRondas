from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any
from uuid import UUID, uuid4

import structlog

from app.models.domain import FulfillmentType, OrderStatus, PaymentMethod, PaymentStatus

logger = structlog.get_logger(__name__)

from app.repositories.cart import CartRepository
from app.repositories.orders import OrderRepository
from app.schemas.cart import SelectedOptionSnapshot
from app.schemas.orders import CheckoutRequest, CreateOrderInput, OrderItemResult, OrderResult
from app.services.cart import CartService
from app.services.menu import InvalidItemOptionError, MenuItemNotFoundError, MenuService
from app.services.pricing import PENNY


class OrderError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


_TRANSITIONS = {
    OrderStatus.CONFIRMED: {OrderStatus.PREPARING, OrderStatus.CANCELLED},
    OrderStatus.PREPARING: {OrderStatus.READY_FOR_PICKUP, OrderStatus.READY_FOR_DELIVERY, OrderStatus.CANCELLED},
    OrderStatus.READY_FOR_PICKUP: {OrderStatus.PICKED_UP},
    OrderStatus.READY_FOR_DELIVERY: {OrderStatus.OUT_FOR_DELIVERY},
    OrderStatus.OUT_FOR_DELIVERY: {OrderStatus.DELIVERED},
}


class OrderService:
    def __init__(self, *, carts: CartService, cart_repository: CartRepository, menu: MenuService,

                 orders: OrderRepository, change_window_minutes: int, delivery_fee: Decimal | None = None,
                 delivery_zone_service: Any = None,
                 reporting_service: Any = None, feedback_service: Any = None,
                 settings: Any = None, sender: Any = None) -> None:
        self._carts = carts
        self._cart_repository = cart_repository
        self._menu = menu
        self._orders = orders
        self._change_window_minutes = change_window_minutes
        self._delivery_fee = delivery_fee
        self._delivery_zone_service = delivery_zone_service
        self._reporting = reporting_service
        self._feedback = feedback_service
        self._settings = settings
        self._sender = sender

    async def start_checkout(self, *, customer_id: UUID, request: CheckoutRequest) -> dict:
        order = await self._validated_snapshot(customer_id=customer_id, request=request)
        return {"requires_explicit_confirmation": True, "summary": order.model_dump(mode="json")}

    async def create_order(self, *, customer_id: UUID, request: CreateOrderInput) -> OrderResult:
        if not request.confirmed:
            raise OrderError("confirmation_required", "Explicit customer confirmation is required.")
        existing = await self._orders.get_by_idempotency(customer_id=customer_id, idempotency_key=request.idempotency_key)
        if existing:
            await self._trigger_reporting(existing)
            await self._notify_staff_order(existing)
            return existing
        order = await self._validated_snapshot(customer_id=customer_id, request=request)
        created = await self._orders.create(order)
        if created.id == order.id:
            await self._cart_repository.checkout_cart(cart_id=order.cart_id)
        await self._trigger_reporting(created)
        await self._notify_staff_order(created)
        return created

    async def _notify_staff_order(self, order: OrderResult) -> None:
        if self._sender and self._settings:
            recipient = self._settings.effective_staff_whatsapp_recipient
            if recipient:
                items_summary = ", ".join(f"{item.quantity}x {item.item_name}" for item in order.items)
                if order.notes:
                    items_summary += f"\n📝 *Notas:* {order.notes}"

                if order.fulfillment_type is FulfillmentType.PICKUP:
                    fee_prompt = "🛵 *Tipo:* PICKUP (Recojo en tienda)"
                elif order.delivery_fee is not None and order.delivery_fee > 0:
                    fee_prompt = f"🚚 *Costo de Envío:* S/ {order.delivery_fee} (Calculado por sistema)"
                else:
                    short_id = str(order.id)[:8].lower()
                    fee_prompt = f"💬 *Para asignar costo de envío al cliente, responde:* `TARIFA {short_id} 9.00`"


                text = (
                    f"🔔 *¡NUEVO PEDIDO RECIBIDO!* 🍽️\n\n"
                    f"📌 *Pedido:* #{str(order.id)[:8].upper()}\n"
                    f"👤 *Cliente:* {order.customer_name}\n"
                    f"📞 *Teléfono:* {order.customer_phone}\n"
                    f"📍 *Dirección:* {order.delivery_address or 'Por confirmar'}\n"
                    f"🛵 *Tipo:* {order.fulfillment_type.value.upper()}\n"
                    f"🍲 *Platos:* {items_summary}\n"
                    f"💰 *Subtotal:* S/ {order.subtotal}\n"
                    f"💳 *Pago:* {order.payment_method.value.upper()}\n\n"
                    f"{fee_prompt}"
                )


                try:
                    await self._sender.send_text(to=recipient, body=text)
                    logger.info("staff_order_notification_sent", recipient=recipient, order_id=str(order.id))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("staff_order_notification_failed", recipient=recipient, error=str(exc))



    async def get_order_status(self, *, customer_id: UUID, order_id: UUID | None = None) -> OrderResult:
        order = await (self._orders.get(order_id=order_id, customer_id=customer_id) if order_id
                       else self._orders.latest(customer_id=customer_id))
        if order is None:
            raise OrderError("order_not_found", "No order was found.")
        return order

    async def transition(self, *, customer_id: UUID, order_id: UUID, target: OrderStatus) -> OrderResult:
        order = await self.get_order_status(customer_id=customer_id, order_id=order_id)
        if target not in _TRANSITIONS.get(order.status, set()):
            raise OrderError("invalid_order_transition", "That order status transition is not allowed.")
        if target is OrderStatus.READY_FOR_PICKUP and order.fulfillment_type is not FulfillmentType.PICKUP:
            raise OrderError("invalid_order_transition", "This order is not for pickup.")
        if target in {OrderStatus.READY_FOR_DELIVERY, OrderStatus.OUT_FOR_DELIVERY, OrderStatus.DELIVERED} and order.fulfillment_type is not FulfillmentType.DELIVERY:
            raise OrderError("invalid_order_transition", "This order is not for delivery.")
        updated = await self._orders.update_status(order_id=order.id, status=target)
        await self._trigger_reporting(updated)
        await self._trigger_feedback(updated)
        return updated

    async def request_cancellation(self, *, customer_id: UUID, order_id: UUID | None, now: datetime | None = None) -> OrderResult:
        order = await self.get_order_status(customer_id=customer_id, order_id=order_id)
        moment = now or datetime.now(UTC)
        if moment > order.cancellation_deadline:
            raise OrderError("manual_handling_required", "The cancellation window has expired.")
        if OrderStatus.CANCELLED not in _TRANSITIONS.get(order.status, set()):
            raise OrderError("invalid_order_state", "This order can no longer be cancelled automatically.")
        updated = await self._orders.update_status(order_id=order.id, status=OrderStatus.CANCELLED)
        await self._trigger_reporting(updated)
        return updated

    async def request_modification(self, *, customer_id: UUID, order_id: UUID | None, request: str,
                                   now: datetime | None = None) -> dict:
        order = await self.get_order_status(customer_id=customer_id, order_id=order_id)
        if (now or datetime.now(UTC)) > order.modification_deadline:
            raise OrderError("manual_handling_required", "The modification window has expired.")
        if order.status is not OrderStatus.CONFIRMED:
            raise OrderError("invalid_order_state", "This order cannot be modified automatically now.")
        return {"accepted": False, "requires_clarification": True, "order_id": str(order.id), "request": request}

    async def _trigger_reporting(self, order: OrderResult) -> None:
        if self._reporting:
            try:
                await self._reporting.sync_order(order)
            except Exception:  # noqa: BLE001, S110
                pass

    async def _trigger_feedback(self, order: OrderResult) -> None:
        if self._feedback:
            try:
                await self._feedback.schedule_feedback(order)
            except Exception:  # noqa: BLE001, S110
                pass

    async def _validated_snapshot(self, *, customer_id: UUID, request: CheckoutRequest) -> OrderResult:
        cart = await self._carts.get_active_cart(customer_id=customer_id)
        if cart is None or not cart.items:
            raise OrderError("empty_cart", "An active cart with items is required.")

        cart_meta = getattr(cart, "metadata", {}) or {}
        if request.fulfillment_type is FulfillmentType.DELIVERY:
            if not (request.delivery_address or request.delivery_reference):
                if cart_meta.get("delivery_address"):
                    request.delivery_address = str(cart_meta.get("delivery_address"))
                elif cart_meta.get("delivery_zone_name"):
                    request.delivery_address = str(cart_meta.get("delivery_zone_name"))

            if not (request.delivery_address or request.delivery_reference):
                request.delivery_address = "Huamanga"

        items: list[OrderItemResult] = []
        for line in cart.items:
            try:
                menu_item = await self._menu.get_menu_item(line.menu_item_id)
            except MenuItemNotFoundError as exc:
                raise OrderError("cart_validation_failed", "The cart contains an invalid menu item or option.") from exc
            if not menu_item.orderable:
                raise OrderError("cart_validation_failed", "A cart item is no longer available.")
            try:
                option_ids = await self._menu.validate_item_options(line.menu_item_id, [option.id for option in line.selected_options])
            except InvalidItemOptionError as exc:
                raise OrderError("cart_validation_failed", "The cart contains an invalid menu item or option.") from exc
            options = await self._options(menu_item.id, option_ids)
            base = menu_item.pickup_price
            unit = (base + sum((option.price_delta for option in options), Decimal("0.00"))).quantize(PENNY, rounding=ROUND_HALF_UP)
            items.append(OrderItemResult(menu_item_id=menu_item.id, item_name=menu_item.name, quantity=line.quantity,
                                         selected_options=options, unit_price=unit,
                                         subtotal=(unit * line.quantity).quantize(PENNY, rounding=ROUND_HALF_UP)))
        subtotal = sum((line.subtotal for line in items), Decimal("0.00")).quantize(PENNY, rounding=ROUND_HALF_UP)
        if request.fulfillment_type is FulfillmentType.DELIVERY:
            delivery_fee: Decimal | None = None
            cart_meta = getattr(cart, "metadata", {}) or {}
            if self._delivery_zone_service:
                address_text = f"{request.delivery_address or ''} {request.delivery_reference or ''}".strip()
                if not address_text and cart_meta.get("delivery_address"):
                    address_text = str(cart_meta.get("delivery_address"))
                if not address_text and cart_meta.get("delivery_zone_name"):
                    address_text = str(cart_meta.get("delivery_zone_name"))

                match = await self._delivery_zone_service.resolve_location(address_text)
                if match.outside_coverage:
                    raise OrderError("delivery_outside_coverage", match.message)
                if match.matched and match.zone and match.zone.fee is not None:
                    delivery_fee = match.zone.fee
                    if not request.delivery_address:
                        request.delivery_address = match.zone.name
                elif match.ambiguous:
                    raise OrderError("delivery_zone_ambiguous", match.message)
                elif match.matched and match.zone and match.zone.fee is None:
                    raise OrderError("delivery_fee_unresolved", match.message)

            if delivery_fee is None:
                if cart_meta.get("delivery_fee"):
                    try:
                        delivery_fee = Decimal(str(cart_meta.get("delivery_fee")))
                    except Exception:  # noqa: BLE001, S110
                        pass
                if delivery_fee is None:
                    delivery_fee = self._delivery_fee if self._delivery_fee is not None else Decimal("0.00")



        else:
            delivery_fee = Decimal("0.00")

        now = datetime.now(UTC)
        deadline = now + timedelta(minutes=self._change_window_minutes)
        payment_method = request.payment_method
        payment_status = PaymentStatus.NOT_REQUIRED if payment_method is PaymentMethod.CASH else PaymentStatus.PENDING_PAYMENT
        cust_name = request.customer_name if (request.customer_name and request.customer_name.strip()) else "Cliente WhatsApp"
        cust_phone = request.customer_phone if (request.customer_phone and request.customer_phone.strip()) else "whatsapp"
        return OrderResult(id=uuid4(), customer_id=customer_id, cart_id=cart.id, rubro=cart.rubro,
                           fulfillment_type=request.fulfillment_type, status=OrderStatus.CONFIRMED,
                           payment_method=payment_method, payment_status=payment_status,
                           customer_name=cust_name, customer_phone=cust_phone,
                           delivery_address=request.delivery_address, delivery_reference=request.delivery_reference,
                           notes=request.notes, items=items, subtotal=subtotal, delivery_fee=delivery_fee,
                           total=(subtotal + delivery_fee).quantize(PENNY, rounding=ROUND_HALF_UP),
                           idempotency_key=request.idempotency_key, confirmed_at=now,
                           modification_deadline=deadline, cancellation_deadline=deadline)



    async def update_delivery_fee(self, *, order_id: UUID, delivery_fee: Decimal) -> OrderResult:
        fee = delivery_fee.quantize(PENNY, rounding=ROUND_HALF_UP)
        # Fetch current order by order_id to calculate total = subtotal + fee
        existing = await self._orders.get_by_id(order_id=order_id)
        subtotal = existing.subtotal if existing else Decimal("0.00")
        total = (subtotal + fee).quantize(PENNY, rounding=ROUND_HALF_UP)
        row = await self._orders.update_fee_and_total(order_id=order_id, delivery_fee=fee, total=total)
        await self._trigger_reporting(row)
        return row


    async def update_payment_status(self, *, order_id: UUID, payment_status: PaymentStatus) -> OrderResult:
        row = await self._orders.update_payment_status(order_id=order_id, payment_status=payment_status)
        await self._trigger_reporting(row)
        return row

    async def update_status(self, *, order_id: UUID, status: OrderStatus) -> OrderResult:
        row = await self._orders.update_status(order_id=order_id, status=status)
        await self._trigger_reporting(row)
        return row



    async def get_order_by_number(self, order_number: int) -> OrderResult | None:
        return await self._orders.get_by_number(order_number=order_number)

    async def get_order_by_ref(self, ref: str) -> OrderResult | None:
        ref_clean = ref.strip().lower().replace("#", "")
        if not ref_clean:
            return None
        if ref_clean.isdigit():
            num_match = await self._orders.get_by_number(order_number=int(ref_clean))
            if num_match:
                return num_match
        if hasattr(self._orders, "get_by_id_prefix"):
            prefix_match = await self._orders.get_by_id_prefix(prefix=ref_clean)
            if prefix_match:
                return prefix_match
        try:
            val = UUID(ref_clean)
            return await self._orders.get_by_id(order_id=val)
        except (ValueError, TypeError):
            pass
        return None



    async def _options(self, item_id: UUID, option_ids: list[UUID]) -> list[SelectedOptionSnapshot]:
        options = {option.id: option for group in await self._menu.get_item_options(item_id) for option in group.options}
        return [SelectedOptionSnapshot(id=value, name=options[value].name, price_delta=options[value].price_delta)
                for value in option_ids]

