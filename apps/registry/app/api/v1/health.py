"""Registry process health / ready."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.settings import get_settings
from app.schemas.registry import RegistryHealthOut, RegistryReadyOut

router = APIRouter(tags=["health"])


@router.get("/health", response_model=RegistryHealthOut)
async def health() -> RegistryHealthOut:
    settings = get_settings()
    return RegistryHealthOut(
        status="ok",
        service="registry",
        backend=settings.registry_backend,
        trainBackend=settings.train_backend,
    )


@router.get("/ready", response_model=RegistryReadyOut)
async def ready() -> RegistryReadyOut:
    settings = get_settings()
    backend = (settings.registry_backend or "mock").strip().lower()
    data_dir = (
        settings.registry_data_dir if backend in ("fs", "s3") else None
    )
    return RegistryReadyOut(
        ready=True,
        backend=backend,
        dataDir=data_dir,
        trainBackend=settings.train_backend,
    )
