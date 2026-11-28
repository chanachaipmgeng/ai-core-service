"""Face process health / ready."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, status

from app.core.settings import get_settings
from app.schemas.face import FaceHealthOut, FaceReadyOut
from app.services.face.service import get_engine

router = APIRouter(tags=["health"])


@router.get("/health", response_model=FaceHealthOut)
async def health() -> FaceHealthOut:
    settings = get_settings()
    engine = get_engine()
    return FaceHealthOut(status="ok", service="face", device=getattr(engine, "device", settings.face_device))


@router.get("/ready", response_model=FaceReadyOut)
async def ready() -> FaceReadyOut:
    settings = get_settings()
    engine = get_engine()
    model_loaded = bool(getattr(engine, "loaded", False))
    ready_ok = model_loaded or not settings.face_require_model
    # mock is always considered ready once constructed
    if getattr(engine, "name", "") == "mock":
        ready_ok = True
        model_loaded = True
    body = FaceReadyOut(
        ready=ready_ok,
        modelLoaded=model_loaded,
        device=getattr(engine, "device", settings.face_device),
        engine=getattr(engine, "name", settings.face_engine),
        modelVersion=getattr(engine, "model_version", settings.face_model_name),
    )
    if not ready_ok:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=body.model_dump())
    return body
