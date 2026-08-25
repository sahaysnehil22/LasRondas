import hashlib
import hmac
from datetime import UTC, datetime
from decimal import Decimal
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import status
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.core.security import verify_meta_signature
from app.main import create_app
from app.models.domain import FulfillmentType, OrderStatus, PaymentMethod, PaymentStatus, Rubro
from app.repositories.cart import InMemoryCartRepository
from app.repositories.feedback import InMemoryFeedbackRepository
from app.repositories.menu import InMemoryMenuRepository
from app.repositories.orders import InMemoryOrderRepository, SupabaseOrderRepository
from app.repositories.whatsapp import InMemoryWhatsAppRepository
from app.schemas.cart import CartAddItemInput
from app.schemas.feedback import FeedbackResult, FeedbackStatus
from app.schemas.orders import CreateOrderInput
from app.services.cart import CartService
from app.services.feedback import FeedbackService
from app.services.menu import MenuService
from app.services.orders import OrderService

# ---- 1. SupabaseOrderRepository Tests ----

def test_supabase_order_repository_hydration() -> None:
    client = MagicMock()
    repo = SupabaseOrderRepository(client)
    order_id = uuid4()
    customer_id = uuid4()
    cart_id = uuid4()
    now = datetime.now(UTC)

    raw_row = {
        "id": str(order_id),
        "customer_id": str(customer_id),
        "cart_id": str(cart_id),
        "rubro": "cevicheria",
        "fulfillment_type": "delivery",
        "payment_method": "cash",
        "payment_status": "not_required",
        "status": "confirmed",
        "customer_name": "Test User",
        "customer_phone": "999888777",
        "delivery_address": "Main St 123",
        "delivery_reference": "Door 2",
        "items_total": "25.00",
        "delivery_fee": "5.00",
        "total": "30.00",
        "idempotency_key": "idem-key-12345",
        "placed_at": now.isoformat(),
        "created_at": now.isoformat(),
        "change_window_ends_at": now.isoformat(),
        "metadata": {
            "notes": "No onions",
            "modification_deadline": now.isoformat(),
            "cancellation_deadline": now.isoformat(),
            "items": [{
                "menu_item_id": str(uuid4()),
                "item_name": "Ceviche Clasico",
                "quantity": 1,
                "selected_options": [],
                "unit_price": "25.00",
                "subtotal": "25.00",
            }],
        },
    }

    hydrated = repo._hydrate(raw_row)
    assert hydrated.id == order_id
    assert hydrated.customer_id == customer_id
    assert hydrated.payment_method == PaymentMethod.CASH
    assert hydrated.payment_status == PaymentStatus.NOT_REQUIRED
    assert hydrated.status == OrderStatus.CONFIRMED
    assert hydrated.delivery_fee == Decimal("5.00")
    assert hydrated.total == Decimal("30.00")
    assert len(hydrated.items) == 1
    assert hydrated.items[0].item_name == "Ceviche Clasico"


# ---- 2. Payment Method in Checkout Tests ----

@pytest.mark.asyncio
async def test_checkout_payment_methods() -> None:
    customer_id = uuid4()
    menu_repo = InMemoryMenuRepository()
    menu_service = MenuService(menu_repo)
    cart_repo = InMemoryCartRepository()
    order_repo = InMemoryOrderRepository()
    sessions_repo = InMemoryWhatsAppRepository()
    cart_service = CartService(carts=cart_repo, menu=menu_service, sessions=sessions_repo, max_quantity=20)

    items = await menu_service.search_menu("Ceviche", Rubro.CEVICHERIA)
    ceviche = items[0]

    await cart_service.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(menu_item_id=ceviche.id, quantity=1, fulfillment_type=FulfillmentType.PICKUP),
    )

    order_service = OrderService(
        carts=cart_service,
        cart_repository=cart_repo,
        menu=menu_service,
        orders=order_repo,
        change_window_minutes=5,
    )

    # Test Yape (prepaid -> PENDING_PAYMENT)
    req_yape = CreateOrderInput(
        customer_name="Juan",
        customer_phone="999888777",
        fulfillment_type=FulfillmentType.PICKUP,
        payment_method=PaymentMethod.YAPE,
        idempotency_key="idem-yape-123456",
        confirmed=True,
    )
    order_yape = await order_service.create_order(customer_id=customer_id, request=req_yape)
    assert order_yape.payment_method == PaymentMethod.YAPE
    assert order_yape.payment_status == PaymentStatus.PENDING_PAYMENT

    # Test Cash (postpaid -> NOT_REQUIRED)
    await cart_service.add_item(
        customer_id=customer_id,
        request=CartAddItemInput(menu_item_id=ceviche.id, quantity=1, fulfillment_type=FulfillmentType.PICKUP),
    )
    req_cash = CreateOrderInput(
        customer_name="Juan",
        customer_phone="999888777",
        fulfillment_type=FulfillmentType.PICKUP,
        payment_method=PaymentMethod.CASH,
        idempotency_key="idem-cash-123456",
        confirmed=True,
    )
    order_cash = await order_service.create_order(customer_id=customer_id, request=req_cash)
    assert order_cash.payment_method == PaymentMethod.CASH
    assert order_cash.payment_status == PaymentStatus.NOT_REQUIRED


# ---- 3. Feedback Delivery Reliability Tests ----

@pytest.mark.asyncio
async def test_feedback_send_failure_remains_pending() -> None:
    feedback_repo = InMemoryFeedbackRepository()
    failing_sender = AsyncMock()
    failing_sender.send_text.side_effect = RuntimeError("WhatsApp API connection failed")

    feedback_service = FeedbackService(
        feedback_repository=feedback_repo,
        sender=failing_sender,
    )

    order_id = uuid4()
    customer_id = uuid4()
    now = datetime.now(UTC)

    fb = FeedbackResult(
        id=uuid4(),
        order_id=order_id,
        customer_id=customer_id,
        status=FeedbackStatus.PENDING,
        created_at=now,
        updated_at=now,
    )
    await feedback_repo.create(fb)

    # Trigger send job with failing sender
    await feedback_service.send_feedback_request_job({"feedback_id": str(fb.id), "phone": "999888777"})

    # Verify status remained PENDING and was not updated to REQUESTED
    reloaded = await feedback_repo.get(fb.id)
    assert reloaded is not None
    assert reloaded.status == FeedbackStatus.PENDING


# ---- 4. Webhook Signature Security Tests ----

def test_verify_meta_signature_production_enforcement() -> None:
    # In production without secret -> False
    assert not verify_meta_signature(
        body=b"{}", signature_header=None, app_secret=None, app_env="production"
    )
    # In development without secret -> True (bypass for local testing)
    assert verify_meta_signature(
        body=b"{}", signature_header=None, app_secret=None, app_env="development"
    )

    secret = "secret123"
    body = b"test payload"
    sig = "sha256=" + hmac.HMAC(secret.encode(), body, hashlib.sha256).hexdigest()
    assert verify_meta_signature(
        body=body, signature_header=sig, app_secret=secret, app_env="production"
    )


# ---- 5. Health Readiness Tests ----

def test_health_readiness_dev_vs_prod(monkeypatch) -> None:
    settings_dev = Settings(app_env="development")
    monkeypatch.setattr("app.api.health.get_settings", lambda: settings_dev)
    app_dev = create_app()
    with TestClient(app_dev) as client_dev:
        res_dev = client_dev.get("/health")
        assert res_dev.status_code == status.HTTP_200_OK
        assert res_dev.json()["readiness"] == "ready"

    settings_prod_unconfig = Settings(
        app_env="production",
        groq_api_key=None,
        meta_verify_token=None,
        meta_app_secret=None,
        meta_phone_number_id=None,
        meta_access_token=None,
        supabase_url=None,
        supabase_service_role_key=None,
        STAFF_WHATSAPP_RECIPIENT=None,
        WHATSAPP_ADMIN_RECIPIENT=None,
    )



    monkeypatch.setattr("app.api.health.get_settings", lambda: settings_prod_unconfig)
    app_prod_unconfig = create_app()
    with TestClient(app_prod_unconfig) as client_prod:
        res_prod = client_prod.get("/health")
        assert res_prod.status_code == status.HTTP_200_OK
        assert res_prod.json()["readiness"] == "not_ready"


# ---- 6. Staff API Tests ----

def test_staff_api_authentication_and_actions(monkeypatch) -> None:
    staff_key = "super-secret-staff-key"
    settings = Settings(staff_api_key=staff_key)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)

    app = create_app()
    with TestClient(app) as client:
        # Unauthenticated request -> 401 Unauthorized (FastAPI HTTPBearer standard)
        res_no_auth = client.get("/staff/payments/pending")
        assert res_no_auth.status_code == status.HTTP_401_UNAUTHORIZED

        # Invalid Bearer token -> 403 Forbidden
        res_bad_auth = client.get(
            "/staff/payments/pending",
            headers={"Authorization": "Bearer wrong-key"},
        )
        assert res_bad_auth.status_code == status.HTTP_403_FORBIDDEN

        # Valid Bearer token -> 200 OK
        headers = {"Authorization": f"Bearer {staff_key}"}
        res_ok = client.get("/staff/payments/pending", headers=headers)
        assert res_ok.status_code == status.HTTP_200_OK
        assert isinstance(res_ok.json(), list)

        # Test busy mode endpoint
        res_busy = client.post(
            "/staff/busy-mode",
            headers=headers,
            json={"enabled": True, "estimated_delay_minutes": 45},
        )
        assert res_busy.status_code == status.HTTP_200_OK
        assert res_busy.json()["ok"] is True
        assert res_busy.json()["detail"] == "Busy mode enabled."


@pytest.mark.asyncio
async def test_supabase_menu_repository_get_item_options() -> None:
    from app.repositories.menu import SupabaseMenuRepository
    from app.schemas.menu import MenuOptionGroupResult

    mock_client = MagicMock()
    group_id = str(uuid4())
    option_id = str(uuid4())
    item_id = uuid4()

    mock_data = [{
        "option_groups": {
            "id": group_id,
            "name": "Guarnición",
            "required": True,
            "selection_min": 1,
            "selection_max": 1,
            "options": [{
                "id": option_id,
                "name": "Choclo",
                "price_delta": "0.00",
                "active": True,
                "display_order": 0,
            }],
        }
    }]
    mock_client.table.return_value.select.return_value.eq.return_value.execute.return_value.data = mock_data

    repo = SupabaseMenuRepository(mock_client)
    groups = await repo.get_item_options(item_id)

    assert isinstance(groups, list)
    assert len(groups) == 1
    assert isinstance(groups[0], MenuOptionGroupResult)
    assert str(groups[0].id) == group_id
    assert groups[0].name == "Guarnición"
    assert len(groups[0].options) == 1
    assert str(groups[0].options[0].id) == option_id
    assert groups[0].options[0].name == "Choclo"


@pytest.mark.asyncio
async def test_supabase_menu_repository_set_availability() -> None:
    from app.repositories.menu import SupabaseMenuRepository
    from app.schemas.menu import MenuItemResult

    mock_client = MagicMock()
    item_id = uuid4()
    cat_id = str(uuid4())

    mock_raw_item = {
        "id": str(item_id),
        "rubro": "cevicheria",
        "category_id": cat_id,
        "name": "Ceviche Mixto",
        "normalized_name": "ceviche mixto",
        "description": "Ceviche de pescado y mariscos",
        "dine_in_price": "35.00",
        "pickup_price": "35.00",
        "delivery_price": "38.00",
        "available": False,
        "active": True,
        "metadata": {},
        "menu_categories": {
            "id": cat_id,
            "rubro": "cevicheria",
            "slug": "entradas",
            "name": "Entradas",
            "display_order": 1,
            "active": True,
        },
    }

    mock_client.table.return_value.select.return_value.eq.return_value.single.return_value.execute.return_value.data = mock_raw_item

    repo = SupabaseMenuRepository(mock_client)
    res = await repo.set_availability(item_id, available=False)

    assert isinstance(res, MenuItemResult)
    assert res.id == item_id
    assert res.available is False
    assert res.active is True
    assert res.orderable is False
    assert res.category.name == "Entradas"
    mock_client.table.assert_any_call("menu_items")




# ---- 7. Task 1: Durable Feedback Recovery Tests ----

@pytest.mark.asyncio
async def test_durable_feedback_recovery_flow() -> None:
    feedback_repo = InMemoryFeedbackRepository()
    mock_sender = AsyncMock()
    mock_sender.send_text.return_value = None

    # A. Scheduled feedback survives restart (persisted in DB with status PENDING and scheduled_for)
    now = datetime.now(UTC)
    fb = FeedbackResult(
        id=uuid4(),
        order_id=uuid4(),
        customer_id=uuid4(),
        customer_phone="999111222",
        status=FeedbackStatus.PENDING,
        scheduled_for=now,
        created_at=now,
        updated_at=now,
    )
    await feedback_repo.create(fb)

    # Verify persisted in repo
    persisted = await feedback_repo.get(fb.id)
    assert persisted is not None
    assert persisted.status == FeedbackStatus.PENDING

    # B. Pending due feedback is recovered
    # Simulate application restart: instantiate a new FeedbackService referencing the same repository
    recovered_service = FeedbackService(
        feedback_repository=feedback_repo,
        sender=mock_sender,
    )

    processed_count = await recovered_service.recover_due_pending_feedback(now=now)
    assert processed_count == 1

    # C. Successful send updates status to REQUESTED
    reloaded = await feedback_repo.get(fb.id)
    assert reloaded is not None
    assert reloaded.status == FeedbackStatus.REQUESTED
    assert reloaded.requested_at is not None
    assert mock_sender.send_text.call_count == 1

    # E. Duplicate recovery does not duplicate sends
    mock_sender.reset_mock()
    second_pass_count = await recovered_service.recover_due_pending_feedback(now=now)
    assert second_pass_count == 0
    assert mock_sender.send_text.call_count == 0


@pytest.mark.asyncio
async def test_durable_feedback_failed_send_remains_retryable() -> None:
    feedback_repo = InMemoryFeedbackRepository()
    failing_sender = AsyncMock()
    failing_sender.send_text.side_effect = RuntimeError("Network error")

    feedback_service = FeedbackService(
        feedback_repository=feedback_repo,
        sender=failing_sender,
    )

    now = datetime.now(UTC)
    fb = FeedbackResult(
        id=uuid4(),
        order_id=uuid4(),
        customer_id=uuid4(),
        customer_phone="999333444",
        status=FeedbackStatus.PENDING,
        scheduled_for=now,
        created_at=now,
        updated_at=now,
    )
    await feedback_repo.create(fb)

    # D. Failed send leaves status PENDING
    await feedback_service.recover_due_pending_feedback(now=now)

    reloaded = await feedback_repo.get(fb.id)
    assert reloaded is not None
    assert reloaded.status == FeedbackStatus.PENDING


# ---- 8. Task 2: Google Sheets Provider Tests ----

@pytest.mark.asyncio
async def test_google_sheets_provider_unconfigured_degrades_gracefully() -> None:
    from app.schemas.reporting import OrderReportRow, ReservationReportRow
    from app.services.reporting.provider import GoogleSheetsReportingProvider

    settings_unconfig = Settings(
        google_sheets_spreadsheet_id="",
        google_service_account_json="",
    )
    provider = GoogleSheetsReportingProvider(settings=settings_unconfig)

    order_row = OrderReportRow(
        order_id=uuid4(),
        created_at=datetime.now(UTC),
        customer_name="Test",
        customer_phone="999888777",
        rubro="cevicheria",
        items_summary="1x Ceviche",
        fulfillment_type="pickup",
        payment_method="yape",
        payment_status="pending_payment",
        total=Decimal("25.00"),
        delivery_address=None,
        delivery_reference=None,
        order_status="confirmed",
    )
    res_order = await provider.export_order(order_row)
    assert res_order is False

    res_resv = await provider.export_reservation(
        ReservationReportRow(
            reservation_id=uuid4(),
            customer_name="Test",
            customer_phone="999888777",
            rubro="cevicheria",
            reservation_date="2026-09-01",
            reservation_time="13:00",
            party_size=2,
            occasion=None,
            status="confirmed",
            notes=None,
        )
    )
    assert res_resv is False


@pytest.mark.asyncio
async def test_google_sheets_provider_export_with_mock_client() -> None:
    from app.schemas.reporting import OrderReportRow
    from app.services.reporting.provider import GoogleSheetsReportingProvider

    mock_ws = MagicMock()
    mock_ws.find.return_value = None  # New row
    mock_ss = MagicMock()
    mock_ss.worksheet.return_value = mock_ws

    mock_client = MagicMock()
    mock_client.open_by_key.return_value = mock_ss

    settings = Settings(
        google_sheets_spreadsheet_id="test-sheet-id",
        google_service_account_json='{"type": "service_account"}',
    )
    provider = GoogleSheetsReportingProvider(
        settings=settings,
        client_factory=lambda: mock_client,
    )

    order_row = OrderReportRow(
        order_id=uuid4(),
        created_at=datetime.now(UTC),
        customer_name="Test Customer",
        customer_phone="999888777",
        rubro="cevicheria",
        items_summary="1x Ceviche",
        fulfillment_type="pickup",
        payment_method="yape",
        payment_status="approved",
        total=Decimal("35.00"),
        delivery_address=None,
        delivery_reference=None,
        order_status="confirmed",
    )

    ok_order = await provider.export_order(order_row)
    assert ok_order is True
    assert mock_ws.append_row.call_count == 1

    # Test updating existing row (idempotency)
    mock_ws.find.return_value = MagicMock(row=5)
    ok_update = await provider.export_order(order_row)
    assert ok_update is True
    assert mock_ws.update.call_count == 1

