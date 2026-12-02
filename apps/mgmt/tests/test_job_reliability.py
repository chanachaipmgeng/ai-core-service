"""Retry with backoff, dead letter, retry endpoint, and Idempotency-Key.

Runs on the in-process queue and the Postgres queue (skips without Postgres). The Redis queue
is exercised against a real redis-server when the server binary and the redis package exist.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.jobs.executor import set_executor_override
from app.jobs.models import Execution, Job, PermanentJobError, retry_delay_seconds, utcnow
from app.main import app

ALPHA = {"X-API-Key": "alpha-secret"}
BETA = {"X-API-Key": "beta-secret"}
SERVICE = {"X-API-Key": "test-mgmt-key"}
_PG_URL = "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core"


class FlakyExecutor:
    """Raises ``failures`` times (or always), then succeeds."""

    def __init__(self, failures: int | None, error: Exception | None = None) -> None:
        self.failures = failures
        self.error = error or RuntimeError("upstream unreachable")
        self.calls = 0

    async def run(self, job: Job) -> Execution:
        self.calls += 1
        if self.failures is None or self.calls <= self.failures:
            raise self.error
        return Execution(status="succeeded", result={"executor": "test", "calls": self.calls})

    async def refresh(self, job: Job) -> Execution | None:
        return None


def _keys() -> str:
    return json.dumps(
        [
            {"project_id": "alpha", "key": "alpha-secret", "rate_limit_per_min": 1000, "token_quota": 100000},
            {"project_id": "beta", "key": "beta-secret", "rate_limit_per_min": 1000, "token_quota": 100000},
        ]
    )


@pytest.fixture(params=["memory", "postgres"])
def queue_env(request) -> Iterator[dict[str, str]]:
    if request.param == "memory":
        yield {"OPS_STORE_BACKEND": "memory"}
        return
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or _PG_URL).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3, autocommit=True)
    except Exception as exc:
        pytest.skip(f"Postgres is not reachable ({type(exc).__name__})")
    schema = "jobs_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    joiner = "&" if "?" in base else "?"
    try:
        yield {"OPS_STORE_BACKEND": "postgres", "OPS_DATABASE_URL": f"{base}{joiner}options=-csearch_path%3D{schema}"}
    finally:
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()


@contextmanager
def client_with(monkeypatch, env: dict[str, str], executor) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "PROJECT_API_KEYS": _keys(),
        "JOB_MAX_ATTEMPTS": "3",
        "JOB_RETRY_BASE_SECONDS": "0.02",
        "JOB_RETRY_MAX_SECONDS": "0.1",
        **env,
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    set_executor_override(executor)
    try:
        with TestClient(app) as client:
            yield client
    finally:
        set_executor_override(None)
        get_settings.cache_clear()


def _wait(client: TestClient, job_id: str, headers=ALPHA, timeout: float = 5.0) -> dict:
    deadline = time.monotonic() + timeout
    last: dict = {}
    while time.monotonic() < deadline:
        last = client.get(f"/v1/core/jobs/{job_id}", headers=headers).json()
        if last["status"] in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.02)
    raise AssertionError(f"job did not finish: {last}")


def test_backoff_doubles_and_caps():
    assert [retry_delay_seconds(n, 2.0, 10.0) for n in (1, 2, 3, 4, 5)] == [2.0, 4.0, 8.0, 10.0, 10.0]


def test_transient_failure_is_retried_until_it_succeeds(monkeypatch, queue_env):
    executor = FlakyExecutor(failures=2)
    with client_with(monkeypatch, queue_env, executor) as client:
        created = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "video"})
        assert created.status_code == 202, created.text
        assert created.json()["max_attempts"] == 3
        done = _wait(client, created.json()["job_id"])
    assert done["status"] == "succeeded"
    assert done["attempts"] == 3
    assert done["dead_letter"] is False
    assert executor.calls == 3


def test_exhausted_retries_dead_letter_then_retry_endpoint(monkeypatch, queue_env):
    executor = FlakyExecutor(failures=None)
    hooks: list[str] = []

    async def fake_hook(job: Job, timeout: float = 3.0) -> None:
        hooks.append(job.status)

    with patch("app.jobs.worker.deliver_webhook", fake_hook):
        with client_with(monkeypatch, queue_env, executor) as client:
            created = client.post(
                "/v1/core/jobs",
                headers=ALPHA,
                json={"type": "video", "webhook_url": "https://hooks.example.com/j"},
            )
            job_id = created.json()["job_id"]
            done = _wait(client, job_id)
            assert done["status"] == "failed"
            assert done["dead_letter"] is True
            assert done["attempts"] == 3
            assert "upstream unreachable" in done["error"]
            # The webhook fires once, on the final failure, not on each retry.
            assert hooks == ["failed"]

            # /metrics reads the same backend (memory dict or the Postgres jobs table).
            metrics = client.get("/metrics").text
            assert 'ai_core_jobs{service="mgmt",state="dead_letter"} 1' in metrics
            assert 'ai_core_jobs_stats_up{service="mgmt"} 1' in metrics
            listed = client.get("/v1/mgmt/jobs/dead-letter", headers=SERVICE)
            assert listed.status_code == 200, listed.text
            assert [row["job_id"] for row in listed.json()["jobs"]] == [job_id]
            assert client.get("/v1/mgmt/jobs/dead-letter", headers=SERVICE, params={"project_id": "beta"}).json()[
                "jobs"
            ] == []
            assert client.get("/v1/mgmt/jobs/dead-letter", headers=ALPHA).status_code == 401

            # Another project cannot retry it; the owner can, with a fresh attempt budget.
            assert client.post(f"/v1/core/jobs/{job_id}/retry", headers=BETA).status_code == 404
            executor.failures = 0
            retried = client.post(f"/v1/core/jobs/{job_id}/retry", headers=ALPHA)
            assert retried.status_code == 202, retried.text
            assert retried.json()["status"] == "queued"
            again = _wait(client, job_id)
            assert again["status"] == "succeeded"
            assert again["dead_letter"] is False
            assert again["attempts"] == 1
            assert client.get("/v1/mgmt/jobs/dead-letter", headers=SERVICE).json()["jobs"] == []
            assert client.post(f"/v1/core/jobs/{job_id}/retry", headers=ALPHA).status_code == 409


def test_permanent_error_is_not_retried(monkeypatch, queue_env):
    executor = FlakyExecutor(failures=None, error=PermanentJobError("registry rejected train job: 400"))
    with client_with(monkeypatch, queue_env, executor) as client:
        created = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "video"})
        done = _wait(client, created.json()["job_id"])
    assert done["status"] == "failed"
    assert done["attempts"] == 1
    assert done["dead_letter"] is False
    assert executor.calls == 1


def test_idempotency_key_replays_and_conflicts(monkeypatch, queue_env):
    executor = FlakyExecutor(failures=0)
    with client_with(monkeypatch, queue_env, executor) as client:
        headers = {**ALPHA, "Idempotency-Key": "order-42"}
        first = client.post("/v1/core/jobs", headers=headers, json={"type": "video", "payload": {"n": 1}})
        assert first.status_code == 202, first.text
        assert first.json()["idempotency_key"] == "order-42"
        second = client.post("/v1/core/jobs", headers=headers, json={"type": "video", "payload": {"n": 1}})
        assert second.status_code == 200, second.text
        assert second.headers["Idempotent-Replayed"] == "true"
        assert second.json()["job_id"] == first.json()["job_id"]

        changed = client.post("/v1/core/jobs", headers=headers, json={"type": "video", "payload": {"n": 2}})
        assert changed.status_code == 409
        assert changed.json()["detail"]["error"]["code"] == "idempotency_conflict"

        other_project = client.post(
            "/v1/core/jobs",
            headers={**BETA, "Idempotency-Key": "order-42"},
            json={"type": "video", "payload": {"n": 1}},
        )
        assert other_project.status_code == 202
        assert other_project.json()["job_id"] != first.json()["job_id"]

        bad = client.post("/v1/core/jobs", headers={**ALPHA, "Idempotency-Key": "has space"}, json={"type": "video"})
        assert bad.status_code == 400
        _wait(client, first.json()["job_id"])
    assert executor.calls == 2  # alpha once, beta once; the replay did not run anything


def test_request_hash_is_never_returned(monkeypatch):
    with client_with(monkeypatch, {"OPS_STORE_BACKEND": "memory"}, FlakyExecutor(failures=0)) as client:
        created = client.post(
            "/v1/core/jobs", headers={**ALPHA, "Idempotency-Key": "k1"}, json={"type": "video"}
        )
        assert "request_hash" not in created.json()
        assert "request_hash" not in client.get(f"/v1/core/jobs/{created.json()['job_id']}", headers=ALPHA).json()


# --- Redis queue against a real server ---------------------------------------------------


@pytest.fixture()
def redis_url() -> Iterator[str]:
    pytest.importorskip("redis")
    binary = shutil.which("redis-server")
    if binary is None and not os.environ.get("REDIS_TEST_URL"):
        pytest.skip("redis-server is not installed and REDIS_TEST_URL is not set")
    if os.environ.get("REDIS_TEST_URL"):
        yield os.environ["REDIS_TEST_URL"]
        return
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [binary, "--port", str(port), "--save", "", "--appendonly", "no"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def _job(**extra) -> Job:
    now = utcnow()
    values = dict(
        job_id=str(uuid.uuid4()),
        project_id="alpha",
        type="video",
        status="queued",
        payload={},
        webhook_url=None,
        result=None,
        error=None,
        created_at=now,
        updated_at=now,
    )
    values.update(extra)
    return Job(**values)


def test_redis_queue_retry_dead_letter_and_idempotency(redis_url):
    from app.jobs.queue import DuplicateIdempotencyKey
    from app.jobs.redis_queue import RedisJobQueue

    async def scenario() -> None:
        queue = RedisJobQueue(redis_url)
        client = await queue._redis()
        await client.flushdb()

        first = _job(idempotency_key="k1", request_hash="h1")
        assert await queue.enqueue(first)
        with pytest.raises(DuplicateIdempotencyKey):
            await queue.enqueue(_job(idempotency_key="k1", request_hash="h1"))
        found = await queue.find_idempotent("alpha", "k1")
        assert found is not None and found.job_id == first.job_id and found.request_hash == "h1"
        assert await queue.find_idempotent("beta", "k1") is None

        claimed = await queue.claim_next()
        assert claimed is not None and claimed.job_id == first.job_id

        # A retry waits in the delayed set and is not claimable before it is due.
        claimed.status = "queued"
        claimed.attempts = 1
        await queue.requeue(claimed, 0.5)
        assert await queue.claim_next() is None
        await asyncio.sleep(0.6)
        due = await queue.claim_next()
        assert due is not None and due.job_id == first.job_id and due.attempts == 1

        due.status = "failed"
        due.dead_letter = True
        await queue.save(due)
        dead = await queue.list_dead_letter(None, 10)
        assert [job.job_id for job in dead] == [first.job_id]
        assert await queue.list_dead_letter("beta", 10) == []
        assert await queue.count_active("alpha") == 0

        due.dead_letter = False
        await queue.save(due)
        assert await queue.list_dead_letter(None, 10) == []
        assert await queue.stats() == {"queued": 0, "delayed": 0, "running": 0, "dead_letter": 0}
        await queue.enqueue(_job())
        later = _job()
        await queue.enqueue(later)
        claimed = await queue.claim_next()
        await queue.requeue(claimed, 30)
        assert await queue.stats() == {"queued": 1, "delayed": 1, "running": 0, "dead_letter": 0}
        await client.aclose()

    asyncio.run(scenario())


# --- a worker that dies mid-job (Redis queue) ---------------------------------------------


class CountingExecutor:
    def __init__(self, seconds: float = 0.0) -> None:
        self.seconds = seconds
        self.calls = 0

    async def run(self, job: Job) -> Execution:
        self.calls += 1
        await asyncio.sleep(self.seconds)
        return Execution(status="succeeded", result={"executor": "test"})

    async def refresh(self, job: Job) -> Execution | None:
        return None


def _lease_queue(monkeypatch, url: str, lease: float):
    from app.jobs.redis_queue import RedisJobQueue

    monkeypatch.setenv("JOB_RUN_LEASE_SECONDS", str(lease))
    get_settings.cache_clear()
    queue = RedisJobQueue(url)
    get_settings.cache_clear()
    return queue


async def _run_until(queue, executor, job_id: str, timeout: float = 8.0) -> Job:
    from app.jobs.worker import run_worker

    stop = asyncio.Event()
    task = asyncio.create_task(run_worker(queue, executor, stop))
    try:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            job = await queue.get(job_id)
            if job and job.status in {"succeeded", "failed"}:
                return job
            await asyncio.sleep(0.05)
        raise AssertionError(f"job did not finish: {await queue.get(job_id)}")
    finally:
        stop.set()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def test_job_of_a_dead_worker_is_reclaimed_and_finished(monkeypatch, redis_url):
    async def scenario() -> None:
        dead = _lease_queue(monkeypatch, redis_url, 0.5)
        await (await dead._redis()).flushdb()
        job = _job(max_attempts=3)
        await dead.enqueue(job)
        claimed = await dead.claim_next()
        # The worker marks it running and then dies: no finish, no lease renewal.
        claimed.status, claimed.attempts, claimed.worker_active = "running", 1, True
        await dead.save(claimed)

        alive = _lease_queue(monkeypatch, redis_url, 0.5)
        executor = CountingExecutor()
        done = await _run_until(alive, executor, job.job_id)
        assert done.status == "succeeded"
        assert done.attempts == 2  # the lost run counts
        assert executor.calls == 1
        assert await alive.count_active("alpha") == 0
        assert await (await alive._redis()).zcard("ai-core:jobs:running") == 0

    asyncio.run(scenario())


def test_a_live_worker_keeps_its_lease_on_a_slow_job(monkeypatch, redis_url):
    async def scenario() -> None:
        queue = _lease_queue(monkeypatch, redis_url, 0.6)
        await (await queue._redis()).flushdb()
        job = _job(max_attempts=3)
        await queue.enqueue(job)
        executor = CountingExecutor(seconds=1.5)  # longer than the lease; the heartbeat renews it
        done = await _run_until(queue, executor, job.job_id)
        assert done.status == "succeeded"
        assert executor.calls == 1 and done.attempts == 1

    asyncio.run(scenario())


def test_crashes_that_use_up_the_attempts_end_in_dead_letter(monkeypatch, redis_url):
    async def scenario() -> None:
        dead = _lease_queue(monkeypatch, redis_url, 0.3)
        await (await dead._redis()).flushdb()
        job = _job(max_attempts=1)
        await dead.enqueue(job)
        claimed = await dead.claim_next()
        claimed.status, claimed.attempts = "running", 1
        await dead.save(claimed)

        executor = CountingExecutor()
        done = await _run_until(_lease_queue(monkeypatch, redis_url, 0.3), executor, job.job_id)
        assert done.status == "failed" and done.dead_letter is True
        assert "worker stopped" in done.error
        assert executor.calls == 0

    asyncio.run(scenario())
