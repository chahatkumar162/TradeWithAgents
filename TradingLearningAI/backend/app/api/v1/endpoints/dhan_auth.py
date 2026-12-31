from __future__ import annotations

import hmac

from fastapi import APIRouter, Header, HTTPException, Query
from fastapi.responses import HTMLResponse, RedirectResponse

from app.core.config import get_settings
from app.services.dhan_auth_service import (
    DhanAuthError,
    complete_consent,
    get_auth_status,
    start_consent,
)

router = APIRouter(prefix="/providers/dhan/auth", tags=["dhan-auth"])


def _require_admin_key(provided_key: str | None) -> None:
    expected_key = get_settings().dhan_auth_admin_key
    if not expected_key:
        raise HTTPException(
            status_code=503,
            detail="Dhan auth admin key is not configured.",
        )
    if not provided_key or not hmac.compare_digest(provided_key, expected_key):
        raise HTTPException(status_code=401, detail="Unauthorized.")


@router.post("/start")
def start_dhan_auth(
    x_tlai_admin_key: str | None = Header(default=None),
) -> RedirectResponse:
    _require_admin_key(x_tlai_admin_key)
    try:
        login_url = start_consent()
    except DhanAuthError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None
    return RedirectResponse(url=login_url, status_code=303)


@router.get("/callback", response_class=HTMLResponse)
def dhan_auth_callback(tokenId: str = Query(min_length=1, max_length=2048)) -> HTMLResponse:
    try:
        result = complete_consent(tokenId)
    except DhanAuthError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from None

    client_id = result["dhan_client_id"] or "not provided"
    expiry = result["expiry_time"] or "not provided"
    return HTMLResponse(
        "<!doctype html><html><head><meta charset='utf-8'><title>Dhan connected</title></head>"
        "<body><h2>Dhan authentication successful</h2>"
        f"<p>Client ID: {client_id}</p><p>Token expiry: {expiry}</p>"
        "<p>You may close this tab and return to TradingLearningAI.</p></body></html>"
    )


@router.get("/status")
def dhan_auth_status(
    x_tlai_admin_key: str | None = Header(default=None),
) -> dict[str, object]:
    _require_admin_key(x_tlai_admin_key)
    return get_auth_status()
