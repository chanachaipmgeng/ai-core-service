"""Service API-key auth for Phase 1."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import Depends, Header, HTTPException, Request, status

from ai_core_common.security import key_matches
from app.core.settings import Settings, get_settings


async def require_api_key(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
    x_tenant_id: Annotated[str | None, Header()] = None,
    settings: Settings = Depends(get_settings),
) -> str:
    """Validate X-API-Key; stash request/tenant ids on request.state."""
    request_id = (
        getattr(request.state, "request_id", None)
        or request.headers.get("x-request-id")
        or str(uuid.uuid4())
    )
    request.state.request_id = request_id
    request.state.tenant_id = (x_tenant_id or "").strip() or None

    keys = settings.api_keys()
    if not keys:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=_error("misconfigured", "CORE_API_KEYS is empty", 503, request_id),
        )
    if not key_matches(x_api_key, keys):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=_error("unauthorized", "Invalid or missing X-API-Key", 401, request_id),
        )
    return x_api_key.strip()


def _error(code: str, message: str, status_code: int, request_id: str) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "status": status_code,
            "requestId": request_id,
        }
    }


def error_body(code: str, message: str, status_code: int, request_id: str) -> dict:
    return _error(code, message, status_code, request_id)
