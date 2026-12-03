"""Train failure handling: restart recovery, automatic retry, resume from last.pt."""

from __future__ import annotations

import asyncio
import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest

from app.services.registry import train as train_mod
from app.services.registry.train import TrainJobStore
from app.services.registry.train_runner import UltralyticsTrainRunner


class _FlakyRunner:
    """Fails with the given exceptions in order, then succeeds. Records every job it saw."""

    def __init__(self, failures: list[Exception]) -> None:
        self.failures = list(failures)
        self.seen: list[dict[str, Any]] = []

    def run(self, job: dict[str, Any], *, work_dir: Path) -> dict[str, Any]:
        self.seen.append(dict(job))
        if self.failures:
            raise self.failures.pop(0)
        return {"stub": True, "epochs": 1, "resumedFrom": job.get("resumeFrom")}


def _store(tmp_path: Path, **kw: Any) -> TrainJobStore:
    opts: dict[str, Any] = {
        "backend": "stub",
        "duration_ms": 0,
        "data_dir": str(tmp_path / "data"),
        "work_dir": str(tmp_path / "work"),
        "auto_register": False,
        "max_attempts": 3,
        "retry_backoff_seconds": 0.0,
        "auto_resume": True,
    }
    opts.update(kw)
    return TrainJobStore(**opts)


async def _wait_done(store: TrainJobStore, job_id: str, timeout: float = 5.0):
    deadline = asyncio.get_running_loop().time() + timeout
    while True:
        job = store.get_job(job_id)
        assert job is not None
        if job.status in ("completed", "failed", "cancelled"):
            return job
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"job stuck in {job.status}: {job.logs}")
        await asyncio.sleep(0.01)


def _patch_runner(monkeypatch: pytest.MonkeyPatch, runner: _FlakyRunner) -> None:
    monkeypatch.setattr(train_mod, "get_runner", lambda backend, device="cpu": runner)


def _seed_jobs(tmp_path: Path, jobs: dict[str, dict[str, Any]]) -> None:
    data = tmp_path / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "jobs.json").write_text(json.dumps(jobs), encoding="utf-8")


def _orphan(job_id: str, status: str, attempts: int = 1) -> dict[str, Any]:
    return {
        "jobId": job_id,
        "status": status,
        "modelKey": "m",
        "datasetUri": "mock://d",
        "epochs": 1,
        "imgsz": 640,
        "logs": [f"status={status}"],
        "history": [],
        "attempts": attempts,
        "createdAt": "2026-12-01T00:00:00Z",
        "updatedAt": "2026-12-01T00:00:00Z",
    }


# --- restart recovery -------------------------------------------------------


async def test_orphaned_jobs_resume_after_restart(tmp_path, monkeypatch):
    runner = _FlakyRunner([])
    _patch_runner(monkeypatch, runner)
    _seed_jobs(tmp_path, {"a": _orphan("a", "running"), "b": _orphan("b", "queued")})
    store = _store(tmp_path)
    resumed = store.recover()
    assert sorted(resumed) == ["a", "b"]
    for job_id in ("a", "b"):
        job = await _wait_done(store, job_id)
        assert job.status == "completed"
        assert job.attempts == 2
        assert any("restart" in line for line in job.logs)


async def test_orphan_without_auto_resume_is_failed_not_stuck(tmp_path, monkeypatch):
    _patch_runner(monkeypatch, _FlakyRunner([]))
    _seed_jobs(tmp_path, {"a": _orphan("a", "running")})
    store = _store(tmp_path, auto_resume=False)
    assert store.recover() == []
    job = store.get_job("a")
    assert job is not None
    assert job.status == "failed"
    assert "interrupted" in (job.error or "")


async def test_orphan_out_of_attempts_is_failed(tmp_path, monkeypatch):
    _patch_runner(monkeypatch, _FlakyRunner([]))
    _seed_jobs(tmp_path, {"a": _orphan("a", "running", attempts=3)})
    store = _store(tmp_path, max_attempts=3)
    assert store.recover() == []
    job = store.get_job("a")
    assert job is not None and job.status == "failed"


async def test_finished_jobs_are_left_alone_on_restart(tmp_path, monkeypatch):
    _patch_runner(monkeypatch, _FlakyRunner([]))
    done = _orphan("a", "completed")
    _seed_jobs(tmp_path, {"a": done})
    store = _store(tmp_path)
    assert store.recover() == []
    job = store.get_job("a")
    assert job is not None and job.status == "completed" and job.attempts == 1


# --- automatic retry --------------------------------------------------------


async def test_transient_failure_is_retried(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    runner = _FlakyRunner([RuntimeError("CUDA out of memory")])
    _patch_runner(monkeypatch, runner)
    store = _store(tmp_path)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="mock://d"))
    job = await _wait_done(store, created.jobId)
    assert job.status == "completed"
    assert job.attempts == 2
    assert job.maxAttempts == 3
    assert any("retry" in line for line in job.logs)
    assert len(runner.seen) == 2


async def test_config_error_is_not_retried(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    runner = _FlakyRunner([FileNotFoundError("dataset not found: /x")])
    _patch_runner(monkeypatch, runner)
    store = _store(tmp_path)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="/x"))
    job = await _wait_done(store, created.jobId)
    assert job.status == "failed"
    assert job.attempts == 1
    assert len(runner.seen) == 1


async def test_retries_stop_at_max_attempts(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    runner = _FlakyRunner([RuntimeError("boom")] * 5)
    _patch_runner(monkeypatch, runner)
    store = _store(tmp_path, max_attempts=2)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="mock://d"))
    job = await _wait_done(store, created.jobId)
    assert job.status == "failed"
    assert job.attempts == 2
    assert "boom" in (job.error or "")
    assert len(runner.seen) == 2


async def test_retry_passes_last_checkpoint(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    store = _store(tmp_path)

    class _WritesCheckpoint(_FlakyRunner):
        def run(self, job, *, work_dir):
            if not self.seen:
                last = store.checkpoint_path(job["jobId"])
                last.parent.mkdir(parents=True, exist_ok=True)
                last.write_bytes(b"ckpt")
            return super().run(job, work_dir=work_dir)

    runner = _WritesCheckpoint([RuntimeError("driver reset")])
    _patch_runner(monkeypatch, runner)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="mock://d"))
    job = await _wait_done(store, created.jobId)
    assert job.status == "completed"
    assert runner.seen[0].get("resumeFrom") is None
    assert runner.seen[1]["resumeFrom"] == str(store.checkpoint_path(created.jobId))
    assert job.resumedFrom == str(store.checkpoint_path(created.jobId))


async def test_cancel_stops_retries(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    _patch_runner(monkeypatch, _FlakyRunner([RuntimeError("boom")] * 5))
    store = _store(tmp_path, retry_backoff_seconds=0.5)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="mock://d"))
    for _ in range(100):
        job = store.get_job(created.jobId)
        if job and any("retry" in line for line in job.logs):
            break
        await asyncio.sleep(0.01)
    store.cancel_job(created.jobId)
    await asyncio.sleep(0.7)
    job = store.get_job(created.jobId)
    assert job is not None and job.status == "cancelled"
    assert job.attempts == 1


# --- manual resume ----------------------------------------------------------


async def test_manual_resume_requeues_failed_job(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    runner = _FlakyRunner([RuntimeError("boom")])
    _patch_runner(monkeypatch, runner)
    store = _store(tmp_path, max_attempts=1)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="mock://d"))
    failed = await _wait_done(store, created.jobId)
    assert failed.status == "failed"
    resumed = store.resume_job(created.jobId)
    assert resumed is not None and resumed.status == "queued"
    job = await _wait_done(store, created.jobId)
    assert job.status == "completed"
    assert job.attempts == 2
    assert job.error is None


async def test_manual_resume_refuses_active_or_completed(tmp_path, monkeypatch):
    from app.schemas.registry import TrainJobCreateRequest

    _patch_runner(monkeypatch, _FlakyRunner([]))
    store = _store(tmp_path)
    created = store.create_job(TrainJobCreateRequest(modelKey="m", datasetUri="mock://d"))
    await _wait_done(store, created.jobId)
    with pytest.raises(ValueError):
        store.resume_job(created.jobId)
    assert store.resume_job("missing") is None


def test_resume_route(client, auth_headers):
    missing = client.post("/v1/train/jobs/nope/resume", headers=auth_headers)
    assert missing.status_code == 404
    created = client.post(
        "/v1/train/jobs", headers=auth_headers, json={"modelKey": "m", "datasetUri": "mock://d"}
    ).json()
    for _ in range(100):
        body = client.get(f"/v1/train/jobs/{created['jobId']}", headers=auth_headers).json()
        if body["status"] == "completed":
            break
        asyncio.run(asyncio.sleep(0.02))
    assert body["attempts"] == 1
    refused = client.post(f"/v1/train/jobs/{created['jobId']}/resume", headers=auth_headers)
    assert refused.status_code == 400
    cancelled = client.post(
        "/v1/train/jobs", headers=auth_headers, json={"modelKey": "m", "datasetUri": "mock://d"}
    ).json()
    client.post(f"/v1/train/jobs/{cancelled['jobId']}/cancel", headers=auth_headers)
    again = client.post(f"/v1/train/jobs/{cancelled['jobId']}/resume", headers=auth_headers)
    assert again.status_code == 200, again.text
    assert again.json()["status"] == "queued"
    assert again.json()["attempts"] == 2


# --- ultralytics runner resume ----------------------------------------------


def test_ultralytics_runner_resumes_from_checkpoint(tmp_path, monkeypatch):
    calls: list[tuple[str, dict[str, Any]]] = []

    class _FakeYOLO:
        def __init__(self, weights: str) -> None:
            self.weights = weights

        def train(self, **kwargs: Any):
            calls.append((self.weights, kwargs))
            return types.SimpleNamespace(save_dir=None)

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=_FakeYOLO))
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("train: images\nval: images\nnames: [a]\n", encoding="utf-8")
    last = tmp_path / "last.pt"
    last.write_bytes(b"ckpt")
    runner = UltralyticsTrainRunner(device="0")

    fresh = runner.run({"jobId": "j", "datasetUri": str(data_yaml)}, work_dir=tmp_path / "w")
    assert calls[0][0] == "yolov8n.pt"
    assert "resume" not in calls[0][1]
    assert "resumedFrom" not in fresh

    resumed = runner.run(
        {"jobId": "j", "datasetUri": str(data_yaml), "resumeFrom": str(last)}, work_dir=tmp_path / "w"
    )
    assert calls[1][0] == str(last)
    assert calls[1][1]["resume"] is True
    assert resumed["resumedFrom"] == str(last)


def test_ultralytics_runner_ignores_missing_checkpoint(tmp_path, monkeypatch):
    calls: list[str] = []

    class _FakeYOLO:
        def __init__(self, weights: str) -> None:
            calls.append(weights)

        def train(self, **kwargs: Any):
            return types.SimpleNamespace(save_dir=None)

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=_FakeYOLO))
    data_yaml = tmp_path / "data.yaml"
    data_yaml.write_text("train: images\nval: images\nnames: [a]\n", encoding="utf-8")
    runner = UltralyticsTrainRunner(device="0")
    runner.run(
        {"jobId": "j", "datasetUri": str(data_yaml), "resumeFrom": str(tmp_path / "gone.pt")},
        work_dir=tmp_path / "w",
    )
    assert calls == ["yolov8n.pt"]
