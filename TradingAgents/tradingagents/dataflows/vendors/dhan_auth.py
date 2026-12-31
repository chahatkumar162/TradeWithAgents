"""Keep a valid Dhan access token without a person: renew it, or generate one with TOTP.

Both are opt-in and stateless until ``ensure_token`` saves the result in the token
file (``dhan_token``). Renewing needs nothing beyond the token and client ID, but
it expires the old token and Dhan documents it only for tokens made on web.dhan.co.
Generating needs ``DHAN_PIN`` and ``DHAN_TOTP_SECRET`` in the local environment;
those two are a long-lived way into the account, so they are read from the
environment only, never stored by this code, and never put in a message: Dhan takes
the PIN and the code in the request's query string, which a connection error would
repeat, so errors here name only the kind of failure.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import os
import re
import struct
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone

import requests

from tradingagents.dataflows.errors import VendorUnavailableError
from tradingagents.dataflows.vendors import dhan_token
from tradingagents.dataflows.vendors.dhan import (
    DHAN_API_BASE,
    REQUEST_TIMEOUT,
    DhanNotConfiguredError,
    get_client_id,
)
from tradingagents.dataflows.vendors.dhan_token import StoredToken

GENERATE_URL = "https://auth.dhan.co/app/generateAccessToken"
RENEW_URL = f"{DHAN_API_BASE}/RenewToken"
IST = timezone(timedelta(hours=5, minutes=30), "IST")
FALLBACK_LIFETIME = timedelta(hours=23)  # Dhan says 24 hours; used only when no expiry can be read


def totp_code(secret: str, at: float | None = None, step: int = 30, digits: int = 6) -> str:
    """The RFC 6238 code (HMAC-SHA1) for a base32 ``secret`` at ``at`` (default: now)."""
    cleaned = re.sub(r"[\s-]", "", secret).upper()
    try:
        key = base64.b32decode(cleaned + "=" * (-len(cleaned) % 8))
    except binascii.Error:
        raise DhanNotConfiguredError("DHAN_TOTP_SECRET is not a valid base32 secret.") from None
    digest = hmac.new(key, struct.pack(">Q", int((time.time() if at is None else at) // step)), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 10 ** digits:0{digits}d}"


def _message(response: requests.Response, secrets: tuple[str, ...]) -> str:
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    text = " ".join(str(body[k]) for k in ("errorCode", "message", "errorMessage") if body.get(k))
    for secret in filter(None, secrets):
        text = text.replace(secret, "***")
    return text


def _check(response: requests.Response, what: str, secrets: tuple[str, ...]) -> dict:
    detail = _message(response, secrets)
    suffix = f" ({detail})" if detail else ""
    if response.status_code == 429 or response.status_code >= 500:
        raise VendorUnavailableError(f"Dhan could not {what} right now: HTTP {response.status_code}{suffix}.")
    if not response.ok:
        raise DhanNotConfiguredError(f"Dhan refused to {what}: HTTP {response.status_code}{suffix}.")
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict) or not data.get("accessToken"):
        raise DhanNotConfiguredError(f"Dhan did not return a token when asked to {what}{suffix}.")
    return data


def _stored(data: dict, client_id: str, method: str, now: datetime) -> StoredToken:
    token = data["accessToken"]
    expires = dhan_token.jwt_expiry(token)
    if expires is None:
        try:
            expires = datetime.fromisoformat(str(data["expiryTime"])).replace(tzinfo=IST)
        except (KeyError, ValueError):
            expires = now + FALLBACK_LIFETIME
    return StoredToken(str(data.get("dhanClientId") or client_id), token, expires, method)


def _send(call: Callable[[], requests.Response], what: str) -> requests.Response:
    try:
        return call()
    except requests.RequestException as exc:
        raise VendorUnavailableError(f"Dhan could not be reached to {what} ({type(exc).__name__}).") from None


def generate_token(client_id: str, pin: str, totp_secret: str, *, now: datetime | None = None,
                   post: Callable[..., requests.Response] = requests.post) -> StoredToken:
    """A new token from the PIN and the current TOTP code. Needs TOTP enabled on the Dhan account."""
    now = now or datetime.now(UTC)
    code = totp_code(totp_secret, now.timestamp())
    response = _send(lambda: post(GENERATE_URL, params={"dhanClientId": client_id, "pin": pin, "totp": code},
                                  timeout=REQUEST_TIMEOUT), "generate a token")
    return _stored(_check(response, "generate a token", (pin, code, totp_secret)), client_id, "totp", now)


def renew_token(client_id: str, token: str, *, now: datetime | None = None,
                get: Callable[..., requests.Response] = requests.get) -> StoredToken:
    """Another 24 hours from a token that is still active. The old token stops working."""
    response = _send(lambda: get(RENEW_URL, headers={"access-token": token, "dhanClientId": client_id},
                                 timeout=REQUEST_TIMEOUT), "renew the token")
    return _stored(_check(response, "renew the token", (token,)), client_id, "renew", now or datetime.now(UTC))


@dataclass(frozen=True)
class TokenStatus:
    action: str  # "kept", "renewed" or "generated"
    source: str  # where the token in use is kept: "env" or "file"
    expires_at: datetime | None


def ensure_token(min_remaining: timedelta, *, now: datetime | None = None,
                 renew: Callable[..., StoredToken] = renew_token,
                 generate: Callable[..., StoredToken] = generate_token) -> TokenStatus:
    """Make sure the token in use lasts at least ``min_remaining``; renew or generate one if it does not.

    A token whose expiry cannot be read is left alone. A renewed or generated token is saved to the
    token file before this returns, because renewing has already ended the old one.
    """
    now = now or datetime.now(UTC)
    found = dhan_token.current(now)
    if found is not None and (found.expires_at is None or found.expires_at - now >= min_remaining):
        return TokenStatus("kept", found.source, found.expires_at)

    client_id = get_client_id()
    problems: list[str] = []
    if found is not None:
        try:
            return _save(renew(client_id, found.access_token), "renewed")
        except (DhanNotConfiguredError, VendorUnavailableError) as exc:
            problems.append(str(exc))
    pin, secret = (os.getenv("DHAN_PIN") or "").strip(), (os.getenv("DHAN_TOTP_SECRET") or "").strip()
    if pin and secret:
        return _save(generate(client_id, pin, secret, now=now), "generated")
    left = "no valid token" if found is None else f"the token has {(found.expires_at - now).total_seconds() / 3600:.1f} h left"
    problems.append(f"{left}, and DHAN_PIN and DHAN_TOTP_SECRET are not set, so a new one cannot be generated")
    raise DhanNotConfiguredError("; ".join(problems) + ". Generate a token at web.dhan.co or set up TOTP (see the roadmap).")


def _save(token: StoredToken, action: str) -> TokenStatus:
    dhan_token.write_stored(token)
    return TokenStatus(action, "file", token.expires_at)
