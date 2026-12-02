"""clients/python job methods against the real BFF app (sync) and a recorded transport (async)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.jobs.executor import set_executor_override
from app.jobs.models import Execution, Job
from app.main import app

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "clients" / "python"))
from ai_core_client import AiCoreClient, AsyncAiCoreClient  # noqa: E402


class AlwaysDown:
    def __init__(self) -> None:
        self.calls = 0
        self.fail = True

    async def run(self, job: Job) -> Execution:
        self.calls += 1
        if self.fail:
            raise RuntimeError("upstream unreachable")
        return Execution(status="succeeded", result={"executor": "test"})

    async def refresh(self, job: Job) -> Execution | None:
        return None


@pytest.fixture()
def bff(monkeypatch):
    for key, value in {
        "CORE_API_KEYS": "test-mgmt-key",
        "OPS_STORE_BACKEND": "memory",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "PROJECT_API_KEYS": "",
        "JOB_MAX_ATTEMPTS": "2",
        "JOB_RETRY_BASE_SECONDS": "0.02",
    }.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    executor = AlwaysDown()
    set_executor_override(executor)
    with TestClient(app, headers={"X-API-Key": "test-mgmt-key"}) as http:
        client = AiCoreClient("http://testserver", "test-mgmt-key")
        client._client.close()
        client._client = http  # TestClient is an httpx.Client bound to the app
        yield client, executor
    set_executor_override(None)
    get_settings.cache_clear()


def test_sync_client_idempotency_dead_letter_and_retry(bff):
    client, executor = bff
    job = client.create_core_job("video", {"n": 1}, idempotency_key="order-7")
    assert job["status"] == "queued" and job["idempotency_key"] == "order-7"
    again = client.create_core_job("video", {"n": 1}, idempotency_key="order-7")
    assert again["job_id"] == job["job_id"]
    # The TestClient raises its own HTTPStatusError class (httpx2); a real client raises httpx's.
    with pytest.raises(Exception, match="409") as conflict:
        client.create_core_job("video", {"n": 2}, idempotency_key="order-7")
    assert conflict.value.response.status_code == 409

    done = client.wait_core_job(job["job_id"], timeout=10, interval=0.05)
    assert done["status"] == "failed" and done["dead_letter"] is True and done["attempts"] == 2
    listed = client.list_dead_letter_jobs("service")
    assert [row["job_id"] for row in listed["jobs"]] == [job["job_id"]]

    executor.fail = False
    assert client.retry_core_job(job["job_id"])["status"] == "queued"
    assert client.wait_core_job(job["job_id"], timeout=10, interval=0.05)["status"] == "succeeded"
    assert client.list_dead_letter_jobs()["jobs"] == []


def test_wait_times_out_with_the_last_state(bff):
    client, _executor = bff
    client.get_core_job = lambda job_id: {"job_id": job_id, "status": "running"}
    with pytest.raises(TimeoutError, match="still running"):
        client.wait_core_job("x", timeout=0.1, interval=0.02)


def test_async_client_sends_the_same_requests():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.path.endswith("/dead-letter"):
            return httpx.Response(200, json={"project_id": None, "count": 0, "jobs": []})
        return httpx.Response(202, json={"job_id": "j1", "status": "queued"})

    async def scenario() -> None:
        client = AsyncAiCoreClient("http://gw", "k", mgmt_base_url="http://bff:8093")
        await client._client.aclose()
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler), headers={"X-API-Key": "k"})
        await client.create_core_job(
            "ocr", {"text": "x"}, webhook_url="https://hooks.example.com/a", idempotency_key="k1"
        )
        await client.create_core_job("video")
        await client.retry_core_job("j1")
        await client.list_dead_letter_jobs("alpha", limit=5)
        await client.aclose()

    asyncio.run(scenario())
    first, second, retry, dead = seen
    assert str(first.url) == "http://bff:8093/v1/core/jobs"
    assert first.headers["Idempotency-Key"] == "k1" and first.headers["X-API-Key"] == "k"
    assert json.loads(first.content) == {
        "type": "ocr",
        "payload": {"text": "x"},
        "webhook_url": "https://hooks.example.com/a",
    }
    assert "Idempotency-Key" not in second.headers
    assert json.loads(second.content) == {"type": "video", "payload": {}}
    assert retry.method == "POST" and retry.url.path == "/v1/core/jobs/j1/retry"
    assert dead.url.path == "/v1/mgmt/jobs/dead-letter"
    assert dict(dead.url.params) == {"limit": "5", "project_id": "alpha"}
