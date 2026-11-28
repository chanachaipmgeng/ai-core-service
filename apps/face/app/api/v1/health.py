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
    # Liveness only — process is up even if models failed to load.
    return FaceHealthOut(
        status="ok",
        service="face",
        device=getattr(engine, "device", settings.face_device),
    )


@router.get("/ready", response_model=FaceReadyOut)
async def ready() -> FaceReadyOut:
    settings = get_settings()
    engine = get_engine()
    engine_name = getattr(engine, "name", settings.face_engine)
    model_loaded = bool(getattr(engine, "loaded", False))
    # mock is always considered ready once constructed
    if engine_name == "mock":
        ready_ok = True
        model_loaded = True
    else:
        # InsightFace (and future engines): modelLoaded must reflect real load state.
        ready_ok = model_loaded if settings.face_require_model else True
    body = FaceReadyOut(
        ready=ready_ok,
        modelLoaded=model_loaded,
        device=getattr(engine, "device", settings.face_device),
        engine=engine_name,
        modelVersion=getattr(engine, "model_version", settings.face_model_name),
    )
    if not ready_ok:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=body.model_dump())
    return body
