"""One error body for every process: ``{"detail": {"error": {code, message, status, requestId}}}``.

Handlers already raise ``HTTPException(detail={"error": {...}})``. FastAPI and Starlette raise plain
string details of their own (a multipart body that does not parse, an unknown route, a wrong
method); ``install_error_envelope`` gives those the same envelope so a client can always read
``detail.error.code``. Non-string details (the envelope itself, FastAPI's 422 list) pass through.
"""

from __future__ import annotations

import uuid
from typing import Any

CODES = {
    400: "bad_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    415: "unsupported_media_type",
    429: "rate_limited",
}


def envelope(code: str, message: str, status: int, request_id: str) -> dict[str, Any]:
    return {"error": {"code": code, "message": message, "status": status, "requestId": request_id}}


def install_error_envelope(app: Any) -> None:
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    @app.exception_handler(StarletteHTTPException)
    async def _plain_http_errors(request, exc):  # noqa: ANN001 - FastAPI handler signature
        if not isinstance(exc.detail, str):
            body = {"detail": exc.detail}
        else:
            status = exc.status_code
            code = CODES.get(status, "server_error" if status >= 500 else "error")
            request_id = getattr(request.state, "request_id", None) or uuid.uuid4().hex
            body = {"detail": envelope(code, exc.detail or "Request failed", status, str(request_id))}
        return JSONResponse(body, status_code=exc.status_code, headers=getattr(exc, "headers", None))
