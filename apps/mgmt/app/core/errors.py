"""Error envelope shared by the management BFF.

FastAPI wraps this dict as ``{"detail": {"error": ...}}`` when it is passed as
``HTTPException.detail``. Middleware responses use the same wrapper.
"""

from __future__ import annotations


def error_body(code: str, message: str, status_code: int, request_id: str) -> dict:
    return {
        "error": {
            "code": code,
            "message": message,
            "status": status_code,
            "requestId": request_id,
        }
    }
