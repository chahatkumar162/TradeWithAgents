"""Dhan (DhanHQ v2) vendor: read-only connection and Data API entitlement check.

``GET /profile`` validates the access token and reports the account's active
segments and Data API plan, so a missing subscription is found here and not as
a later failure on a market-data call. It sends no orders and reads no positions.

The token is read from ``DHAN_ACCESS_TOKEN`` and is never returned, logged or
placed in an error message. ``DHAN_CLIENT_ID`` is optional; later endpoints
need it, and it is compared with the profile's client id when set.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import requests

from tradingagents.dataflows.errors import (
    NoMarketDataError,
    VendorError,
    VendorNotConfiguredError,
    VendorUnavailableError,
)
from tradingagents.dataflows.vendors import dhan_token

DHAN_API_BASE = "https://api.dhan.co/v2"

REQUEST_TIMEOUT = 15

# The profile lists segments as letters ("E,D,C,M"), though Dhan's docs show full words.
_SEGMENT_NAMES = {"E": "Equity", "D": "Derivative", "C": "Currency", "M": "Commodity"}

# Error codes from Dhan's annexure: trading-API "DH-9xx" and data-API numeric codes.
_AUTH_CODES = {"DH-901", "807", "808", "809", "810"}
_RATE_CODES = {"DH-904", "805"}
_REQUEST_CODES = {"DH-905", "804", "811", "812", "813", "814"}


class DhanNotConfiguredError(VendorNotConfiguredError):
    """The Dhan access token is missing, or Dhan rejected it."""


class DhanDataNotSubscribedError(DhanNotConfiguredError):
    """The account has no active Data API plan."""


class DhanRequestError(VendorError, ValueError):
    """Dhan rejected the request's parameters; retrying will not help."""


@dataclass(frozen=True)
class DhanConnectionStatus:
    client_id: str
    token_valid_until: str
    active_segments: tuple[str, ...]
    data_api_active: bool
    data_valid_until: str
    data_plan: str
    warnings: tuple[str, ...] = ()


def get_access_token() -> str:
    found = dhan_token.current()
    if found is None:
        raise DhanNotConfiguredError(
            "DHAN_ACCESS_TOKEN is not set (or the token has expired). Generate a token at web.dhan.co "
            "(My Profile > Access DhanHQ APIs) and put it in your local .env, or see `tradingagents dhan-token`."
        )
    return found.access_token


def get_client_id() -> str:
    client_id = (os.getenv("DHAN_CLIENT_ID") or "").strip()
    if not client_id:
        raise DhanNotConfiguredError(
            "DHAN_CLIENT_ID is not set. Dhan's data endpoints need it; "
            "`tradingagents dhan-check` shows your client ID."
        )
    return client_id


def _error_detail(response: requests.Response, token: str) -> str:
    """Dhan's error code and message, with the token kept out of it."""
    try:
        body = response.json()
    except ValueError:
        return ""
    if not isinstance(body, dict):
        return ""
    parts = [str(body[key]) for key in ("errorCode", "errorMessage") if body.get(key)]
    return " ".join(parts).replace(token, "***")


def _raise_for_failure(response: requests.Response, token: str, symbol: str | None = None) -> None:
    detail = _error_detail(response, token)
    suffix = f" ({detail})" if detail else ""
    code = detail.split(" ", 1)[0]
    if code == "806":
        raise DhanDataNotSubscribedError(
            f"Dhan says the Data API is not subscribed{suffix}. Subscribe at web.dhan.co."
        )
    if response.status_code in (401, 403) or code in _AUTH_CODES:
        raise DhanNotConfiguredError(
            f"Dhan rejected the access token; it is invalid or expired{suffix}. Generate a new one."
        )
    if response.status_code == 429 or code in _RATE_CODES:
        raise VendorUnavailableError(f"Dhan is rate limiting requests{suffix}; retry shortly.")
    if code == "DH-907" and symbol:
        raise NoMarketDataError(symbol, detail=f"Dhan has no data for this request{suffix}")
    if code in _REQUEST_CODES:
        raise DhanRequestError(f"Dhan rejected the request{suffix}.")
    if not response.ok:
        raise VendorUnavailableError(f"Dhan returned HTTP {response.status_code}{suffix}.")


def _read_profile(response: requests.Response) -> dict:
    try:
        profile = response.json()
    except ValueError:
        profile = None
    if not isinstance(profile, dict) or not profile.get("dhanClientId"):
        raise VendorUnavailableError("Dhan returned an unexpected profile response.")
    return profile


def _segments(profile: dict) -> tuple[str, ...]:
    parts = (s.strip() for s in str(profile.get("activeSegment") or "").split(","))
    return tuple(_SEGMENT_NAMES.get(s.upper(), s) for s in parts if s)


def _warnings(client_id: str, segments: tuple[str, ...]) -> tuple[str, ...]:
    warnings = []
    expected_client = (os.getenv("DHAN_CLIENT_ID") or "").strip()
    if expected_client and expected_client != client_id:
        warnings.append("DHAN_CLIENT_ID does not match the client that owns this access token.")
    if not any("derivative" in s.lower() for s in segments):
        warnings.append("The Derivative segment is not listed as active for this account.")
    return tuple(warnings)


def check_connection() -> DhanConnectionStatus:
    """Validate the token and report segments and Data API status.

    Raises ``DhanNotConfiguredError`` for a missing or rejected token and
    ``VendorUnavailableError`` when Dhan cannot be reached or throttles.
    """
    token = get_access_token()
    try:
        response = requests.get(
            f"{DHAN_API_BASE}/profile",
            headers={"access-token": token, "Accept": "application/json"},
            timeout=REQUEST_TIMEOUT,
        )
    except requests.RequestException as exc:
        raise VendorUnavailableError(f"Dhan could not be reached ({type(exc).__name__}).") from None

    _raise_for_failure(response, token)
    profile = _read_profile(response)
    client_id = str(profile["dhanClientId"])
    segments = _segments(profile)

    return DhanConnectionStatus(
        client_id=client_id,
        token_valid_until=str(profile.get("tokenValidity") or ""),
        active_segments=segments,
        data_api_active=str(profile.get("dataPlan") or "").strip().lower() == "active",
        data_valid_until=str(profile.get("dataValidity") or ""),
        data_plan=str(profile.get("dataPlan") or ""),
        warnings=_warnings(client_id, segments),
    )
