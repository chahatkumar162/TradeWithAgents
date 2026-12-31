"""Where the Dhan access token lives, and which one to use.

A token pasted into ``.env`` (``DHAN_ACCESS_TOKEN``) and one renewed or generated
by ``dhan_auth`` (kept in a file beside the cache directory, owner-only) can both
exist. The one that expires later is used; a pasted token whose expiry cannot be
read wins, since the user put it there on purpose. The token is never printed.
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from tradingagents.dataflows.config import get_config

FILE_NAME = "dhan_token.json"


@dataclass(frozen=True)
class StoredToken:
    client_id: str
    access_token: str
    expires_at: datetime  # timezone-aware
    method: str  # "renew" or "totp"


def token_path() -> Path:
    """The token file: ``DHAN_TOKEN_FILE``, else beside the cache directory."""
    override = (os.getenv("DHAN_TOKEN_FILE") or "").strip()
    return Path(override) if override else Path(get_config()["data_cache_dir"]).parent / FILE_NAME


def jwt_expiry(token: str) -> datetime | None:
    """The ``exp`` claim of a JWT, read without verifying it (only to know when to renew)."""
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return datetime.fromtimestamp(float(claims["exp"]), UTC)
    except (IndexError, ValueError, KeyError, TypeError):
        return None


def read_stored() -> StoredToken | None:
    try:
        data = json.loads(token_path().read_text(encoding="utf-8"))
        expires = datetime.fromisoformat(data["expires_at"])
        if expires.tzinfo is None:
            return None
        return StoredToken(str(data["client_id"]), str(data["access_token"]), expires, str(data.get("method", "")))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def write_stored(token: StoredToken) -> None:
    """Write the token file whole and readable only by its owner.

    A failed write must surface: renewing expires the old token, so losing the new one ends access.
    """
    path = token_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"client_id": token.client_id, "access_token": token.access_token,
                       "expires_at": token.expires_at.isoformat(), "method": token.method}, handle)
        os.replace(temp, path)
    except BaseException:
        temp.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class CurrentToken:
    access_token: str
    source: str  # "env" or "file"
    expires_at: datetime | None  # None when a pasted token's expiry cannot be read


def current(now: datetime | None = None) -> CurrentToken | None:
    """The token to use now, or ``None`` when there is none or every one has expired."""
    now = now or datetime.now(UTC)
    pasted = (os.getenv("DHAN_ACCESS_TOKEN") or "").strip()
    pasted_expiry = jwt_expiry(pasted) if pasted else None
    if pasted and pasted_expiry is not None and pasted_expiry <= now:
        pasted = ""  # a pasted token that has expired is as good as none
    stored = read_stored()
    stored_ok = stored is not None and stored.expires_at > now
    if pasted:
        if stored_ok and pasted_expiry is not None and stored.expires_at > pasted_expiry:
            return CurrentToken(stored.access_token, "file", stored.expires_at)
        return CurrentToken(pasted, "env", pasted_expiry)
    if stored_ok:
        return CurrentToken(stored.access_token, "file", stored.expires_at)
    return None
