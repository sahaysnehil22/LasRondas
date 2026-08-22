from pydantic import BaseModel


class WebhookVerificationResponse(BaseModel):
    challenge: str


class WebhookReceipt(BaseModel):
    received: int
    processed: int
    duplicates: int
    ignored: int

