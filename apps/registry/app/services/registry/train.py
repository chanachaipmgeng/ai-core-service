"""In-memory training-worker stub — never calls Ultralytics / GPU."""

from __future__ import annotations

import asyncio
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from app.schemas.registry import TrainJob, TrainJobCreateRequest


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class TrainJobStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}

    def list_jobs(self) -> list[TrainJob]:
        with self._lock:
            jobs = [TrainJob(**j) for j in self._jobs.values()]
        jobs.sort(key=lambda j: j.createdAt or "", reverse=True)
        return jobs

    def get_job(self, job_id: str) -> TrainJob | None:
        with self._lock:
            raw = self._jobs.get(job_id)
            return TrainJob(**raw) if raw else None

    def create_job(self, body: TrainJobCreateRequest, *, duration_ms: int) -> TrainJob:
        job_id = str(uuid.uuid4())
        now = _utcnow()
        raw: dict[str, Any] = {
            "jobId": job_id,
            "status": "queued",
            "modelKey": body.modelKey,
            "baseVersion": body.baseVersion,
            "datasetUri": body.datasetUri,
            "epochs": body.epochs,
            "imgsz": body.imgsz,
            "notes": body.notes,
            "metrics": None,
            "error": None,
            "createdAt": now,
            "updatedAt": now,
        }
        with self._lock:
            self._jobs[job_id] = raw
        task = asyncio.create_task(self._run_stub(job_id, duration_ms))
        with self._lock:
            self._tasks[job_id] = task
        return TrainJob(**raw)

    async def _run_stub(self, job_id: str, duration_ms: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                return
            job["status"] = "running"
            job["updatedAt"] = _utcnow()

        try:
            await asyncio.sleep(max(duration_ms, 0) / 1000.0)
        except asyncio.CancelledError:
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job["status"] not in ("completed", "failed", "cancelled"):
                    job["status"] = "cancelled"
                    job["updatedAt"] = _utcnow()
            raise

        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                return
            job["status"] = "completed"
            job["metrics"] = {
                "mAP50": 0.55,
                "epochs": job.get("epochs") or 1,
                "stub": True,
            }
            job["updatedAt"] = _utcnow()

    def cancel_job(self, job_id: str) -> TrainJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job["status"] in ("completed", "failed", "cancelled"):
                return TrainJob(**job)
            job["status"] = "cancelled"
            job["updatedAt"] = _utcnow()
            task = self._tasks.get(job_id)
            result = TrainJob(**job)
        if task and not task.done():
            task.cancel()
        return result

    def reset(self) -> None:
        with self._lock:
            tasks = list(self._tasks.values())
            self._jobs.clear()
            self._tasks.clear()
        for task in tasks:
            if not task.done():
                task.cancel()


_train_store: TrainJobStore | None = None


def get_train_store() -> TrainJobStore:
    global _train_store
    if _train_store is None:
        _train_store = TrainJobStore()
    return _train_store


def reset_train_store() -> None:
    global _train_store
    if _train_store is not None:
        _train_store.reset()
    _train_store = None
