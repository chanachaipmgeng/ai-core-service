"""Training job store: stub or ultralytics runner, optional jobs.json persistence.

Failure handling:

- A run that raises is retried until ``attempts`` reaches ``max_attempts``, after an
  exponential backoff. Config errors (``_NOT_RETRYABLE``) fail at once.
- Each job trains in a stable directory, so a retry continues from its ``last.pt``.
- ``recover()`` runs at startup. Jobs that were queued or running when the process stopped
  are re-queued (``auto_resume``) or marked failed, never left in ``running``.
- ``resume_job()`` re-queues a failed or cancelled job by hand.
"""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas.registry import TrainJob, TrainJobCreateRequest
from app.services.registry.train_runner import copy_weights_aside, get_runner

# A retry cannot fix these: the dataset, the yaml, or the install is wrong.
_NOT_RETRYABLE: tuple[type[BaseException], ...] = (
    ValueError,
    FileNotFoundError,
    NotADirectoryError,
    PermissionError,
    ImportError,
)
_BACKOFF_CAP_SECONDS = 300.0
_ACTIVE = ("queued", "running")
_FINISHED = ("completed", "failed", "cancelled")


def _retryable(exc: BaseException) -> bool:
    return not (isinstance(exc, _NOT_RETRYABLE) or isinstance(exc.__cause__, _NOT_RETRYABLE))


def _append_log(job: dict[str, Any], line: str) -> None:
    logs = list(job.get("logs") or [])
    logs.append(line)
    job["logs"] = logs


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class TrainJobStore:
    def __init__(
        self,
        *,
        backend: str = "stub",
        duration_ms: int = 50,
        data_dir: str | None = None,
        work_dir: str = "./data/registry/train_work",
        auto_register: bool = True,
        auto_activate: bool = False,
        device: str = "cpu",
        max_attempts: int = 3,
        retry_backoff_seconds: float = 30.0,
        auto_resume: bool = True,
    ) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._backend = (backend or "stub").strip().lower()
        self._duration_ms = duration_ms
        self._work_dir = Path(work_dir)
        self._auto_register = auto_register
        self._auto_activate = auto_activate
        self._device = device or "cpu"
        self._max_attempts = max(1, int(max_attempts))
        self._retry_backoff_seconds = max(0.0, float(retry_backoff_seconds))
        self._auto_resume = bool(auto_resume)
        self._persist_path: Path | None = None
        if data_dir:
            root = Path(data_dir)
            root.mkdir(parents=True, exist_ok=True)
            self._persist_path = root / "jobs.json"
            self._load()

    def _load(self) -> None:
        if not self._persist_path or not self._persist_path.exists():
            return
        try:
            raw = json.loads(self._persist_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                self._jobs = {k: v for k, v in raw.items() if isinstance(v, dict)}
        except Exception:
            self._jobs = {}

    def _save(self) -> None:
        if not self._persist_path:
            return
        with self._lock:
            payload = dict(self._jobs)
        self._persist_path.write_text(json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8")

    def list_jobs(self) -> list[TrainJob]:
        with self._lock:
            jobs = [TrainJob(**j) for j in self._jobs.values()]
        jobs.sort(key=lambda j: j.createdAt or "", reverse=True)
        return jobs

    def get_job(self, job_id: str) -> TrainJob | None:
        with self._lock:
            raw = self._jobs.get(job_id)
            return TrainJob(**raw) if raw else None

    def create_job(self, body: TrainJobCreateRequest, *, duration_ms: int | None = None) -> TrainJob:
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
            "logs": ["status=queued"],
            "history": [],
            "attempts": 1,
            "maxAttempts": self._max_attempts,
            "resumedFrom": None,
            "createdAt": now,
            "updatedAt": now,
        }
        with self._lock:
            self._jobs[job_id] = raw
        self._save()
        self._start(job_id, duration_ms)
        return TrainJob(**raw)

    def _start(self, job_id: str, duration_ms: int | None = None) -> None:
        ms = self._duration_ms if duration_ms is None else duration_ms
        task = asyncio.create_task(self._run_job(job_id, ms))
        with self._lock:
            self._tasks[job_id] = task

    def checkpoint_path(self, job_id: str) -> Path:
        """Where Ultralytics writes this job's last.pt. The same path for every attempt."""
        return self._job_dir(job_id) / "runs" / job_id / "weights" / "last.pt"

    def _job_dir(self, job_id: str) -> Path:
        return self._work_dir / "jobs" / job_id

    def recover(self) -> list[str]:
        """Settle jobs a previous process left queued or running. Needs a running event loop.

        Returns the ids that were re-queued.
        """
        resumed: list[str] = []
        with self._lock:
            for job_id, job in self._jobs.items():
                status = job.get("status")
                if status not in _ACTIVE:
                    continue
                attempts = int(job.get("attempts") or 1)
                limit = int(job.get("maxAttempts") or self._max_attempts)
                job["updatedAt"] = _utcnow()
                if self._auto_resume and attempts < limit:
                    job["attempts"] = attempts + 1
                    job["maxAttempts"] = limit
                    job["status"] = "queued"
                    _append_log(
                        job,
                        f"status=queued resumed after restart (was {status}, attempt {attempts + 1}/{limit})",
                    )
                    resumed.append(job_id)
                else:
                    reason = "no attempts left" if self._auto_resume else "TRAIN_AUTO_RESUME=false"
                    job["status"] = "failed"
                    job["error"] = f"interrupted: registry stopped while the job was {status} ({reason})"
                    _append_log(job, f"status=failed {job['error']}")
        self._save()
        for job_id in resumed:
            self._start(job_id)
        return resumed

    def resume_job(self, job_id: str) -> TrainJob | None:
        """Re-queue a failed or cancelled job. None if unknown; ValueError if not resumable."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job.get("status") not in ("failed", "cancelled"):
                raise ValueError(f"Cannot resume job in status={job.get('status')}")
            attempts = int(job.get("attempts") or 1) + 1
            job["attempts"] = attempts
            job["maxAttempts"] = max(int(job.get("maxAttempts") or self._max_attempts), attempts)
            job["status"] = "queued"
            job["error"] = None
            job["updatedAt"] = _utcnow()
            _append_log(job, f"status=queued manual resume (attempt {attempts})")
            result = TrainJob(**job)
        self._save()
        self._start(job_id)
        return result

    async def _run_job(self, job_id: str, duration_ms: int) -> None:
        bump = False
        while True:
            run_job = self._begin_attempt(job_id, bump)
            if run_job is None:
                return
            try:
                if self._backend == "stub":
                    await asyncio.sleep(max(duration_ms, 0) / 1000.0)
                    metrics = get_runner("stub", device=self._device).run(
                        run_job, work_dir=self._work_dir
                    )
                else:
                    metrics = await asyncio.to_thread(self._run_ultralytics, run_job)
            except asyncio.CancelledError:
                self._mark_cancelled(job_id)
                raise
            except Exception as exc:
                delay = self._after_failure(job_id, exc)
                if delay is None:
                    return
                try:
                    await asyncio.sleep(delay)
                except asyncio.CancelledError:
                    self._mark_cancelled(job_id)
                    raise
                bump = True
                continue
            break

        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                return
            history = metrics.pop("history", None) if isinstance(metrics, dict) else None
            extra_logs = metrics.pop("logs", None) if isinstance(metrics, dict) else None
            job["status"] = "completed"
            job["metrics"] = metrics
            job["error"] = None
            if isinstance(history, list):
                job["history"] = history
            logs = list(job.get("logs") or [])
            if isinstance(extra_logs, list):
                logs.extend(str(line) for line in extra_logs)
            logs.append("status=completed")
            job["logs"] = logs
            job["updatedAt"] = _utcnow()
        self._save()

        if self._auto_register and metrics.get("weightsPath") and job.get("modelKey"):
            try:
                await asyncio.to_thread(self._register_weights, job, metrics)
            except Exception as exc:
                with self._lock:
                    j = self._jobs.get(job_id)
                    if j:
                        j.setdefault("metrics", {})
                        if isinstance(j["metrics"], dict):
                            j["metrics"]["registerError"] = str(exc)
                        j["updatedAt"] = _utcnow()
                self._save()

    def _begin_attempt(self, job_id: str, bump: bool) -> dict[str, Any] | None:
        """Mark the job running. Returns the job the runner sees, or None if it was cancelled."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                return None
            if bump:
                job["attempts"] = int(job.get("attempts") or 1) + 1
            attempts = int(job.get("attempts") or 1)
            checkpoint = self.checkpoint_path(job_id)
            resume_from = str(checkpoint) if attempts > 1 and checkpoint.is_file() else None
            job["resumedFrom"] = resume_from
            job["status"] = "running"
            job["updatedAt"] = _utcnow()
            line = "status=running"
            if attempts > 1:
                line += f" attempt {attempts}"
            if resume_from:
                line += f" from {resume_from}"
            _append_log(job, line)
            run_job = dict(job)
            run_job["resumeFrom"] = resume_from
        self._save()
        return run_job

    def _mark_cancelled(self, job_id: str) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if job and job["status"] not in _FINISHED:
                job["status"] = "cancelled"
                job["updatedAt"] = _utcnow()
        self._save()

    def _after_failure(self, job_id: str, exc: Exception) -> float | None:
        """Record a failed attempt. Returns the wait before the next attempt, or None if done."""
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                return None
            attempts = int(job.get("attempts") or 1)
            limit = int(job.get("maxAttempts") or self._max_attempts)
            job["error"] = str(exc)
            job["updatedAt"] = _utcnow()
            delay: float | None
            if _retryable(exc) and attempts < limit:
                delay = min(self._retry_backoff_seconds * (2 ** (attempts - 1)), _BACKOFF_CAP_SECONDS)
                job["status"] = "queued"
                _append_log(job, f"attempt {attempts}/{limit} failed: {exc}")
                _append_log(job, f"status=queued retry in {delay:.0f}s (attempt {attempts + 1}/{limit})")
            else:
                delay = None
                job["status"] = "failed"
                why = "" if _retryable(exc) else " (not retryable)"
                _append_log(job, f"status=failed {exc}{why}")
        self._save()
        return delay

    def _run_ultralytics(self, job: dict[str, Any]) -> dict[str, Any]:
        job_id = str(job["jobId"])
        job = dict(job)
        job["device"] = job.get("device") or self._device
        # Stable per job, so a retry finds runs/{jobId}/weights/last.pt.
        work = self._job_dir(job_id)
        metrics = get_runner("ultralytics", device=self._device).run(job, work_dir=work)
        weights = metrics.get("weightsPath")
        if weights:
            kept = copy_weights_aside(str(weights), self._work_dir / "artifacts" / job_id)
            metrics["weightsPath"] = str(kept)
        return metrics

    def _register_weights(self, job: dict[str, Any], metrics: dict[str, Any]) -> None:
        from app.services.registry.store import get_store

        path = metrics.get("weightsPath")
        if not path:
            return
        data = Path(str(path)).read_bytes()
        version = f"train-{job['jobId'][:8]}"
        from app.core.settings import get_settings
        from app.services.registry.compare import promote_block
        from app.services.registry.materialize import materialize_after_activate

        activate = bool(self._auto_activate)
        if activate:
            blocked = promote_block(str(job["modelKey"]), version)
            if blocked:
                # Registered as staging; compare it, then promote by hand.
                activate = False
                metrics["autoActivateSkipped"] = f"promote_gated: {blocked}"
        entry = get_store().register(
            model_key=str(job["modelKey"]),
            version=version,
            artifact=data,
            metrics={k: v for k, v in metrics.items() if k not in ("weightsPath", "autoActivateSkipped")},
            activate=activate,
        )
        settings = get_settings()
        materialize_after_activate(
            get_store(),
            entry,
            dest_dir=settings.registry_materialize_dir,
            on_activate=activate and settings.registry_materialize_on_activate,
            reload_url=settings.vision_reload_url,
            api_key=next(iter(settings.api_keys()), ""),
        )

    def cancel_job(self, job_id: str) -> TrainJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job["status"] in _FINISHED:
                return TrainJob(**job)
            job["status"] = "cancelled"
            job["updatedAt"] = _utcnow()
            _append_log(job, "status=cancelled")
            task = self._tasks.get(job_id)
            result = TrainJob(**job)
        self._save()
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
        self._save()


_train_store: TrainJobStore | None = None


def get_train_store() -> TrainJobStore:
    global _train_store
    if _train_store is None:
        from app.core.settings import get_settings

        settings = get_settings()
        backend = (settings.registry_backend or "mock").strip().lower()
        data_dir = settings.registry_data_dir if backend in ("fs", "s3") else None
        # Persist jobs for stub too when explicitly using fs/s3 data dir
        if (settings.train_backend or "stub").strip().lower() != "stub" and not data_dir:
            data_dir = settings.registry_data_dir
        _train_store = TrainJobStore(
            backend=settings.train_backend,
            duration_ms=settings.train_stub_duration_ms,
            data_dir=data_dir,
            work_dir=settings.train_work_dir,
            auto_register=settings.train_auto_register,
            auto_activate=settings.train_auto_activate,
            device=settings.train_device,
            max_attempts=settings.train_max_attempts,
            retry_backoff_seconds=settings.train_retry_backoff_seconds,
            auto_resume=settings.train_auto_resume,
        )
    return _train_store


def reset_train_store() -> None:
    global _train_store
    if _train_store is not None:
        _train_store.reset()
    _train_store = None
