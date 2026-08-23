import hashlib
import hmac

from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app
from tests.test_meta_webhook import webhook_payload


def client_with_env(monkeypatch, **environment: str | None) -> TestClient:
    monkeypatch.delenv("META_APP_SECRET", raising=False)
    monkeypatch.delenv("META_VERIFY_TOKEN", raising=False)
    for key, value in environment.items():
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, str(value))
    get_settings.cache_clear()
    settings = get_settings()
    object.__setattr__(settings, "app_env", "development")
    if "META_APP_SECRET" not in environment or environment["META_APP_SECRET"] is None:
        object.__setattr__(settings, "meta_app_secret", None)
    if "SUPABASE_URL" not in environment:
        object.__setattr__(settings, "supabase_url", None)
    if "SUPABASE_SERVICE_ROLE_KEY" not in environment:
        object.__setattr__(settings, "supabase_service_role_key", None)
    monkeypatch.setattr("app.main.get_settings", lambda: settings)
    return TestClient(create_app())











def test_webhook_verification(monkeypatch) -> None:
    with client_with_env(monkeypatch, META_VERIFY_TOKEN="test-token") as client:
        response = client.get("/webhooks/whatsapp", params={
            "hub.mode": "subscribe", "hub.verify_token": "test-token", "hub.challenge": "challenge",
        })
        assert response.status_code == 200
        assert response.text == "challenge"
        denied = client.get("/webhooks/whatsapp", params={"hub.mode": "subscribe", "hub.verify_token": "bad", "hub.challenge": "x"})
        assert denied.status_code == 403


def test_duplicate_webhook_event_is_processed_once(monkeypatch) -> None:
    with client_with_env(monkeypatch, META_VERIFY_TOKEN="test-token", META_APP_SECRET=None) as client:

        first = client.post("/webhooks/whatsapp", json=webhook_payload())
        second = client.post("/webhooks/whatsapp", json=webhook_payload())
        assert first.status_code == 200
        assert first.json() == {"received": 4, "processed": 4, "duplicates": 0, "ignored": 0}
        assert second.json() == {"received": 4, "processed": 0, "duplicates": 4, "ignored": 0}
        repository = client.app.state.whatsapp_repository
        assert len(repository.customers) == 1
        assert len(repository.sessions) == 1
        assert next(iter(repository.sessions.values()))["last_message_at"] == "2025-01-01T00:00:02+00:00"


def test_post_signature_is_verified_when_app_secret_is_configured(monkeypatch) -> None:
    with client_with_env(monkeypatch, META_VERIFY_TOKEN="test-token", META_APP_SECRET="app-secret") as client:
        response = client.post("/webhooks/whatsapp", json=webhook_payload())
        assert response.status_code == 403
        import json
        body = json.dumps(webhook_payload(), separators=(",", ":")).encode()
        signature = "sha256=" + hmac.new(b"app-secret", body, hashlib.sha256).hexdigest()
        response = client.post("/webhooks/whatsapp", content=body, headers={"X-Hub-Signature-256": signature, "Content-Type": "application/json"})
        assert response.status_code == 200
