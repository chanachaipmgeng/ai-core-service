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
    return parts[2] not in {"jobs", "ocr", "rag", "stream", "guardrails", "inference", "images"}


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


class BodyTooLargeError(ValueError):
    pass


async def read_body_limited(request: Request, limit: int) -> bytes:
    """Read the body once, refusing more than ``limit`` bytes.

    ``Content-Length`` is checked before any byte is read. A chunked body is
    counted while it streams. The result is cached the same way ``request.body()``
    caches it, so the handler behind this middleware still sees the full body.
    """
    cached = getattr(request, "_body", None)
    if cached is not None:
        if len(cached) > limit:
            raise BodyTooLargeError(limit)
        return cached
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            if int(declared) > limit:
                raise BodyTooLargeError(limit)
        except ValueError:
            pass
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise BodyTooLargeError(limit)
        chunks.append(chunk)
    body = b"".join(chunks)
    request._body = body  # same cache attribute Request.body() uses
    return body


def route_token_cost(path: str, rules: dict[str, int], default_cost: int) -> int:
    """Server-side cost for a path: the longest matching TOKEN_COST_RULES prefix, else the default."""
    clean = path.rstrip("/") or "/"
    best: tuple[int, int] | None = None
    for prefix, cost in rules.items():
        if clean == prefix or clean.startswith(prefix + "/"):
            if best is None or len(prefix) > best[0]:
                best = (len(prefix), cost)
    if best is not None:
        return best[1]
    if default_cost < 1:
        raise TokenCostError("default token cost must be >= 1")
    return default_cost


async def declared_token_cost(request: Request) -> int | None:
    """Cost the caller declares (X-Token-Cost or a job's ``tokens``). None when absent."""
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
                    return None
                if isinstance(data, dict) and data.get("tokens") is not None:
                    return _positive_int(data.get("tokens"))
        elif "multipart/form-data" in content_type:
            # Cache the raw body before form() streams it. BaseHTTPMiddleware only
            # replays request.body(); a consumed stream is forwarded as empty.
            await request.body()
            form = await request.form()
            if "tokens" in form and str(form.get("tokens") or "").strip():
                return _positive_int(form.get("tokens"))
    return None


async def resolve_token_cost(
    request: Request, default_cost: int, rules: dict[str, int] | None = None
) -> int:
    """Debit = max(server cost for the route, cost the caller declares).

    The server cost comes from TOKEN_COST_RULES / DEFAULT_TOKEN_COST. A caller can
    declare a larger cost (a big job) but never a smaller one, so a project cannot
    under-report its own usage.
    """
    server_cost = route_token_cost(request.url.path, rules or {}, default_cost)
    declared = await declared_token_cost(request)
    if declared is None:
        return server_cost
    return max(server_cost, declared)


def _positive_int(value: object) -> int:
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError) as exc:
        raise TokenCostError("token cost must be a positive integer") from exc
    if parsed < 1:
        raise TokenCostError("token cost must be a positive integer")
    return parsed


