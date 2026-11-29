"""Admit /v1/core/* before the handler runs: auth, quota, rate, breaker.

The HTTP handler is not where the heavy job runs. This only decides whether the
door accepts the call, then releases the in-flight slot when the response is done.
"""

from __future__ import annotations

import json
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse

from app.core.errors import error_body


class TokenCostError(ValueError):
    pass


def is_upstream_call(path: str) -> bool:
    """Proxy calls observe the breaker. Job create/poll does not reset it."""
    parts = [part for part in path.split("/") if part]
    # v1 / core / {process} / ...
    if len(parts) < 3 or parts[0] != "v1" or parts[1] != "core":
        return False
    # Local BFF services are not upstream process calls, so they do not move the breaker.
    return parts[2] not in {"jobs", "ocr", "rag", "stream", "guardrails", "inference"}


def presented_key(request: Request) -> str | None:
    """X-API-Key wins when both are sent. Bearer is the same key, not a second identity."""
    header = request.headers.get("x-api-key")
    if header and header.strip():
        return header.strip()
    authorization = request.headers.get("authorization")
    if not authorization:
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return None


def request_id_for(request: Request) -> str:
    current = getattr(request.state, "request_id", None)
    if current:
        return str(current)
    incoming = request.headers.get("x-request-id")
    request_id = incoming.strip() if incoming and incoming.strip() else str(uuid.uuid4())
    request.state.request_id = request_id
    return request_id


def error_response(
    code: str,
    message: str,
    status_code: int,
    request_id: str,
    retry_after: int | None = None,
) -> JSONResponse:
    headers: dict[str, str] = {}
    if retry_after is not None:
        headers["Retry-After"] = str(max(1, int(retry_after)))
    return JSONResponse(
        status_code=status_code,
        content={"detail": error_body(code, message, status_code, request_id)},
        headers=headers,
    )


async def resolve_token_cost(request: Request, default_cost: int) -> int:
    header = request.headers.get("x-token-cost")
    if header is not None and header.strip() != "":
        return _positive_int(header)
    path = request.url.path.rstrip("/") or "/"
    if request.method.upper() == "POST" and path == "/v1/core/jobs":
        content_type = request.headers.get("content-type", "")
        if "application/json" in content_type:
            raw = await request.body()
            if raw:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    return default_cost
                if isinstance(data, dict) and data.get("tokens") is not None:
                    return _positive_int(data.get("tokens"))
        elif "multipart/form-data" in content_type:
            # Cache the raw body before form() streams it. BaseHTTPMiddleware only
            # replays request.body(); a consumed stream is forwarded as empty.
            await request.body()
            form = await request.form()
            if "tokens" in form and str(form.get("tokens") or "").strip():
                return _positive_int(form.get("tokens"))
    if default_cost < 1:
        raise TokenCostError("default token cost must be >= 1")
    return default_cost


def _positive_int(value: object) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise TokenCostError("token cost must be a positive integer") from exc
    if parsed < 1:
        raise TokenCostError("token cost must be a positive integer")
    return parsed


