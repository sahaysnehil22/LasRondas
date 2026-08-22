"""Minimal authenticated staff API for operational actions.

All endpoints require a Bearer token matching the ``STAFF_API_KEY`` environment
variable.  Customer-facing Groq tools do NOT have access to these endpoints.
"""
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

from app.models.domain import EscalationStatus, OrderStatus

router = APIRouter(prefix="/staff", tags=["staff"])
_bearer = HTTPBearer()


# ---- Auth dependency ----

async def _require_staff(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(_bearer),  # noqa: B008
) -> str:
    settings = request.app.state.settings
    configured_key = settings.staff_api_key.get_secret_value() if settings.staff_api_key else None
    if not configured_key or credentials.credentials != configured_key:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or missing staff API key.")
    return credentials.credentials


# ---- Request / response models ----

class _StaffActionResult(BaseModel):
    ok: bool = True
    detail: str | None = None


class _PaymentReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payment_id: UUID
    action: str = Field(pattern="^(approve|reject)$")
    reviewed_by: str = "staff"
    rejection_reason: str | None = None


class _ReservationReviewBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reservation_id: UUID
    action: str = Field(pattern="^(confirm|reject)$")
    reviewed_by: str = "staff"
    rejection_reason: str | None = None


class _ItemAvailabilityBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    item_id: UUID
    available: bool


class _BusyModeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    estimated_delay_minutes: int = 60
    updated_by: str = "staff"


class _OrderTransitionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    order_id: UUID
    customer_id: UUID
    target_status: OrderStatus


class _EscalationActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    escalation_id: UUID
    action: str = Field(pattern="^(acknowledge|resolve)$")
    assigned_to: str = "staff"


# ---- Endpoints ----

@router.post("/payments/review", response_model=_StaffActionResult, dependencies=[Depends(_require_staff)])
async def review_payment(body: _PaymentReviewBody, request: Request) -> _StaffActionResult:
    payment_service = request.app.state.payment_service
    if body.action == "approve":
        await payment_service.approve_payment(body.payment_id, reviewed_by=body.reviewed_by)
        return _StaffActionResult(detail="Payment approved.")
    await payment_service.reject_payment(
        body.payment_id, rejection_reason=body.rejection_reason, reviewed_by=body.reviewed_by,
    )
    return _StaffActionResult(detail="Payment rejected.")


@router.get("/payments/pending", dependencies=[Depends(_require_staff)])
async def list_pending_payments(request: Request) -> list:
    return [p.model_dump(mode="json") for p in await request.app.state.payment_service.get_pending_reviews()]


@router.post("/reservations/review", response_model=_StaffActionResult, dependencies=[Depends(_require_staff)])
async def review_reservation(body: _ReservationReviewBody, request: Request) -> _StaffActionResult:
    reservation_service = request.app.state.reservation_service
    if body.action == "confirm":
        await reservation_service.confirm_reservation(
            reservation_id=body.reservation_id, reviewed_by=body.reviewed_by,
        )
        return _StaffActionResult(detail="Reservation confirmed.")
    await reservation_service.reject_reservation(
        reservation_id=body.reservation_id,
        rejection_reason=body.rejection_reason,
        reviewed_by=body.reviewed_by,
    )
    return _StaffActionResult(detail="Reservation rejected.")


@router.get("/reservations/pending", dependencies=[Depends(_require_staff)])
async def list_pending_reservations(request: Request) -> list:
    return [r.model_dump(mode="json") for r in await request.app.state.reservation_service.get_pending_reviews()]


@router.post("/menu/availability", response_model=_StaffActionResult, dependencies=[Depends(_require_staff)])
async def set_item_availability(body: _ItemAvailabilityBody, request: Request) -> _StaffActionResult:
    operational_service = request.app.state.operational_service
    if body.available:
        await operational_service.mark_item_available(body.item_id)
        return _StaffActionResult(detail="Item marked available.")
    await operational_service.mark_item_unavailable(body.item_id)
    return _StaffActionResult(detail="Item marked unavailable.")


@router.post("/busy-mode", response_model=_StaffActionResult, dependencies=[Depends(_require_staff)])
async def set_busy_mode(body: _BusyModeBody, request: Request) -> _StaffActionResult:
    operational_service = request.app.state.operational_service
    if body.enabled:
        await operational_service.enable_busy_mode(
            estimated_delay_minutes=body.estimated_delay_minutes, updated_by=body.updated_by,
        )
        return _StaffActionResult(detail="Busy mode enabled.")
    await operational_service.disable_busy_mode(updated_by=body.updated_by)
    return _StaffActionResult(detail="Busy mode disabled.")


@router.post("/orders/transition", response_model=_StaffActionResult, dependencies=[Depends(_require_staff)])
async def transition_order(body: _OrderTransitionBody, request: Request) -> _StaffActionResult:
    order_service = request.app.state.order_service
    await order_service.transition(
        customer_id=body.customer_id, order_id=body.order_id, target=body.target_status,
    )
    return _StaffActionResult(detail=f"Order transitioned to {body.target_status.value}.")


@router.post("/escalations/action", response_model=_StaffActionResult, dependencies=[Depends(_require_staff)])
async def action_escalation(body: _EscalationActionBody, request: Request) -> _StaffActionResult:
    operational_service = request.app.state.operational_service
    if body.action == "acknowledge":
        await operational_service.acknowledge_escalation(body.escalation_id, assigned_to=body.assigned_to)
        return _StaffActionResult(detail="Escalation acknowledged.")
    await operational_service.resolve_escalation(body.escalation_id, assigned_to=body.assigned_to)
    return _StaffActionResult(detail="Escalation resolved.")


@router.get("/escalations", dependencies=[Depends(_require_staff)])
async def list_escalations(
    request: Request,
    status_filter: EscalationStatus | None = None,
) -> list:
    return [
        e.model_dump(mode="json")
        for e in await request.app.state.operational_service.list_escalations(status=status_filter)
    ]
