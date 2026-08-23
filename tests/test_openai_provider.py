from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.core.config import Settings
from app.models.conversation import ChatMessage
from app.services.openai import OpenAIHttpClient, OpenAIProviderError


def test_openai_settings_initialization():
    settings = Settings(OPENAI_API_KEY="sk-test-key", OPENAI_MODEL="gpt-4o-mini")
    assert settings.openai_api_key.get_secret_value() == "sk-test-key"
    assert settings.openai_model == "gpt-4o-mini"


@pytest.mark.asyncio
async def test_openai_http_client_success():
    mock_response = MagicMock()
    mock_response.is_error = False
    mock_response.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": "¡Hola! ¿En qué puedo ayudarte hoy?",
                    "tool_calls": None,
                }
            }
        ]
    }

    mock_http = AsyncMock(spec=httpx.AsyncClient)
    mock_http.post.return_value = mock_response

    client = OpenAIHttpClient(
        api_key="sk-test-key",
        model="gpt-4o-mini",
        timeout_seconds=10.0,
        http_client=mock_http,
    )

    turn = await client.complete(
        messages=[ChatMessage(role="user", content="Hola")],
        tools=[],
    )

    assert turn.content == "¡Hola! ¿En qué puedo ayudarte hoy?"
    assert len(turn.tool_calls) == 0
    mock_http.post.assert_called_once()


@pytest.mark.asyncio
async def test_openai_http_client_handles_error():
    mock_response = MagicMock()
    mock_response.is_error = True
    mock_response.status_code = 401

    mock_http = AsyncMock(spec=httpx.AsyncClient)
    mock_http.post.return_value = mock_response

    client = OpenAIHttpClient(
        api_key="sk-invalid-key",
        model="gpt-4o-mini",
        timeout_seconds=10.0,
        http_client=mock_http,
    )

    with pytest.raises(OpenAIProviderError) as exc_info:
        await client.complete(
            messages=[ChatMessage(role="user", content="Hola")],
            tools=[],
        )

    assert exc_info.value.category == "api"
