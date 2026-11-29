"""Executors for queued work.

Train can hand off to the registry process. Video and batch OCR have no engine
in core: the worker records status and returns. ``set_executor_override`` is the
test seam. There is no OCR, video, Triton, or vLLM client here.
"""

from __future__ import annotations

import asyncio
import time
from typing import Protocol

from app.core.http_client import get_http_client
from app.core.settings import Settings
from app.jobs.models import Execution, Job

_STUB_MESSAGE = {
    "video": "Tracked only. No video engine is registered in core.",
    "ocr": "Tracked only. No OCR engine is registered in core.",
    "train": "Tracked only. Registry handoff is off (JOB_TRAIN_EXECUTOR=stub).",
}
_REGISTRY_TERMINAL = frozenset({"completed", "failed", "cancelled"})


class JobExecutor(Protocol):
    async def run(self, job: Job) -> Execution: ...

    async def refresh(self, job: Job) -> Execution | None: ...


_override: JobExecutor | None = None


def set_executor_override(executor: JobExecutor | None) -> None:
    global _override
    _override = executor


def build_executor(settings: Settings) -> JobExecutor:
    if _override is not None:
        return _override
    return DefaultExecutor(settings)


class DefaultExecutor:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._mode = (settings.job_train_executor or "registry").strip().lower()
        self._poll_seconds = max(0.0, settings.job_train_poll_seconds)

    async def run(self, job: Job) -> Execution:
        if job.type == "train" and self._mode == "registry":
            return await self._forward_train(job)
        return Execution(
            status="succeeded",
            result={
                "executor": "stub",
                "engine": None,
                "type": job.type,
                "project_id": job.project_id,
                "message": _STUB_MESSAGE.get(job.type, "Tracked only."),
            },
        )

    async def refresh(self, job: Job) -> Execution | None:
        if self._mode != "registry" or job.type != "train" or job.status != "running":
            return None
        upstream_id = str((job.result or {}).get("upstream_job_id") or "")
        if not upstream_id:
            return None
        payload = await self._get_upstream(upstream_id, job.project_id)
        return _from_upstream(payload, job.project_id)

    async def _forward_train(self, job: Job) -> Execution:
        client = get_http_client()
        base = self._settings.registry_url.rstrip("/")
        headers = _registry_headers(self._settings, job.project_id)
        response = await client.post(f"{base}/v1/train/jobs", json=job.payload or {}, headers=headers)
        if response.status_code >= 400:
            detail = (response.text or "")[:300]
            raise RuntimeError(f"registry rejected train job: {response.status_code} {detail}")
        payload = response.json()
        deadline = time.monotonic() + self._poll_seconds
        while str(payload.get("status") or "") not in _REGISTRY_TERMINAL and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
            upstream_id = str(payload.get("jobId") or "")
            if not upstream_id:
                break
            payload = await self._get_upstream(upstream_id, job.project_id)
        return _from_upstream(payload, job.project_id)

    async def _get_upstream(self, job_id: str, project_id: str) -> dict:
        client = get_http_client()
        base = self._settings.registry_url.rstrip("/")
        headers = _registry_headers(self._settings, project_id)
        response = await client.get(f"{base}/v1/train/jobs/{job_id}", headers=headers)
        if response.status_code >= 400:
            detail = (response.text or "")[:300]
            raise RuntimeError(f"registry job poll failed: {response.status_code} {detail}")
        body = response.json()
        if not isinstance(body, dict):
            raise RuntimeError("registry job poll returned a non-object")
        return body


def _registry_headers(settings: Settings, project_id: str) -> dict[str, str]:
    return {
        "X-API-Key": settings.outbound_key(),
        "X-Project-Id": project_id,
    }


def _from_upstream(payload: dict, project_id: str) -> Execution:
    status = str(payload.get("status") or "")
    result = {
        "executor": "registry",
        "engine": "registry",
        "upstream_job_id": payload.get("jobId"),
        "upstream_status": status,
        "project_id": project_id,
    }
    if status == "completed":
        return Execution("succeeded", result, None)
    if status == "failed":
        return Execution("failed", result, str(payload.get("error") or "registry train failed"))
    if status == "cancelled":
        return Execution("cancelled", result, None)
    return Execution("running", result, None)
