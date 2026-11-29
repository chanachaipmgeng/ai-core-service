"""Training worker status.

The process-local queue is always visible. GPU fields stay empty until a worker
POSTs ``/v1/train/workers/report`` — this host does not invent NVIDIA metrics.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

from app.schemas.registry import TrainJob, TrainWorker, TrainWorkerReport, TrainWorkersResponse

_lock = threading.Lock()
_reports: dict[str, dict] = {}


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def reset_worker_reports() -> None:
    with _lock:
        _reports.clear()


def report_worker(body: TrainWorkerReport) -> TrainWorker:
    worker = TrainWorker(
        workerId=body.workerId.strip(),
        status=body.status,
        backend=body.backend,
        currentJobId=body.currentJobId,
        gpu=body.gpu,
        reportedAt=_utcnow(),
        detail=body.detail,
    )
    with _lock:
        _reports[worker.workerId] = worker.model_dump()
    return worker


def _gpu_reported(worker: TrainWorker) -> bool:
    gpu = worker.gpu
    if gpu is None:
        return False
    return any(
        value is not None
        for value in (gpu.name, gpu.utilization, gpu.memoryUsedMb, gpu.memoryTotalMb)
    )


def list_workers(jobs: list[TrainJob], *, backend: str) -> TrainWorkersResponse:
    with _lock:
        reported = [TrainWorker(**row) for row in _reports.values()]
    running = [job for job in jobs if job.status == "running"]
    queued = [job for job in jobs if job.status == "queued"]
    if not any(worker.workerId == "local" for worker in reported):
        reported.insert(
            0,
            TrainWorker(
                workerId="local",
                status="busy" if running else "idle",
                backend=backend,
                currentJobId=running[0].jobId if running else None,
                gpu=None,
                reportedAt=None,
                detail=(
                    "Process-local queue. GPU utilization is unavailable until a worker "
                    "POSTs /v1/train/workers/report."
                ),
            ),
        )
    available = any(_gpu_reported(worker) for worker in reported)
    if available:
        detail = "At least one worker reported GPU metrics."
    else:
        detail = (
            f"GPU metrics unavailable on this host (train backend={backend}). "
            "Loss and accuracy still come from job history when the runner records them. "
            "A worker can POST /v1/train/workers/report with a gpu object."
        )
    reported.sort(key=lambda worker: (worker.workerId != "local", worker.workerId))
    return TrainWorkersResponse(
        available=available,
        detail=detail,
        queuedJobs=len(queued),
        runningJobs=len(running),
        workers=reported,
    )
