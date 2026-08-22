from datetime import datetime

from app.models.whatsapp import DeliveryStatus, IncomingMessageType
from app.services.meta_webhook import parse_meta_webhook


def webhook_payload() -> dict:
    return {
        "object": "whatsapp_business_account",
        "entry": [{"changes": [{"field": "messages", "value": {
            "contacts": [{"wa_id": "51955169886", "profile": {"name": "Ana"}}],
            "messages": [
                {"from": "51955169886", "id": "wamid.text", "timestamp": "1735689600", "type": "text", "text": {"body": "Hola"}},
                {"from": "51955169886", "id": "wamid.image", "timestamp": "1735689601", "type": "image", "image": {"id": "media-1", "mime_type": "image/jpeg", "caption": "Yape"}},
                {"from": "51955169886", "id": "wamid.document", "timestamp": "1735689602", "type": "document", "document": {"id": "media-2", "mime_type": "application/pdf", "filename": "proof.pdf"}},
            ],
            "statuses": [{"id": "wamid.outbound", "status": "delivered", "timestamp": "1735689603", "recipient_id": "51955169886"}],
        }}]}],
    }


def test_parser_normalizes_text_media_and_delivery_status_events() -> None:
    events = parse_meta_webhook(webhook_payload())
    assert len(events) == 4
    text, image, document, delivery = events
    assert text.incoming_message and text.incoming_message.message_type is IncomingMessageType.TEXT
    assert text.incoming_message.text == "Hola"
    assert image.incoming_message and image.incoming_message.media and image.incoming_message.media.media_id == "media-1"
    assert document.incoming_message and document.incoming_message.media and document.incoming_message.media.filename == "proof.pdf"
    assert delivery.delivery_status and delivery.delivery_status.status is DeliveryStatus.DELIVERED
    assert delivery.delivery_status.event_id == "wamid.outbound:delivered"
    assert text.incoming_message.occurred_at == datetime(2025, 1, 1, tzinfo=text.incoming_message.occurred_at.tzinfo)
