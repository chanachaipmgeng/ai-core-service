"""Training stub HTTP routes — no GPU / Ultralytics."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth import error_body, require_api_key
from app.core.settings import get_settings
from app.schemas.registry import (
    TrainJob,
    TrainJobCreateRequest,
    TrainJobListResponse,
    TrainWorker,
    TrainWorkerReport,
    TrainWorkersResponse,
)
from app.services.registry.train import get_train_store
from app.services.registry.workers import list_workers, report_worker

router = APIRouter(prefix="/v1/train", tags=["train"], dependencies=[Depends(require_api_key)])


@router.get("/workers", response_model=TrainWorkersResponse)
async def get_workers() -> TrainWorkersResponse:
    settings = get_settings()
    jobs = get_train_store().list_jobs()
    return list_workers(jobs, backend=(settings.train_backend or "stub").strip().lower())


@router.post("/workers/report", response_model=TrainWorker)
async def post_worker_report(body: TrainWorkerReport, request: Request) -> TrainWorker:
    if not body.workerId.strip():
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "workerId is required", 400, _request_id(request)),
        )
    return report_worker(body)


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


@router.get("/jobs", response_model=TrainJobListResponse)
async def list_jobs() -> TrainJobListResponse:
    return TrainJobListResponse(items=get_train_store().list_jobs())


@router.post("/jobs", response_model=TrainJob, status_code=status.HTTP_201_CREATED)
async def create_job(body: TrainJobCreateRequest) -> TrainJob:
    settings = get_settings()
    return get_train_store().create_job(body, duration_ms=settings.train_stub_duration_ms)


@router.get("/jobs/{job_id}", response_model=TrainJob)
async def get_job(job_id: str, request: Request) -> TrainJob:
    job = get_train_store().get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown jobId: {job_id}", 404, _request_id(request)),
        )
    return job


@router.post("/jobs/{job_id}/cancel", response_model=TrainJob)
async def cancel_job(job_id: str, request: Request) -> TrainJob:
    store = get_train_store()
    job = store.get_job(job_id)
    if job is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown jobId: {job_id}", 404, _request_id(request)),
        )
    if job.status in ("completed", "failed"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body(
                "bad_request",
                f"Cannot cancel job in status={job.status}",
                400,
                _request_id(request),
            ),
        )
    cancelled = store.cancel_job(job_id)
    assert cancelled is not None
    return cancelled


@router.post("/jobs/{job_id}/resume", response_model=TrainJob)
async def resume_job(job_id: str, request: Request) -> TrainJob:
    """Re-queue a failed or cancelled job. A later attempt continues from its last.pt."""
    store = get_train_store()
    try:
        resumed = store.resume_job(job_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, _request_id(request)),
        ) from exc
    if resumed is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown jobId: {job_id}", 404, _request_id(request)),
        )
    return resumed
