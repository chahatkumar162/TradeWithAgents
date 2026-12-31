from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.api.v1.endpoints import dhan_auth as dhan_auth_endpoint
from app.main import app
from app.services import dhan_auth_service


@pytest.fixture(autouse=True)
def reset_dhan_auth_state():
    dhan_auth_service.clear_auth_state()
    yield
    dhan_auth_service.clear_auth_state()


def test_start_consent_uses_post_and_returns_dhan_login_url(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_service,
        "_credentials",
        lambda: ("1234567890", "api-key", "api-secret", "https://example.test/callback"),
    )
    captured = {}

    def fake_request(url, headers, *, method):
        captured.update(url=url, headers=headers, method=method)
        return {
            "status": "success",
            "consentAppId": "consent-123",
            "consentAppStatus": "GENERATED",
        }

    monkeypatch.setattr(dhan_auth_service, "_request_json", fake_request)

    login_url = dhan_auth_service.start_consent()

    assert captured["method"] == "POST"
    assert "client_id=1234567890" in captured["url"]
    assert captured["headers"] == {"app_id": "api-key", "app_secret": "api-secret"}
    assert login_url == (
        "https://auth.dhan.co/login/consentApp-login?consentAppId=consent-123"
    )
    assert dhan_auth_service.get_auth_status()["status"] == "CONSENT_CREATED"


def test_start_consent_rejects_unsuccessful_dhan_response(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_service,
        "_credentials",
        lambda: ("1234567890", "api-key", "api-secret", "https://example.test/callback"),
    )
    monkeypatch.setattr(
        dhan_auth_service,
        "_request_json",
        lambda *args, **kwargs: {"status": "failure"},
    )

    with pytest.raises(dhan_auth_service.DhanAuthError):
        dhan_auth_service.start_consent()


def test_complete_consent_uses_get_and_keeps_access_token_private(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_service,
        "_credentials",
        lambda: ("1234567890", "api-key", "api-secret", "https://example.test/callback"),
    )
    captured = {}

    def fake_request(url, headers, *, method):
        captured.update(url=url, headers=headers, method=method)
        return {
            "dhanClientId": "1234567890",
            "accessToken": "sensitive-access-token",
            "expiryTime": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
        }

    monkeypatch.setattr(dhan_auth_service, "_request_json", fake_request)
    monkeypatch.setattr(dhan_auth_service, "_persist_token", lambda *args: None)

    result = dhan_auth_service.complete_consent("callback-token-id")

    assert captured["method"] == "GET"
    assert "tokenId=callback-token-id" in captured["url"]
    assert result["status"] == "AUTHENTICATED"
    assert dhan_auth_service.get_access_token() == "sensitive-access-token"
    status = dhan_auth_service.get_auth_status()
    assert status["access_token_configured"] is True
    assert "sensitive-access-token" not in str(status)
    assert "consent_app_id" not in status


def test_complete_consent_rejects_empty_or_oversized_token_id(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_service,
        "_credentials",
        lambda: ("1234567890", "api-key", "api-secret", "https://example.test/callback"),
    )
    with pytest.raises(dhan_auth_service.DhanAuthError):
        dhan_auth_service.complete_consent("")
    with pytest.raises(dhan_auth_service.DhanAuthError):
        dhan_auth_service.complete_consent("x" * 2049)


def test_complete_consent_rejects_response_without_access_token(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_service,
        "_credentials",
        lambda: ("1234567890", "api-key", "api-secret", "https://example.test/callback"),
    )
    monkeypatch.setattr(
        dhan_auth_service,
        "_request_json",
        lambda *args, **kwargs: {"dhanClientId": "1234567890"},
    )
    with pytest.raises(dhan_auth_service.DhanAuthError):
        dhan_auth_service.complete_consent("callback-token-id")


def test_start_and_status_require_admin_key(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_endpoint,
        "get_settings",
        lambda: SimpleNamespace(dhan_auth_admin_key="local-test-admin-key"),
    )
    client = TestClient(app)

    start_response = client.post("/api/v1/providers/dhan/auth/start")
    status_response = client.get("/api/v1/providers/dhan/auth/status")

    assert start_response.status_code == 401
    assert status_response.status_code == 401


def test_start_route_redirects_to_dhan_after_admin_auth(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_endpoint,
        "get_settings",
        lambda: SimpleNamespace(dhan_auth_admin_key="local-test-admin-key"),
    )
    monkeypatch.setattr(
        dhan_auth_endpoint,
        "start_consent",
        lambda: "https://auth.dhan.co/login/consentApp-login?consentAppId=test-id",
    )
    client = TestClient(app)

    response = client.post(
        "/api/v1/providers/dhan/auth/start",
        headers={"X-TLAI-Admin-Key": "local-test-admin-key"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"].startswith("https://auth.dhan.co/")


def test_callback_completes_consent_without_returning_token(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_endpoint,
        "complete_consent",
        lambda token_id: {
            "status": "AUTHENTICATED",
            "dhan_client_id": "1234567890",
            "expiry_time": "2026-11-10T00:00:00",
        },
    )
    client = TestClient(app)

    response = client.get(
        "/api/v1/providers/dhan/auth/callback",
        params={"tokenId": "callback-token-id"},
    )

    assert response.status_code == 200
    assert "Dhan authentication successful" in response.text
    assert "sensitive-access-token" not in response.text


def test_status_does_not_expose_secrets_or_access_token(monkeypatch):
    monkeypatch.setattr(
        dhan_auth_endpoint,
        "get_settings",
        lambda: SimpleNamespace(dhan_auth_admin_key="local-test-admin-key"),
    )
    monkeypatch.setattr(
        dhan_auth_endpoint,
        "get_auth_status",
        lambda: {
            "status": "AUTHENTICATED",
            "access_token_configured": True,
            "dhan_client_id": "1234567890",
        },
    )
    client = TestClient(app)

    response = client.get(
        "/api/v1/providers/dhan/auth/status",
        headers={"X-TLAI-Admin-Key": "local-test-admin-key"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "AUTHENTICATED"
    assert "access_token" not in body
    assert "api_secret" not in body
