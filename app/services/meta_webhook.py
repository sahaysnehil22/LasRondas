from datetime import UTC, datetime
from typing import Any

from app.models.whatsapp import (
    DeliveryStatus,
    IncomingMessageType,
    IncomingWhatsAppMessage,
    MediaAttachment,
    NormalizedWebhookEvent,
    WhatsAppDeliveryEvent,
)


def _timestamp(raw: str | None) -> datetime:
    return datetime.fromtimestamp(int(raw or "0"), tz=UTC)


def _media(message: dict[str, Any], kind: str) -> MediaAttachment | None:
    content = message.get(kind, {})
    media_id = content.get("id")
    if not media_id:
        return None
    return MediaAttachment(
        media_id=media_id, mime_type=content.get("mime_type"), sha256=content.get("sha256"),
        caption=content.get("caption"), filename=content.get("filename"),
    )


def parse_meta_webhook(payload: dict[str, Any]) -> list[NormalizedWebhookEvent]:
    """Normalize the subset of Meta Cloud API callbacks relevant to this application."""
    events: list[NormalizedWebhookEvent] = []
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            contacts = {contact.get("wa_id"): contact.get("profile", {}).get("name") for contact in value.get("contacts", [])}
            for message in value.get("messages", []):
                raw_type = message.get("type", "unsupported")
                message_type = IncomingMessageType(raw_type) if raw_type in {"text", "image", "document"} else IncomingMessageType.UNSUPPORTED
                text = message.get("text", {}).get("body") if message_type is IncomingMessageType.TEXT else None
                media = _media(message, raw_type) if message_type in {IncomingMessageType.IMAGE, IncomingMessageType.DOCUMENT} else None
                sender = message.get("from")
                event_id = message.get("id")
                if not sender or not event_id:
                    continue
                events.append(NormalizedWebhookEvent(incoming_message=IncomingWhatsAppMessage(
                    event_id=event_id, whatsapp_id=sender, message_type=message_type,
                    occurred_at=_timestamp(message.get("timestamp")), customer_name=contacts.get(sender),
                    text=text, media=media,
                    metadata={"context": message.get("context", {}), "raw_type": raw_type},
                )))
            for status in value.get("statuses", []):
                message_id, raw_status = status.get("id"), status.get("status")
                if not message_id or raw_status not in DeliveryStatus._value2member_map_:
                    continue
                events.append(NormalizedWebhookEvent(delivery_status=WhatsAppDeliveryEvent(
                    event_id=f"{message_id}:{raw_status}", message_id=message_id,
                    status=DeliveryStatus(raw_status), recipient_whatsapp_id=status.get("recipient_id"),
                    occurred_at=_timestamp(status.get("timestamp")),
                    metadata={"conversation": status.get("conversation", {}), "pricing": status.get("pricing", {})},
                )))
    return events
