import asyncio
from contextlib import asynccontextmanager

import httpx
import structlog
from fastapi import FastAPI

logger = structlog.get_logger(__name__)

from app.api.health import router as health_router
from app.api.staff import router as staff_router
from app.api.webhooks import router as webhooks_router
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.repositories.cart import InMemoryCartRepository, SupabaseCartRepository
from app.repositories.delivery_zone import (
    InMemoryDeliveryZoneRepository,
    SupabaseDeliveryZoneRepository,
)
from app.repositories.feedback import (
    InMemoryFeedbackRepository,
    SupabaseFeedbackRepository,
)
from app.repositories.menu import InMemoryMenuRepository, SupabaseMenuRepository
from app.repositories.operational import (
    InMemoryEscalationRepository,
    InMemoryOperationalStatusRepository,
    SupabaseEscalationRepository,
    SupabaseOperationalStatusRepository,
)
from app.repositories.orders import InMemoryOrderRepository, SupabaseOrderRepository
from app.repositories.payments import InMemoryPaymentRepository, SupabasePaymentRepository
from app.repositories.reporting import (
    InMemoryReportingRepository,
    SupabaseReportingRepository,
)
from app.repositories.reservations import (
    InMemoryReservationRepository,
    SupabaseReservationRepository,
)
from app.repositories.whatsapp import InMemoryWhatsAppRepository, SupabaseWhatsAppRepository
from app.services.business_hours import BusinessHoursService
from app.services.cart import CartService
from app.services.conversation import ConversationOrchestrator
from app.services.delivery_zone import DeliveryZoneService
from app.services.feedback import FeedbackService
from app.services.groq import GroqHttpClient
from app.services.jobs import InMemoryBackgroundJobQueue
from app.services.menu import MenuService
from app.services.openai import OpenAIHttpClient
from app.services.operational import OperationalService
from app.services.orders import OrderService
from app.services.payments import PaymentService
from app.services.promotions import PromotionService
from app.services.reporting.provider import GoogleSheetsReportingProvider
from app.services.reporting.service import ReportingService
from app.services.reservations import ReservationService
from app.services.rubro_resolution import RubroResolver
from app.services.webhook_processor import WebhookProcessor
from app.services.whatsapp import MetaWhatsAppClient
from app.tools.delivery import DeliveryToolOperations
from app.tools.menu import MenuToolOperations
from app.tools.registry import create_phase4_tool_registry


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging(settings.log_level)
    app.state.settings = settings
    if settings.supabase_url and settings.supabase_service_role_key:
        from supabase import create_client

        supabase_client = create_client(
            str(settings.supabase_url), settings.supabase_service_role_key.get_secret_value()
        )
        repository = SupabaseWhatsAppRepository(supabase_client)
        menu_repository = SupabaseMenuRepository(supabase_client)
        cart_repository = SupabaseCartRepository(supabase_client)
        payment_repository = SupabasePaymentRepository(supabase_client)
        reservation_repository = SupabaseReservationRepository(supabase_client)
        status_repository = SupabaseOperationalStatusRepository(supabase_client)
        escalation_repository = SupabaseEscalationRepository(supabase_client)
        reporting_repository = SupabaseReportingRepository(supabase_client)
        feedback_repository = SupabaseFeedbackRepository(supabase_client)
        order_repository = SupabaseOrderRepository(supabase_client)
        delivery_zone_repository = SupabaseDeliveryZoneRepository(supabase_client)
    else:
        # Local-only fallback keeps the API runnable; production requires Supabase credentials.
        repository = InMemoryWhatsAppRepository()
        menu_repository = InMemoryMenuRepository()
        cart_repository = InMemoryCartRepository()
        payment_repository = InMemoryPaymentRepository()
        reservation_repository = InMemoryReservationRepository()
        status_repository = InMemoryOperationalStatusRepository()
        escalation_repository = InMemoryEscalationRepository()
        reporting_repository = InMemoryReportingRepository()
        feedback_repository = InMemoryFeedbackRepository()
        order_repository = InMemoryOrderRepository()
        delivery_zone_repository = InMemoryDeliveryZoneRepository()

    delivery_zone_service = DeliveryZoneService(delivery_zone_repository)
    delivery_operations = DeliveryToolOperations(delivery_zone_service)
    menu_service = MenuService(menu_repository)
    menu_operations = MenuToolOperations(menu_service, BusinessHoursService(), RubroResolver())
    cart_service = CartService(carts=cart_repository, menu=menu_service, sessions=repository,
                               max_quantity=settings.max_cart_item_quantity)

    reporting_provider = GoogleSheetsReportingProvider(settings=settings)
    reporting_service = ReportingService(
        provider=reporting_provider,
        reporting_repository=reporting_repository,
        order_repository=order_repository,
        reservation_repository=reservation_repository,
    )
    job_queue = InMemoryBackgroundJobQueue()

    sender = None
    http_client = httpx.AsyncClient()
    app.state.http_client = http_client
    if settings.meta_access_token and settings.meta_phone_number_id:
        sender = MetaWhatsAppClient(
            access_token=settings.meta_access_token.get_secret_value(), phone_number_id=settings.meta_phone_number_id,
            graph_api_version=settings.meta_graph_api_version, http_client=http_client,
        )

    operational_service = OperationalService(
        status_repository=status_repository,
        escalation_repository=escalation_repository,
        menu_service=menu_service,
        settings=settings,
        sender=sender,
    )

    feedback_service = FeedbackService(
        feedback_repository=feedback_repository,
        job_queue=job_queue,
        operational_service=operational_service,
        sender=sender,
        settings=settings,
        feedback_delay_seconds=300.0,
    )

    order_service = OrderService(
        carts=cart_service,
        cart_repository=cart_repository,
        menu=menu_service,
        orders=order_repository,
        change_window_minutes=settings.order_change_window_minutes,
        delivery_fee=settings.delivery_fee,
        delivery_zone_service=delivery_zone_service,
        reporting_service=reporting_service,
        feedback_service=feedback_service,
        settings=settings,
        sender=sender,
    )


    payment_service = PaymentService(
        payments=payment_repository,
        orders=order_repository,
        order_service=order_service,
        settings=settings,
        reporting_service=reporting_service,
        sender=sender,
    )
    reservation_service = ReservationService(
        reservations=reservation_repository,
        settings=settings,
        reporting_service=reporting_service,
        sender=sender,
    )
    conversation = None
    promotion_service = PromotionService()


    provider = None
    if settings.openai_api_key:
        provider = OpenAIHttpClient(
            api_key=settings.openai_api_key.get_secret_value(),
            model=settings.openai_model,
            timeout_seconds=settings.groq_timeout_seconds,
            http_client=http_client,
        )
    elif settings.groq_api_key:
        provider = GroqHttpClient(
            api_key=settings.groq_api_key.get_secret_value(),
            model=settings.groq_model,
            timeout_seconds=settings.groq_timeout_seconds,
            http_client=http_client,
        )

    if provider is not None:
        delivery_operations = DeliveryToolOperations(
            delivery_zone_service,
            cart_service=cart_service,
            settings=settings,
            sender=sender,
            sessions=repository,
        )
        conversation = ConversationOrchestrator(
            provider=provider,
            tools=create_phase4_tool_registry(menu_operations, delivery_operations),
            menu_operations=menu_operations,
            sessions=repository,
            max_tool_rounds=max(settings.max_tool_rounds, 8),

            max_history_messages=settings.max_conversation_history_messages,
            cart_service=cart_service,
            order_service=order_service,
            payment_service=payment_service,
            reservation_service=reservation_service,
            operational_service=operational_service,
            sender=sender,
            settings=settings,
        )



    app.state.whatsapp_repository = repository
    app.state.menu_operations = menu_operations
    app.state.cart_service = cart_service
    app.state.order_service = order_service
    app.state.payment_service = payment_service
    app.state.reservation_service = reservation_service
    app.state.operational_service = operational_service
    app.state.promotion_service = promotion_service
    app.state.reporting_service = reporting_service
    app.state.feedback_service = feedback_service
    app.state.job_queue = job_queue
    app.state.webhook_processor = WebhookProcessor(
        repository, repository, conversation, sender, payment_service, feedback_service, operational_service, reservation_service, settings, order_service
    )







    async def _feedback_recovery_loop() -> None:
        while True:
            try:
                await feedback_service.recover_due_pending_feedback()
            except Exception as exc:  # noqa: BLE001
                logger.warning("feedback_recovery_loop_failed", error=str(exc))
            await asyncio.sleep(60.0)

    recovery_task = asyncio.create_task(_feedback_recovery_loop())
    try:
        yield
    finally:
        recovery_task.cancel()
        await http_client.aclose()


def create_app() -> FastAPI:
    app = FastAPI(
        title="Las Rondas Backend",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.include_router(health_router)
    app.include_router(staff_router)
    app.include_router(webhooks_router)
    return app


app = create_app()
