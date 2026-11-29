"""Health endpoints for the management process."""

from __future__ import annotations

from fastapi import APIRouter

from app.core.settings import get_settings

router = APIRouter(tags=["health"])

_MEMORY = {"memory", "inmemory", "in-memory", "in-process", "inprocess", "local"}


@router.get("/health")
async def health() -> dict:
    return {"status": "ok", "service": "mgmt"}


@router.get("/ready")
async def ready() -> dict:
    settings = get_settings()
    queue_backend = (settings.job_queue_backend or "memory").strip().lower()
    controls_backend = (settings.controls_backend or "memory").strip().lower()
    ops_backend = (settings.ops_store_backend or "memory").strip().lower()
    return {
        "ready": True,
        "service": "mgmt",
        "queueBackend": queue_backend,
        "controlsBackend": controls_backend,
        # memory | fs | postgres. postgres also keeps project_controls and gpu_reports.
        "opsStore": ops_backend,
        # Memory worker lives in this process. Redis expects python -m app.jobs.worker.
        "worker": "in-process" if queue_backend in _MEMORY else "external",
    }
