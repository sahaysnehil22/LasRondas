from typing import Any

import structlog
from fastapi import APIRouter, HTTPException, Query, Request, Response, status

from app.core.config import Settings
from app.core.security import verify_meta_signature
from app.schemas.webhooks import WebhookReceipt
from app.services.meta_webhook import parse_meta_webhook
from app.services.webhook_processor import WebhookProcessor

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])



def verify_subscription(*, mode: str | None, verify_token: str | None, challenge: str | None, settings: Settings) -> str:
    configured_token = settings.meta_verify_token.get_secret_value() if settings.meta_verify_token else None
    if mode != "subscribe" or not challenge or not configured_token or verify_token != configured_token:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Webhook verification failed.")
    return challenge


@router.get("/whatsapp")
async def verify_whatsapp_webhook(
    request: Request,
    hub_mode: str | None = Query(None, alias="hub.mode"),
    hub_verify_token: str | None = Query(None, alias="hub.verify_token"),
    hub_challenge: str | None = Query(None, alias="hub.challenge"),
) -> Response:
    challenge = verify_subscription(
        mode=hub_mode, verify_token=hub_verify_token, challenge=hub_challenge, settings=request.app.state.settings
    )
    return Response(content=challenge, media_type="text/plain")


@router.post("/whatsapp", response_model=WebhookReceipt, status_code=status.HTTP_200_OK)
async def receive_whatsapp_webhook(request: Request) -> WebhookReceipt:
    body = await request.body()
    settings: Settings = request.app.state.settings
    app_secret = settings.meta_app_secret.get_secret_value() if settings.meta_app_secret else None
    if not verify_meta_signature(body=body, signature_header=request.headers.get("X-Hub-Signature-256"), app_secret=app_secret, app_env=settings.app_env):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid webhook signature.")
    try:
        payload: dict[str, Any] = await request.json()
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid JSON payload.") from exc
    normalized = parse_meta_webhook(payload)
    processor: WebhookProcessor = request.app.state.webhook_processor
    processed = duplicates = 0
    for event in normalized:
        try:
            if await processor.process(event):
                processed += 1
            else:
                duplicates += 1
        except Exception as exc:
            logger.exception("webhook_event_processing_failed", error=str(exc))

    return WebhookReceipt(received=len(normalized), processed=processed, duplicates=duplicates, ignored=0)
