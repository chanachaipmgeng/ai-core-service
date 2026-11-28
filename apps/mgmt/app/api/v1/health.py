"""Health endpoints for the management process."""

from __future__ import annotations

from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "mgmt"}


@router.get("/ready")
async def ready() -> dict:
    return {"ready": True, "service": "mgmt"}
