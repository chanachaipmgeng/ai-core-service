"""Job create/poll plus per-project rate, quota, and circuit breaker."""

from __future__ import annotations

import base64
import hashlib
import json
import time
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.controls import InMemoryControls
from app.core.keys import KeyDirectory, ProjectPolicy
from app.core.redis_controls import RedisControls
from app.core.settings import get_settings
from app.jobs.executor import set_executor_override
from app.jobs.models import Execution, Job
from app.jobs.queue import build_queue
from app.jobs.redis_queue import RedisJobQueue
from app.jobs.worker import main as worker_main
from app.main import app

ALPHA = {"X-API-Key": "alpha-secret"}
BETA = {"X-API-Key": "beta-secret"}


class BlockingExecutor:
    def __init__(self) -> None:
        import threading

        self.release = threading.Event()
        self.started = threading.Event()

    async def run(self, job: Job) -> Execution:
        import asyncio

        self.started.set()
        await asyncio.to_thread(self.release.wait, 3)
        return Execution(
            status="succeeded",
            result={
                "executor": "stub",
                "engine": None,
                "type": job.type,
                "project_id": job.project_id,
                "message": "Tracked only.",
            },
        )

    async def refresh(self, job: Job) -> None:
        return None


def _keys(
    alpha_rate: int = 1000,
    alpha_quota: int = 1000,
    beta_rate: int = 1000,
    beta_quota: int = 1000,
) -> str:
    return json.dumps(
        [
            {
                "project_id": "alpha",
                "key": "alpha-secret",
                "rate_limit_per_min": alpha_rate,
                "token_quota": alpha_quota,
            },
            {
                "project_id": "beta",
                "key": "beta-secret",
                "rate_limit_per_min": beta_rate,
                "token_quota": beta_quota,
            },
        ]
    )


@contextmanager
def mgmt_client(monkeypatch: pytest.MonkeyPatch, **env: str) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_TRAIN_EXECUTOR": "stub",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "PROJECT_API_KEYS": _keys(),
    }
    values.update(env)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    with TestClient(app) as client:
        yield client


def _code(response) -> str:
    body = response.json()
    detail = body.get("detail", body)
    error = detail.get("error", detail)
    return error["code"]


def _poll(client: TestClient, job_id: str, headers: dict[str, str]) -> dict:
    deadline = time.monotonic() + 3
    last = None
    while time.monotonic() < deadline:
        response = client.get(f"/v1/core/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.02)
    raise AssertionError(last)


@pytest.mark.parametrize("kind", ["train", "video", "ocr", "batch_ocr"])
def test_create_and_poll_job(monkeypatch: pytest.MonkeyPatch, kind: str):
    encoded = base64.b64encode(b"hello ocr").decode("ascii")
    payload: dict = {"url": "https://example.test/a"}
    if kind in {"ocr", "batch_ocr"}:
        payload = {"base64": encoded, "media_type": "text/plain", "filename": "note.txt"}
    with mgmt_client(monkeypatch) as client:
        created = client.post(
            "/v1/core/jobs",
            headers=ALPHA,
            json={"type": kind, "payload": payload},
        )
        assert created.status_code == 202, created.text
        body = created.json()
        assert body["status"] == "queued"
        assert body["project_id"] == "alpha"
        assert body["job_id"]
        finished = _poll(client, body["job_id"], ALPHA)
    expected = "ocr" if kind == "batch_ocr" else kind
    assert finished["type"] == expected
    assert finished["status"] == "succeeded"
    assert finished["result"]["project_id"] == "alpha"
    if kind in {"ocr", "batch_ocr"}:
        assert finished["result"]["executor"] == "ocr"
        assert finished["result"]["engine"] == "text"
        assert finished["result"]["live_model"] is False
        assert finished["result"]["pixel_ocr"] is False
        assert "hello ocr" in finished["result"]["documents"][0]["pages"][0]["text"]
        assert finished["payload"]["base64"] == {"redacted": True, "chars": len(encoded)}
        assert encoded not in created.text
    else:
        assert finished["result"]["executor"] == "stub"
        assert finished["result"]["engine"] is None
        assert "tracked only" in finished["result"]["message"].lower()


def test_handler_returns_before_executor_finishes(monkeypatch: pytest.MonkeyPatch):
    executor = BlockingExecutor()
    set_executor_override(executor)
    with mgmt_client(monkeypatch) as client:
        try:
            started = time.perf_counter()
            created = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "video"})
            elapsed = time.perf_counter() - started
            assert created.status_code == 202
            assert created.json()["status"] == "queued"
            assert elapsed < 0.8
            assert not executor.release.is_set()
        finally:
            executor.release.set()
        finished = _poll(client, created.json()["job_id"], ALPHA)
    assert finished["status"] == "succeeded"


def test_jobs_are_isolated_by_project(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        created = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "ocr"})
        job_id = created.json()["job_id"]
        _poll(client, job_id, ALPHA)
        hidden = client.get(f"/v1/core/jobs/{job_id}", headers=BETA)
        assert hidden.status_code == 404
        assert _code(hidden) == "not_found"
        spoiled = client.post(
            "/v1/core/jobs",
            headers=ALPHA,
            json={"type": "ocr", "project_id": "beta"},
        )
        assert spoiled.status_code == 403
        assert _code(spoiled) == "project_mismatch"


def test_bearer_aliases_api_key_and_service_key_still_works(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        bearer = client.post(
            "/v1/core/jobs",
            headers={"Authorization": "Bearer alpha-secret"},
            json={"type": "video"},
        )
        assert bearer.status_code == 202
        assert bearer.json()["project_id"] == "alpha"
        # X-API-Key wins when both are present.
        both = client.post(
            "/v1/core/jobs",
            headers={"X-API-Key": "beta-secret", "Authorization": "Bearer alpha-secret"},
            json={"type": "video"},
        )
        assert both.status_code == 202
        assert both.json()["project_id"] == "beta"
        service = client.post(
            "/v1/core/jobs",
            headers={"X-API-Key": "test-mgmt-key"},
            json={"type": "ocr"},
        )
        assert service.status_code == 202
        assert service.json()["project_id"] == "service"
        missing = client.post("/v1/core/jobs", json={"type": "ocr"})
        assert missing.status_code == 401
        assert client.get("/v1/mgmt/catalog", headers=ALPHA).status_code == 401


def test_raw_keys_are_not_kept_in_the_directory(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        directory = client.app.state.keys
        blob = json.dumps(directory.public_view())
        assert "alpha-secret" not in blob
        assert "beta-secret" not in blob
        assert "test-mgmt-key" not in blob
        for digest, project_id in directory._by_hash.items():
            assert len(digest) == 64
            assert digest not in {"alpha-secret", "test-mgmt-key"}
            assert project_id in {"alpha", "beta", "service"}
        assert directory.resolve("alpha-secret")[0] == "alpha"
        assert directory.resolve("not-a-key") is None


def test_rate_limit_is_per_project(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, PROJECT_API_KEYS=_keys(alpha_rate=2, alpha_quota=100)) as client:
        for _ in range(2):
            ok = client.get("/v1/core/nope/health", headers=ALPHA)
            assert ok.status_code == 404
        blocked = client.get("/v1/core/nope/health", headers=ALPHA)
        assert blocked.status_code == 429
        assert _code(blocked) == "rate_limited"
        other = client.get("/v1/core/nope/health", headers=BETA)
        assert other.status_code == 404


def test_token_quota_is_per_project(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, PROJECT_API_KEYS=_keys(alpha_quota=2, alpha_rate=100)) as client:
        for _ in range(2):
            ok = client.get("/v1/core/nope/health", headers=ALPHA)
            assert ok.status_code == 404
        blocked = client.get("/v1/core/nope/health", headers=ALPHA)
        assert blocked.status_code == 429
        assert _code(blocked) == "quota_exceeded"
        other = client.get("/v1/core/nope/health", headers=BETA)
        assert other.status_code == 404


def test_circuit_breaker_does_not_trip_other_projects(monkeypatch: pytest.MonkeyPatch):
    calls: list[str] = []

    async def request(method, url, content=None, headers=None):
        project = (headers or {}).get("X-Project-Id")
        calls.append(project)
        response = MagicMock()
        response.status_code = 500 if project == "alpha" else 200
        response.content = b"{}"
        response.headers = {"content-type": "application/json"}
        return response

    fake = MagicMock()
    fake.request = request
    env = {
        "PROJECT_API_KEYS": _keys(),
        "BREAKER_FAILURE_THRESHOLD": "2",
        "BREAKER_MAX_INFLIGHT": "8",
    }
    with patch("app.api.v1.proxy.get_http_client", return_value=fake):
        with mgmt_client(monkeypatch, **env) as client:
            assert client.get("/v1/core/gateway/health", headers=ALPHA).status_code == 500
            assert client.get("/v1/core/gateway/health", headers=ALPHA).status_code == 500
            opened = client.get("/v1/core/gateway/health", headers=ALPHA)
            assert opened.status_code == 503
            assert _code(opened) == "circuit_open"
            other = client.get("/v1/core/gateway/health", headers=BETA)
            assert other.status_code == 200
    assert calls == ["alpha", "alpha", "beta"]


def test_one_project_cannot_fill_the_active_queue(monkeypatch: pytest.MonkeyPatch):
    executor = BlockingExecutor()
    set_executor_override(executor)
    with mgmt_client(monkeypatch, JOB_MAX_ACTIVE_PER_PROJECT="1") as client:
        try:
            first = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "train"})
            assert first.status_code == 202
            second = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "train"})
            assert second.status_code == 503
            assert _code(second) == "circuit_open"
            assert "active jobs" in second.json()["detail"]["error"]["message"]
            other = client.post("/v1/core/jobs", headers=BETA, json={"type": "video"})
            assert other.status_code == 202
            assert other.json()["project_id"] == "beta"
        finally:
            executor.release.set()


def test_webhook_runs_after_terminal_status(monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, str] = {}

    async def fake(job: Job, timeout: float = 3.0) -> None:
        seen["job_id"] = job.job_id
        seen["status"] = job.status

    with patch("app.jobs.worker.deliver_webhook", fake):
        with mgmt_client(monkeypatch) as client:
            created = client.post(
                "/v1/core/jobs",
                headers=ALPHA,
                json={"type": "ocr", "webhook_url": "https://example.test/hook"},
            )
            assert created.status_code == 202
            finished = _poll(client, created.json()["job_id"], ALPHA)
    assert finished["status"] == "succeeded"
    assert seen["job_id"] == finished["job_id"]
    assert seen["status"] == "succeeded"


def test_invalid_type_and_webhook_rejected(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        bad_type = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "gallery"})
        assert bad_type.status_code == 400
        bad_hook = client.post(
            "/v1/core/jobs",
            headers=ALPHA,
            json={"type": "ocr", "webhook_url": "ftp://example.test/hook"},
        )
        assert bad_hook.status_code == 400
        bad_cost = client.post(
            "/v1/core/jobs",
            headers={**ALPHA, "X-Token-Cost": "0"},
            json={"type": "ocr"},
        )
        assert bad_cost.status_code == 400


def test_multipart_image_ocr_does_not_invent_text(monkeypatch: pytest.MonkeyPatch):
    blob = b"\x89PNG\r\n\x1a\npage-bytes"
    with mgmt_client(monkeypatch) as client:
        created = client.post(
            "/v1/core/jobs",
            headers=ALPHA,
            data={"type": "ocr", "url": "https://example.test/page.png"},
            files={"file": ("page.png", blob, "image/png")},
        )
        assert created.status_code == 202, created.text
        finished = _poll(client, created.json()["job_id"], ALPHA)
    assert finished["result"]["executor"] == "ocr"
    assert finished["result"]["engine"] == "none"
    assert finished["result"]["pixel_ocr"] is False
    assert finished["result"]["documents"][0]["pages"] == []
    assert "no text was invented" in finished["result"]["message"].lower()
    assert "page-bytes" not in finished["result"]["message"]
    assert finished["payload"]["url"] == "https://example.test/page.png"
    assert finished["payload"]["file"]["sha256"] == hashlib.sha256(blob).hexdigest()
    assert finished["payload"]["file"]["filename"] == "page.png"
    assert base64.b64encode(blob).decode("ascii") not in created.text


def test_train_handoff_uses_registry_and_refresh(monkeypatch: pytest.MonkeyPatch):
    class Resp:
        def __init__(self, code: int, payload: dict):
            self.status_code = code
            self._payload = payload
            self.text = json.dumps(payload)
            self.content = self.text.encode()
            self.headers = {"content-type": "application/json"}

        def json(self) -> dict:
            return self._payload

    posts: list[tuple] = []
    gets: list[str] = []

    class Fake:
        async def post(self, url, json=None, headers=None):
            posts.append((url, json, headers))
            return Resp(201, {"jobId": "up-1", "status": "queued"})

        async def get(self, url, headers=None):
            gets.append(url)
            return Resp(200, {"jobId": "up-1", "status": "completed"})

    with patch("app.jobs.executor.get_http_client", return_value=Fake()):
        with mgmt_client(monkeypatch, JOB_TRAIN_EXECUTOR="registry", JOB_TRAIN_POLL_SECONDS="0") as client:
            created = client.post(
                "/v1/core/jobs",
                headers=ALPHA,
                json={"type": "train", "payload": {"modelKey": "demo", "epochs": 1}},
            )
            assert created.status_code == 202
            finished = _poll(client, created.json()["job_id"], ALPHA)
    assert finished["status"] == "succeeded"
    assert finished["result"]["executor"] == "registry"
    assert finished["result"]["engine"] == "registry"
    assert finished["result"]["upstream_job_id"] == "up-1"
    assert finished["result"]["upstream_status"] == "completed"
    assert posts and posts[0][0].endswith("/v1/train/jobs")
    assert posts[0][1]["modelKey"] == "demo"
    assert posts[0][2]["X-Project-Id"] == "alpha"
    assert posts[0][2]["X-API-Key"] == "test-mgmt-key"
    assert gets and gets[0].endswith("/v1/train/jobs/up-1")


def test_proxy_sends_project_and_service_key(monkeypatch: pytest.MonkeyPatch):
    captured: dict = {}

    async def request(method, url, content=None, headers=None):
        captured["headers"] = dict(headers or {})
        response = MagicMock()
        response.status_code = 200
        response.content = b"{}"
        response.headers = {"content-type": "application/json"}
        return response

    fake = MagicMock()
    fake.request = request
    with patch("app.api.v1.proxy.get_http_client", return_value=fake):
        with mgmt_client(monkeypatch) as client:
            response = client.get(
                "/v1/core/gateway/health",
                headers={"X-API-Key": "alpha-secret", "Authorization": "Bearer alpha-secret"},
            )
    assert response.status_code == 200
    sent = {key.lower(): value for key, value in captured["headers"].items()}
    assert sent["x-project-id"] == "alpha"
    assert sent["x-api-key"] == "test-mgmt-key"
    assert "authorization" not in sent


def test_ready_reports_memory_backends(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        body = client.get("/ready").json()
    assert body["queueBackend"] == "memory"
    assert body["controlsBackend"] == "memory"
    assert body["worker"] == "in-process"


def test_redis_swap_points_are_explicit(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis")
    monkeypatch.setenv("CONTROLS_BACKEND", "redis")
    monkeypatch.setenv("REDIS_URL", "")
    get_settings.cache_clear()
    settings = get_settings()
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        build_queue(settings)
    directory = KeyDirectory.from_settings(settings)
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        from app.core.controls import build_controls

        build_controls(settings, directory)
    monkeypatch.setenv("JOB_QUEUE_BACKEND", "memory")
    get_settings.cache_clear()
    with pytest.raises(SystemExit, match="memory queue"):
        worker_main()


def test_redis_backend_requires_package_when_url_is_set():
    directory = KeyDirectory()
    try:
        import redis.asyncio  # noqa: F401
    except ImportError:
        with pytest.raises(RuntimeError, match="redis package"):
            RedisJobQueue("redis://localhost:6379/0")
        with pytest.raises(RuntimeError, match="redis package"):
            RedisControls(
                "redis://localhost:6379/0",
                directory,
                failure_threshold=2,
                recovery_seconds=5,
                max_inflight=2,
            )
    else:
        assert RedisJobQueue("redis://localhost:6379/0")
        assert RedisControls(
            "redis://localhost:6379/0",
            directory,
            failure_threshold=2,
            recovery_seconds=5,
            max_inflight=2,
        )


async def test_inflight_and_recovery_are_per_project():
    directory = KeyDirectory()
    directory.bind("alpha-secret", ProjectPolicy("alpha", rate_limit_per_min=100, token_quota=100))
    directory.bind("beta-secret", ProjectPolicy("beta", rate_limit_per_min=100, token_quota=100))
    limited = InMemoryControls(
        directory, failure_threshold=5, recovery_seconds=30, max_inflight=1
    )
    assert (await limited.admit("alpha", 1, observe=True)).allowed
    blocked = await limited.admit("alpha", 1, observe=True)
    assert not blocked.allowed and blocked.code == "circuit_open"
    assert (await limited.admit("beta", 1, observe=True)).allowed

    now = {"t": 50.0}
    breaker = InMemoryControls(
        directory,
        failure_threshold=1,
        recovery_seconds=10,
        max_inflight=4,
        clock=lambda: now["t"],
    )
    assert (await breaker.admit("alpha", 1, observe=True)).allowed
    await breaker.finish("alpha", ok=False, observe=True)
    opened = await breaker.admit("alpha", 1, observe=True)
    assert not opened.allowed and opened.code == "circuit_open"
    assert (await breaker.admit("beta", 1, observe=True)).allowed
    now["t"] = 61
    assert (await breaker.admit("alpha", 1, observe=True)).allowed
    await breaker.finish("alpha", ok=True, observe=True)
    assert (await breaker.admit("alpha", 1, observe=True)).allowed
