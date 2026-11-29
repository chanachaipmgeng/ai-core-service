"""Shared request helpers for BFF-local /v1/core routes."""

from __future__ import annotations

from fastapi import HTTPException, Request, status

from app.core.errors import error_body
from app.core.guard import request_id_for


def project_id_of(request: Request) -> str:
    project_id = getattr(request.state, "project_id", None)
    if not project_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=error_body("unauthorized", "Invalid or missing API key", 401, request_id_for(request)),
        )
    return str(project_id)


def fail(request: Request, status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=error_body(code, message, status_code, request_id_for(request)),
    )
