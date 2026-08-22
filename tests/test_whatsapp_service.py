import json

import httpx
import pytest

from app.services.whatsapp import MetaWhatsAppClient, WhatsAppSendError


@pytest.mark.asyncio
async def test_meta_client_sends_text_and_media_with_mock_transport() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"messages": [{"id": "wamid.out"}]})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = MetaWhatsAppClient(access_token="token", phone_number_id="123", http_client=http)
        result = await client.send_text(to="51955169886", body="Hola")
        media_result = await client.send_media(to="51955169886", media_type="document", media_id="media-1", filename="receipt.pdf")
    assert result.message_id == media_result.message_id == "wamid.out"
    assert requests[0].headers["Authorization"] == "Bearer token"
    assert json.loads(requests[0].content)["text"] == {"body": "Hola"}
    assert json.loads(requests[1].content)["document"]["filename"] == "receipt.pdf"


@pytest.mark.asyncio
async def test_meta_client_exposes_structured_provider_error() -> None:
    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(400, json={"error": {"message": "bad"}}))) as http:
        client = MetaWhatsAppClient(access_token="token", phone_number_id="123", http_client=http)
        with pytest.raises(WhatsAppSendError) as error:
            await client.send_text(to="51955169886", body="Hola")
    assert error.value.status_code == 400
