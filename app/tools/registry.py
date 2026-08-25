import json
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.models.domain import Rubro
from app.schemas.cart import (
    CartAddItemInput,
    CartCreateInput,
    CartFulfillmentInput,
    CartItemMutationInput,
    CartQuantityInput,
)
from app.schemas.operational import (
    OperationalStatusInput,
    StaffAssistanceInput,
)
from app.schemas.orders import (
    CheckoutRequest,
    CreateOrderInput,
    OrderCancellationInput,
    OrderModificationInput,
    OrderStatusInput,
)
from app.schemas.payments import (
    PaymentInstructionsInput,
    PaymentProofInput,
    PaymentStatusInput,
)
from app.schemas.reservations import (
    CreateReservationInput,
    ReservationCancelInput,
    ReservationChangeInput,
    ReservationStatusInput,
)
from app.tools.cart import CartToolOperations
from app.tools.delivery import DeliveryToolOperations, ResolveDeliveryZoneInput
from app.tools.menu import MenuToolOperations
from app.tools.operational import OperationalToolOperations
from app.tools.orders import OrderToolOperations
from app.tools.payments import PaymentToolOperations
from app.tools.reservations import ReservationToolOperations


class StrictToolInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EmptyInput(StrictToolInput):
    pass


class RubroInput(StrictToolInput):
    rubro: Any | None = None

    @field_validator("rubro", mode="before")
    @classmethod
    def _coerce_rubro(cls, value: Any) -> Rubro | None:
        if value is None:
            return None
        val_str = str(value).lower().strip()
        if "ceviche" in val_str or "marino" in val_str:
            return Rubro.CEVICHERIA
        if "carne" in val_str or "parrilla" in val_str:
            return Rubro.CARNES
        try:
            return Rubro(val_str)
        except ValueError:
            return None


class SearchMenuInput(RubroInput):
    query: str = Field(min_length=1, max_length=120)


class MenuItemInput(RubroInput):
    identifier: str = Field(min_length=1, max_length=200)


class ItemIdInput(StrictToolInput):
    item_id: UUID


class ToolExecutionResult(BaseModel):
    ok: bool
    tool_name: str
    data: Any | None = None
    error: dict[str, str] | None = None


ToolHandler = Callable[[BaseModel], Awaitable[Any]]


class ToolRegistry:
    def __init__(self) -> None:
        self._tools: dict[str, tuple[type[BaseModel], str, ToolHandler]] = {}

    def register(self, name: str, description: str, input_model: type[BaseModel], handler: ToolHandler) -> None:
        if name in self._tools:
            raise ValueError(f"Tool already registered: {name}")
        self._tools[name] = (input_model, description, handler)

    def definitions(self) -> list[dict[str, Any]]:
        raw_defs = [
            {"type": "function", "function": {"name": name, "description": description,
             "parameters": input_model.model_json_schema()}}
            for name, (input_model, description, _) in self._tools.items()
        ]
        return self._sanitize_schemas(raw_defs)

    @staticmethod
    def _sanitize_schemas(definitions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        sanitized = []
        for item in definitions:
            item_copy = json.loads(json.dumps(item))
            params = item_copy.get("function", {}).get("parameters", {})
            props = params.get("properties", {})
            for prop_name, prop_val in list(props.items()):
                if isinstance(prop_val, dict):
                    if "$ref" in prop_val or any("$ref" in str(v) for v in prop_val.values()):
                        props[prop_name] = {
                            "type": ["string", "null"],
                            "default": None,
                            "description": f"{prop_name} parameter",
                        }
                    elif "anyOf" in prop_val:
                        prop_val.clear()
                        prop_val["type"] = ["string", "null"]
                        prop_val["default"] = None
                        if prop_name == "rubro":
                            prop_val["description"] = "Section of the menu (cevicheria or carnes)."
            if "$defs" in params:
                del params["$defs"]
            sanitized.append(item_copy)
        return sanitized



    async def execute(self, name: str, raw_arguments: str | dict[str, Any]) -> ToolExecutionResult:
        registered = self._tools.get(name)
        if not registered:
            return ToolExecutionResult(ok=False, tool_name=name, error={"code": "unknown_tool", "message": "Tool is not approved."})
        input_model, _, handler = registered
        try:
            arguments = json.loads(raw_arguments) if isinstance(raw_arguments, str) else raw_arguments
            if not isinstance(arguments, dict):
                raise TypeError("Tool arguments must be a JSON object.")
            validated = input_model.model_validate(arguments)
        except (json.JSONDecodeError, TypeError, ValidationError):
            return ToolExecutionResult(ok=False, tool_name=name, error={"code": "invalid_arguments", "message": "Tool arguments failed validation."})
        try:
            result = await handler(validated)
            data = result.model_dump(mode="json") if isinstance(result, BaseModel) else [
                value.model_dump(mode="json") if isinstance(value, BaseModel) else value for value in result
            ] if isinstance(result, list) else result
            return ToolExecutionResult(ok=True, tool_name=name, data=data)
        except Exception:  # noqa: BLE001 - handlers are an intentional safety boundary.
            return ToolExecutionResult(ok=False, tool_name=name, error={"code": "tool_execution_failed", "message": "Tool execution failed."})


def create_phase4_tool_registry(operations: MenuToolOperations, delivery: DeliveryToolOperations | None = None) -> ToolRegistry:
    registry = ToolRegistry()
    registry.register("get_business_status", "Get backend-calculated operating status and schedule for Cevichería and Carnes & Parrillas in Peru local time.", EmptyInput, lambda _: _value(operations.get_business_status()))
    registry.register("get_available_rubros", "Get rubros currently open.", EmptyInput, lambda _: _value(operations.get_available_rubros()))
    registry.register("get_menu_categories", "List menu categories.", RubroInput, lambda value: operations.get_menu_categories(value.rubro))
    registry.register("search_menu", "Search the configured digital menu.", SearchMenuInput, lambda value: operations.search_menu(value.query, value.rubro))



    registry.register("get_menu_item", "Get one menu item by exact name or ID.", MenuItemInput, lambda value: operations.get_menu_item(value.identifier, value.rubro))
    registry.register("get_item_options", "Get valid customization options, side dishes, and extras for a selected menu item before adding to cart.", ItemIdInput, lambda value: operations.get_item_options(value.item_id))
    registry.register("check_item_availability", "Check if a menu item is orderable.", ItemIdInput, lambda value: operations.check_item_availability(value.item_id))
    if delivery is not None:
        registry.register("resolve_delivery_zone", "Identify Huamanga delivery zone and fee for a customer address or landmark.", ResolveDeliveryZoneInput, delivery.resolve_delivery_zone)
    return registry



def create_phase5a_tool_registry(operations: MenuToolOperations, cart: CartToolOperations) -> ToolRegistry:
    registry = create_phase4_tool_registry(operations)
    registry.register("get_cart", "Get the customer's active cart.", CartFulfillmentInput, cart.get_cart)
    registry.register("create_or_get_cart", "Create or retrieve the customer's active cart.", CartCreateInput, cart.create_or_get_cart)
    registry.register("add_to_cart", "Add an available menu item with valid options to the active cart.", CartAddItemInput, cart.add_to_cart)
    registry.register("update_cart_item", "Update an active cart item quantity.", CartQuantityInput, cart.update_cart_item)
    registry.register("remove_from_cart", "Remove one item from the active cart.", CartItemMutationInput, cart.remove_from_cart)
    registry.register("clear_cart", "Remove all items from the active cart.", CartFulfillmentInput, cart.clear_cart)
    registry.register("calculate_cart_total", "Calculate authoritative active cart totals.", CartFulfillmentInput, cart.calculate_cart_total)
    return registry


def create_phase5b_tool_registry(operations: MenuToolOperations, cart: CartToolOperations,
                                 orders: OrderToolOperations) -> ToolRegistry:
    registry = create_phase5a_tool_registry(operations, cart)
    registry.register("start_checkout", "Validate cart and prepare an authoritative checkout summary.", CheckoutRequest, orders.start_checkout)
    registry.register("create_order", "Create a confirmed order only after explicit confirmation.", CreateOrderInput, orders.create_order)
    registry.register("get_order_status", "Get the customer's authoritative order status.", OrderStatusInput, orders.get_order_status)
    registry.register("request_order_modification", "Request a safe order modification within its allowed window.", OrderModificationInput, orders.request_order_modification)
    registry.register("request_order_cancellation", "Cancel an eligible order within its allowed window.", OrderCancellationInput, orders.request_order_cancellation)
    return registry


def create_phase5c_tool_registry(
    operations: MenuToolOperations,
    cart: CartToolOperations,
    orders: OrderToolOperations,
    payments: PaymentToolOperations,
) -> ToolRegistry:
    registry = create_phase5b_tool_registry(operations, cart, orders)
    registry.register("get_payment_instructions", "Get configured payment instructions for Yape, Bank Transfer, or Cash.", PaymentInstructionsInput, payments.get_payment_instructions)
    registry.register("submit_payment_proof", "Submit payment reference or initiate payment proof processing.", PaymentProofInput, payments.submit_payment_proof)
    registry.register("get_payment_status", "Get authoritative payment status for an order.", PaymentStatusInput, payments.get_payment_status)
    return registry


def create_phase6_tool_registry(
    operations: MenuToolOperations,
    cart: CartToolOperations,
    orders: OrderToolOperations,
    payments: PaymentToolOperations,
    reservations: ReservationToolOperations,
) -> ToolRegistry:
    registry = create_phase5c_tool_registry(operations, cart, orders, payments)
    registry.register("create_reservation_request", "Submit a table reservation request (collecting customer name, phone, date, time, party size/seats, occasion, and special requests) for staff availability verification.", CreateReservationInput, reservations.create_reservation_request)
    registry.register("get_reservation_status", "Get authoritative status for a table reservation.", ReservationStatusInput, reservations.get_reservation_status)
    registry.register("request_reservation_change", "Request a change (date, time, party size) for a reservation.", ReservationChangeInput, reservations.request_reservation_change)
    registry.register("cancel_reservation_request", "Cancel an active reservation request.", ReservationCancelInput, reservations.cancel_reservation_request)
    return registry


def create_phase7_tool_registry(
    operations: MenuToolOperations,
    cart: CartToolOperations,
    orders: OrderToolOperations,
    payments: PaymentToolOperations,
    reservations: ReservationToolOperations,
    operational: OperationalToolOperations,
    delivery: DeliveryToolOperations | None = None,
) -> ToolRegistry:
    registry = create_phase6_tool_registry(operations, cart, orders, payments, reservations)
    registry.register("get_operational_status", "Get authoritative restaurant operational status (normal or busy mode).", OperationalStatusInput, operational.get_operational_status)
    registry.register("request_staff_assistance", "Request human staff assistance for special requests, issues, or complex inquiries.", StaffAssistanceInput, operational.request_staff_assistance)
    if delivery is not None:
        registry.register("resolve_delivery_zone", "Identify Huamanga delivery zone and fee for a customer address or landmark.", ResolveDeliveryZoneInput, delivery.resolve_delivery_zone)
    return registry



async def _value(value: Any) -> Any:
    return value



