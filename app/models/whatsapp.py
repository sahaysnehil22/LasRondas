from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class IncomingMessageType(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    DOCUMENT = "document"
    UNSUPPORTED = "unsupported"


class DeliveryStatus(StrEnum):
    SENT = "sent"
    DELIVERED = "delivered"
    READ = "read"
    FAILED = "failed"


class MediaAttachment(BaseModel):
    media_id: str
    mime_type: str | None = None
    sha256: str | None = None
    caption: str | None = None
    filename: str | None = None


class IncomingWhatsAppMessage(BaseModel):
    event_id: str
    whatsapp_id: str
    message_type: IncomingMessageType
    occurred_at: datetime
    customer_name: str | None = None
    text: str | None = None
    media: MediaAttachment | None = None
    metadata: dict[str, object] = Field(default_factory=dict)


class WhatsAppDeliveryEvent(BaseModel):
    event_id: str
    message_id: str
    status: DeliveryStatus
    recipient_whatsapp_id: str | None = None
    occurred_at: datetime
    metadata: dict[str, object] = Field(default_factory=dict)


class NormalizedWebhookEvent(BaseModel):
    provider: str = "meta_whatsapp"
    incoming_message: IncomingWhatsAppMessage | None = None
    delivery_status: WhatsAppDeliveryEvent | None = None

    @property
    def event_id(self) -> str:
        if self.incoming_message:
            return self.incoming_message.event_id
        if self.delivery_status:
            return self.delivery_status.event_id
        raise RuntimeError("Normalized webhook event has no payload.")

