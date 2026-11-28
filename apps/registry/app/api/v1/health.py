"""Registry process health / ready."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, status

from app.core.settings import get_settings
from app.schemas.registry import RegistryHealthOut, RegistryReadyOut

router = APIRouter(tags=["health"])


def _probe_store(settings) -> tuple[bool, str | None]:
    backend = (settings.registry_backend or "mock").strip().lower()
    if backend == "mock":
        return True, None
    if backend == "fs":
        root = Path(settings.registry_data_dir)
        try:
            root.mkdir(parents=True, exist_ok=True)
            probe = root / ".ready_probe"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink(missing_ok=True)
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"fs store not writable: {exc}"
    if backend == "s3":
        try:
            from app.services.registry.store import get_store

            store = get_store()
            # Touch index via list; S3RegistryStore also ensures bucket on init.
            store.list_models()
            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"s3 store unavailable: {exc}"
    return False, f"unknown registry backend: {backend}"


def _probe_train(settings) -> tuple[bool, str | None]:
    backend = (settings.train_backend or "stub").strip().lower()
    if backend == "stub":
        return True, None
    if backend == "ultralytics":
        try:
            import ultralytics  # noqa: F401

            return True, None
        except Exception as exc:  # noqa: BLE001
            return False, f"ultralytics unavailable: {exc}"
    return False, f"unknown train backend: {backend}"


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
    data_dir = settings.registry_data_dir if backend in ("fs", "s3") else None
    store_ok, store_detail = _probe_store(settings)
    train_ok, train_detail = _probe_train(settings)

    ready_ok = True
    details: list[str] = []
    if settings.registry_require_store and not store_ok:
        ready_ok = False
        if store_detail:
            details.append(store_detail)
    if settings.train_require_engine and not train_ok:
        ready_ok = False
        if train_detail:
            details.append(train_detail)

    body = RegistryReadyOut(
        ready=ready_ok,
        backend=backend,
        dataDir=data_dir,
        trainBackend=settings.train_backend,
        storeOk=store_ok,
        trainOk=train_ok,
        detail="; ".join(details) if details else None,
    )
    if not ready_ok:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=body.model_dump())
    return body
