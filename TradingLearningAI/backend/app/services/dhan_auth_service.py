"""Dhan consent authentication with encrypted, local access-token persistence."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from threading import RLock
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

DHAN_AUTH_BASE_URL = "https://auth.dhan.co"
_TIMEOUT_SECONDS = 15
_TOKEN_FILE = Path(__file__).resolve().parents[2] / ".secrets" / "dhan_access_token.enc"
_lock = RLock()
_auth_state: dict[str, object] = {
    "status": "NOT_CONFIGURED",
    "consent_app_id": None,
    "dhan_client_id": None,
    "expiry_time": None,
    "last_error": None,
}
_access_token: str | None = None


class DhanAuthError(Exception):
    """Raised when Dhan authentication or secure token storage fails."""


def _fernet() -> Fernet:
    key = get_settings().dhan_token_encryption_key
    if not key:
        raise DhanAuthError(
            "Dhan token encryption is not configured. Set TLAI_DHAN_TOKEN_ENCRYPTION_KEY in .env."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError):
        raise DhanAuthError("Dhan token encryption key is invalid.") from None


def _is_expired(expiry_time: str | None) -> bool:
    if not expiry_time:
        return False
    try:
        expiry = datetime.fromisoformat(expiry_time)
    except ValueError:
        return False
    now = datetime.now().astimezone()
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=now.tzinfo)
    return expiry <= now


def _persist_token(token: str, expiry_time: str | None, client_id: str | None) -> None:
    payload = json.dumps(
        {"access_token": token, "expiry_time": expiry_time, "dhan_client_id": client_id}
    ).encode("utf-8")
    encrypted = _fernet().encrypt(payload)
    try:
        _TOKEN_FILE.parent.mkdir(parents=True, exist_ok=True)
        temporary_file = _TOKEN_FILE.with_suffix(".tmp")
        with temporary_file.open("wb") as handle:
            handle.write(encrypted)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_file, _TOKEN_FILE)
    except OSError:
        raise DhanAuthError("Could not securely save the Dhan access token locally.") from None


def _restore_token() -> None:
    global _access_token
    if not _TOKEN_FILE.exists():
        return
    try:
        decrypted = _fernet().decrypt(_TOKEN_FILE.read_bytes())
        payload = json.loads(decrypted.decode("utf-8"))
        token = payload.get("access_token")
        expiry = payload.get("expiry_time")
        client_id = payload.get("dhan_client_id")
        if not isinstance(token, str) or not token:
            raise ValueError("missing token")
        if _is_expired(expiry if isinstance(expiry, str) else None):
            _auth_state.update(
                status="TOKEN_EXPIRED",
                dhan_client_id=client_id,
                expiry_time=expiry,
                last_error="Stored Dhan access token has expired; re-authentication is required.",
            )
            return
        _access_token = token
        _auth_state.update(
            status="AUTHENTICATED",
            dhan_client_id=client_id,
            expiry_time=expiry,
            last_error=None,
        )
    except (OSError, InvalidToken, UnicodeDecodeError, json.JSONDecodeError, ValueError, DhanAuthError):
        _auth_state.update(
            status="TOKEN_STORAGE_ERROR",
            last_error="Stored Dhan token could not be decrypted or validated; re-authentication is required.",
        )


def _request_json(url: str, headers: dict[str, str], *, method: str) -> dict[str, object]:
    request = Request(url, headers=headers, method=method)
    try:
        with urlopen(request, timeout=_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise DhanAuthError(f"Dhan authentication request failed (HTTP {exc.code}).") from None
    except (URLError, TimeoutError, OSError):
        raise DhanAuthError("Could not connect to Dhan authentication service.") from None
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise DhanAuthError("Dhan returned an invalid authentication response.") from None
    if not isinstance(payload, dict):
        raise DhanAuthError("Dhan returned an unexpected authentication response.")
    return payload


def _credentials() -> tuple[str, str, str, str]:
    settings = get_settings()
    values = (settings.dhan_client_id, settings.dhan_api_key, settings.dhan_api_secret, settings.dhan_redirect_url)
    if not all(values):
        raise DhanAuthError(
            "Dhan credentials are not configured. Set the Dhan client ID, API key, API secret, and redirect URL in .env."
        )
    return values  # type: ignore[return-value]


def start_consent() -> str:
    client_id, api_key, api_secret, _ = _credentials()
    url = f"{DHAN_AUTH_BASE_URL}/app/generate-consent?{urlencode({'client_id': client_id})}"
    payload = _request_json(url, {"app_id": api_key, "app_secret": api_secret}, method="POST")
    consent_id = payload.get("consentAppId")
    if payload.get("status") != "success" or not isinstance(consent_id, str) or not consent_id:
        raise DhanAuthError("Dhan did not create a consent session.")
    with _lock:
        _auth_state.update(
            status="CONSENT_CREATED", consent_app_id=consent_id, dhan_client_id=None,
            expiry_time=None, last_error=None,
        )
    return f"{DHAN_AUTH_BASE_URL}/login/consentApp-login?{urlencode({'consentAppId': consent_id})}"


def complete_consent(token_id: str) -> dict[str, str]:
    global _access_token
    _, api_key, api_secret, _ = _credentials()
    if not token_id or len(token_id) > 2048:
        raise DhanAuthError("Dhan callback token is missing or invalid.")
    url = f"{DHAN_AUTH_BASE_URL}/app/consumeApp-consent?{urlencode({'tokenId': token_id})}"
    payload = _request_json(url, {"app_id": api_key, "app_secret": api_secret}, method="GET")
    token = payload.get("accessToken")
    expiry = payload.get("expiryTime")
    client_id = payload.get("dhanClientId")
    if not isinstance(token, str) or not token:
        raise DhanAuthError("Dhan did not return an access token.")
    expiry_text = str(expiry) if expiry else None
    client_id_text = str(client_id) if client_id else None
    _persist_token(token, expiry_text, client_id_text)
    with _lock:
        _access_token = token
        _auth_state.update(
            status="AUTHENTICATED", dhan_client_id=client_id_text,
            expiry_time=expiry_text, last_error=None,
        )
    return {
        "status": "AUTHENTICATED",
        "dhan_client_id": client_id_text or "",
        "expiry_time": expiry_text or "",
    }


def get_auth_status() -> dict[str, object]:
    with _lock:
        result = dict(_auth_state)
        token_configured = _access_token is not None and not _is_expired(
            result.get("expiry_time") if isinstance(result.get("expiry_time"), str) else None
        )
        if _access_token is not None and not token_configured:
            result["status"] = "TOKEN_EXPIRED"
            result["last_error"] = "Dhan access token has expired; re-authentication is required."
    result.pop("consent_app_id", None)
    result["access_token_configured"] = token_configured
    result["token_persisted"] = _TOKEN_FILE.exists()
    return result


def get_access_token() -> str | None:
    with _lock:
        if _is_expired(_auth_state.get("expiry_time") if isinstance(_auth_state.get("expiry_time"), str) else None):
            return None
        return _access_token


def clear_auth_state() -> None:
    """Test helper; clears in-memory state without deleting persisted credentials."""
    global _access_token
    with _lock:
        _access_token = None
        _auth_state.update(
            status="NOT_CONFIGURED", consent_app_id=None, dhan_client_id=None,
            expiry_time=None, last_error=None,
        )


_restore_token()
