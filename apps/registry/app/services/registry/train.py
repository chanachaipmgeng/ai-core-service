"""Training job store — stub or ultralytics runner; optional jobs.json persistence."""

from __future__ import annotations

import asyncio
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas.registry import TrainJob, TrainJobCreateRequest
from app.services.registry.train_runner import copy_weights_aside, get_runner, make_temp_work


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
            "createdAt": now,
            "updatedAt": now,
        }
        with self._lock:
            self._jobs[job_id] = raw
        self._save()
        ms = self._duration_ms if duration_ms is None else duration_ms
        task = asyncio.create_task(self._run_job(job_id, ms))
        with self._lock:
            self._tasks[job_id] = task
        return TrainJob(**raw)

    async def _run_job(self, job_id: str, duration_ms: int) -> None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job or job["status"] == "cancelled":
                return
            job["status"] = "running"
            job["updatedAt"] = _utcnow()
            logs = list(job.get("logs") or [])
            logs.append("status=running")
            job["logs"] = logs
        self._save()

        try:
            if self._backend == "stub":
                await asyncio.sleep(max(duration_ms, 0) / 1000.0)
                metrics = get_runner("stub", device=self._device).run(
                    job or {}, work_dir=self._work_dir
                )
            else:
                metrics = await asyncio.to_thread(self._run_ultralytics, job_id)
        except asyncio.CancelledError:
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job["status"] not in ("completed", "failed", "cancelled"):
                    job["status"] = "cancelled"
                    job["updatedAt"] = _utcnow()
            self._save()
            raise
        except Exception as exc:
            with self._lock:
                job = self._jobs.get(job_id)
                if job and job["status"] != "cancelled":
                    job["status"] = "failed"
                    job["error"] = str(exc)
                    logs = list(job.get("logs") or [])
                    logs.append(f"status=failed {exc}")
                    job["logs"] = logs
                    job["updatedAt"] = _utcnow()
            self._save()
            return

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

    def _run_ultralytics(self, job_id: str) -> dict[str, Any]:
        with self._lock:
            job = dict(self._jobs.get(job_id) or {})
        job["device"] = job.get("device") or self._device
        work = make_temp_work(self._work_dir)
        try:
            metrics = get_runner("ultralytics", device=self._device).run(job, work_dir=work)
            weights = metrics.get("weightsPath")
            if weights:
                kept = copy_weights_aside(str(weights), self._work_dir / "artifacts" / job_id)
                metrics["weightsPath"] = str(kept)
            return metrics
        finally:
            # leave artifacts; temp run dirs can stay for debug
            pass

    def _register_weights(self, job: dict[str, Any], metrics: dict[str, Any]) -> None:
        from app.services.registry.store import get_store

        path = metrics.get("weightsPath")
        if not path:
            return
        data = Path(str(path)).read_bytes()
        version = f"train-{job['jobId'][:8]}"
        from app.core.settings import get_settings
        from app.services.registry.materialize import materialize_after_activate

        entry = get_store().register(
            model_key=str(job["modelKey"]),
            version=version,
            artifact=data,
            metrics={k: v for k, v in metrics.items() if k != "weightsPath"},
            activate=bool(self._auto_activate),
        )
        settings = get_settings()
        materialize_after_activate(
            get_store(),
            entry,
            dest_dir=settings.registry_materialize_dir,
            on_activate=bool(self._auto_activate) and settings.registry_materialize_on_activate,
            reload_url=settings.vision_reload_url,
            api_key=next(iter(settings.api_keys()), ""),
        )

    def cancel_job(self, job_id: str) -> TrainJob | None:
        with self._lock:
            job = self._jobs.get(job_id)
            if not job:
                return None
            if job["status"] in ("completed", "failed", "cancelled"):
                return TrainJob(**job)
            job["status"] = "cancelled"
            job["updatedAt"] = _utcnow()
            logs = list(job.get("logs") or [])
            logs.append("status=cancelled")
            job["logs"] = logs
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
        )
    return _train_store


def reset_train_store() -> None:
    global _train_store
    if _train_store is not None:
        _train_store.reset()
    _train_store = None
