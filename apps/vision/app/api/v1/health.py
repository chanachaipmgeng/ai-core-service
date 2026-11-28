"""Vision process health / ready."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.core.settings import get_settings
from app.schemas.vision import VisionHealthOut, VisionReadyOut
from app.services.vision.service import get_engine

router = APIRouter(tags=["health"])


@router.get("/health", response_model=VisionHealthOut)
async def health() -> VisionHealthOut:
    settings = get_settings()
    engine = get_engine()
    return VisionHealthOut(
        status="ok",
        service="vision",
        device=getattr(engine, "device", settings.vision_device),
    )


@router.get("/ready", response_model=VisionReadyOut)
async def ready() -> VisionReadyOut:
    settings = get_settings()
    engine = get_engine()
    model_loaded = bool(getattr(engine, "loaded", False))
    ready_ok = model_loaded or not settings.vision_require_model
    if getattr(engine, "name", "") == "mock":
        ready_ok = True
        model_loaded = True
    body = VisionReadyOut(
        ready=ready_ok,
        modelLoaded=model_loaded,
        device=getattr(engine, "device", settings.vision_device),
        engine=getattr(engine, "name", settings.vision_engine),
        modelId=getattr(engine, "model_id", settings.vision_default_model),
    )
    if not ready_ok:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=body.model_dump())
    return body
