from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

import httpx


class WhatsAppSendError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, details: object | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.details = details


@dataclass(frozen=True)
class SendResult:
    message_id: str


class WhatsAppMessageSender(Protocol):
    async def send_text(self, *, to: str, body: str) -> SendResult: ...

    async def send_media(
        self, *, to: str, media_type: str, media_id: str | None = None, link: str | None = None,
        caption: str | None = None, filename: str | None = None,
    ) -> SendResult: ...


class MetaWhatsAppClient:
    """Cloud API transport; no business decisions belong in this provider adapter."""

    def __init__(
        self, *, access_token: str, phone_number_id: str, http_client: httpx.AsyncClient,
        graph_api_version: str = "v22.0",
    ) -> None:
        self._access_token = access_token
        self._phone_number_id = phone_number_id
        self._http = http_client
        self._graph_api_version = graph_api_version

    @property
    def _url(self) -> str:
        return f"https://graph.facebook.com/{self._graph_api_version}/{self._phone_number_id}/messages"

    async def _send(self, payload: Mapping[str, object]) -> SendResult:
        try:
            response = await self._http.post(
                self._url,
                headers={"Authorization": f"Bearer {self._access_token}"},
                json=dict(payload),
            )
        except httpx.HTTPError as exc:
            raise WhatsAppSendError("Meta WhatsApp request failed.", details=str(exc)) from exc
        try:
            data = response.json()
        except ValueError:
            data = {"body": response.text}
        if response.is_error:
            raise WhatsAppSendError("Meta WhatsApp rejected the message.", status_code=response.status_code, details=data)
        messages = data.get("messages", []) if isinstance(data, dict) else []
        if not messages or not messages[0].get("id"):
            raise WhatsAppSendError("Meta WhatsApp response did not include a message ID.", details=data)
        return SendResult(message_id=messages[0]["id"])

    async def send_text(self, *, to: str, body: str) -> SendResult:
        safe_body = body[:4000] if len(body) > 4000 else body
        return await self._send({"messaging_product": "whatsapp", "to": to, "type": "text", "text": {"body": safe_body}})

    async def send_media(
        self, *, to: str, media_type: str, media_id: str | None = None, link: str | None = None,
        caption: str | None = None, filename: str | None = None,
    ) -> SendResult:
        if media_type not in {"image", "document"}:
            raise ValueError("media_type must be image or document.")
        if bool(media_id) == bool(link):
            raise ValueError("Exactly one of media_id or link is required.")
        media: dict[str, str] = {"id": media_id} if media_id else {"link": link or ""}
        if caption:
            media["caption"] = caption
        if filename and media_type == "document":
            media["filename"] = filename
        return await self._send({"messaging_product": "whatsapp", "to": to, "type": media_type, media_type: media})
