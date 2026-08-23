from collections.abc import Sequence
from typing import Any

import httpx

from app.models.conversation import AssistantTurn, ChatMessage, ToolCall
from app.services.groq import GroqProviderError


class OpenAIProviderError(GroqProviderError):
    """Exception raised when OpenAI API completion fails."""


class OpenAIHttpClient:
    """Minimal OpenAI chat completions transport, isolated from application services."""

    def __init__(self, *, api_key: str, model: str = "gpt-4o-mini", timeout_seconds: float = 20.0, http_client: httpx.AsyncClient) -> None:
        if not api_key:
            raise ValueError("OPENAI_API_KEY is required.")
        if not model:
            raise ValueError("OPENAI_MODEL is required.")
        self._api_key = api_key
        self._model = model
        self._timeout = timeout_seconds
        self._http = http_client

    async def complete(self, *, messages: Sequence[ChatMessage], tools: list[dict[str, Any]]) -> AssistantTurn:
        payload: dict[str, Any] = {
            "model": self._model,
            "messages": [message.to_provider() for message in messages],
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
        }
        try:
            response = await self._http.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self._api_key}"},
                json=payload,
                timeout=self._timeout,
            )
        except httpx.TimeoutException as exc:
            raise OpenAIProviderError("timeout", "OpenAI request timed out.") from exc
        except httpx.HTTPError as exc:
            raise OpenAIProviderError("network", "OpenAI network request failed.") from exc

        if response.is_error:
            raise OpenAIProviderError("api", f"OpenAI API returned HTTP {response.status_code}.")

        try:
            data = response.json()
            message = data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError, ValueError) as exc:
            raise OpenAIProviderError("invalid_response", "OpenAI response format was invalid.") from exc

        raw_calls = message.get("tool_calls") or []
        try:
            calls = [
                ToolCall(id=call["id"], name=call["function"]["name"], arguments=call["function"]["arguments"])
                for call in raw_calls
            ]
        except (KeyError, TypeError) as exc:
            raise OpenAIProviderError("malformed_tool_call", "OpenAI returned a malformed tool call.") from exc

        content = message.get("content")
        if content is not None and not isinstance(content, str):
            raise OpenAIProviderError("invalid_response", "OpenAI returned non-text content.")

        return AssistantTurn(content=content, tool_calls=calls)
