"""Projects, hashed keys, usage, audit, and the GPU report the console reads."""

from __future__ import annotations

import json
from contextlib import contextmanager
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}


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
        "OPS_STORE_BACKEND": "memory",
        "PROJECT_API_KEYS": "",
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


def _create(client: TestClient, project_id: str = "acme", **extra) -> dict:
    body = {"projectId": project_id, "name": "Acme", "rateLimitPerMin": 100, "tokenQuota": 1000}
    body.update(extra)
    response = client.post("/v1/mgmt/projects", headers=SERVICE, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _issue(client: TestClient, project_id: str = "acme", scopes: list[str] | None = None) -> dict:
    response = client.post(
        f"/v1/mgmt/projects/{project_id}/keys",
        headers=SERVICE,
        json={"name": "lab", "scopes": scopes or ["gateway", "face", "vision", "registry"]},
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_issue_shows_raw_key_once_and_stores_hash_only(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        created = _create(client)
        assert created["source"] == "store"
        assert "key" not in created
        issued = _issue(client)
        secret = issued["key"]
        assert issued["shownOnce"] is True
        assert secret.startswith("ak_")
        assert issued["keyHash"]
        assert secret not in issued["keyHash"]
        listed = client.get("/v1/mgmt/projects/acme/keys", headers=SERVICE)
        assert listed.status_code == 200
        blob = listed.text
        assert secret not in blob
        row = next(item for item in listed.json()["items"] if item["keyId"] == issued["keyId"])
        assert row["keyHash"] == issued["keyHash"]
        assert row["prefix"] == secret[:8]
        assert "key" not in row
        store = client.app.state.ops
        assert store.contains_secret(secret) is False


def test_revoked_key_cannot_call_core(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client)
        issued = _issue(client)
        headers = {"X-API-Key": issued["key"]}
        ok = client.post("/v1/core/jobs", headers=headers, json={"type": "video"})
        assert ok.status_code == 202, ok.text
        revoked = client.post(
            f"/v1/mgmt/projects/acme/keys/{issued['keyId']}/revoke",
            headers=SERVICE,
        )
        assert revoked.status_code == 200
        assert revoked.json()["revokedAt"]
        denied = client.post("/v1/core/jobs", headers=headers, json={"type": "video"})
        assert denied.status_code == 401
        again = client.get("/v1/mgmt/projects/acme/keys", headers=SERVICE)
        assert issued["key"] not in again.text


def test_scopes_block_other_services_and_train(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client)
        issued = _issue(client, scopes=["face"])
        headers = {"X-API-Key": issued["key"]}
        blocked = client.post(
            "/v1/core/gateway/v1/llm/generate",
            headers=headers,
            json={"messages": [{"role": "user", "content": "hi"}]},
        )
        assert blocked.status_code == 403
        assert _code(blocked) == "forbidden"
        train = client.post("/v1/core/jobs", headers=headers, json={"type": "train"})
        assert train.status_code == 403
        video = client.post("/v1/core/jobs", headers=headers, json={"type": "video"})
        assert video.status_code == 202, video.text


def test_project_limits_feed_the_existing_limiter(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client, rateLimitPerMin=10, tokenQuota=2)
        issued = _issue(client)
        headers = {"X-API-Key": issued["key"]}
        first = client.post("/v1/core/jobs", headers=headers, json={"type": "video"})
        second = client.post("/v1/core/jobs", headers=headers, json={"type": "video"})
        third = client.post("/v1/core/jobs", headers=headers, json={"type": "ocr"})
        assert first.status_code == 202
        assert second.status_code == 202
        assert third.status_code == 429
        assert _code(third) == "quota_exceeded"
        patched = client.patch(
            "/v1/mgmt/projects/acme",
            headers=SERVICE,
            json={"tokenQuota": 1, "rateLimitPerMin": 1},
        )
        assert patched.status_code == 200
        assert patched.json()["tokenQuota"] == 1


def test_audit_filters_by_project_and_keeps_input_output(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client, "acme")
        _create(client, "beta", name="Beta")
        alpha = _issue(client, "acme")
        beta = _issue(client, "beta", scopes=["registry"])
        sent = {"type": "video", "payload": {"url": "https://example.test/clip"}}
        created = client.post("/v1/core/jobs", headers={"X-API-Key": alpha["key"]}, json=sent)
        assert created.status_code == 202, created.text
        other = client.post(
            "/v1/core/jobs",
            headers={"X-API-Key": beta["key"]},
            json={"type": "train", "payload": {"modelKey": "m"}},
        )
        assert other.status_code == 202, other.text
        denied = client.post(
            "/v1/core/gateway/v1/llm/generate",
            headers={"X-API-Key": beta["key"]},
            json={"messages": [{"role": "user", "content": "nope"}]},
        )
        assert denied.status_code == 403
        acme = client.get("/v1/mgmt/audit", headers=SERVICE, params={"project_id": "acme"})
        beta_rows = client.get("/v1/mgmt/audit", headers=SERVICE, params={"project_id": "beta"})
        assert acme.status_code == 200
        acme_items = acme.json()["items"]
        beta_items = beta_rows.json()["items"]
        assert acme_items
        assert all(row["projectId"] == "acme" for row in acme_items)
        assert all(row["projectId"] == "beta" for row in beta_items)
        call = next(row for row in acme_items if row["status"] == 202)
        assert "example.test/clip" in call["input"]
        assert created.json()["job_id"] in call["output"]
        assert call["error"] is None
        assert call["tokens"] >= 1
        failure = next(row for row in beta_items if row["status"] == 403)
        assert failure["error"]
        assert "registry" in failure["error"] or "scoped" in failure["error"]
        assert "nope" in failure["input"]


def test_usage_counts_requests_tokens_and_latency(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client)
        issued = _issue(client)
        response = client.post(
            "/v1/core/jobs",
            headers={"X-API-Key": issued["key"]},
            json={"type": "video", "tokens": 4},
        )
        assert response.status_code == 202, response.text
        usage = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "acme"})
        assert usage.status_code == 200
        row = usage.json()["items"][0]
        assert row["projectId"] == "acme"
        assert row["requests"] >= 1
        assert row["tokens"] >= 4
        assert row["avgLatencyMs"] >= 0
        empty = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "missing"})
        assert empty.json()["items"][0]["requests"] == 0


def test_gpu_stays_unavailable_until_a_worker_reports(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        before = client.get("/v1/mgmt/gpu", headers=SERVICE)
        assert before.status_code == 200
        body = before.json()
        assert body["available"] is False
        assert "unavailable" in body["detail"].lower()
        assert body["reportPath"] == "/v1/mgmt/gpu/report"
        shape = body["reportShape"]["gpu"]
        assert "memoryUsedMb" in shape and "memoryTotalMb" in shape
        local = next(worker for worker in body["workers"] if worker["workerId"] == "local")
        assert local["gpu"] is None
        posted = client.post(
            "/v1/mgmt/gpu/report",
            headers=SERVICE,
            json={
                "workerId": "gpu-0",
                "gpu": {"name": "NVIDIA T4", "utilization": 12.5, "memoryUsedMb": 1024, "memoryTotalMb": 16384},
            },
        )
        assert posted.status_code == 200, posted.text
        after = client.get("/v1/mgmt/gpu", headers=SERVICE).json()
        assert after["available"] is True
        worker = next(item for item in after["workers"] if item["workerId"] == "gpu-0")
        assert worker["gpu"]["memoryUsedMb"] == 1024
        assert worker["gpu"]["memoryTotalMb"] == 16384


def test_fs_store_reloads_hash_without_the_raw_key(monkeypatch: pytest.MonkeyPatch, tmp_path):
    directory = tmp_path / "ops"
    with mgmt_client(monkeypatch, OPS_STORE_BACKEND="fs", OPS_STORE_DIR=str(directory)) as client:
        _create(client, rateLimitPerMin=50, tokenQuota=80)
        issued = _issue(client, scopes=["vision"])
        secret = issued["key"]
    document = (directory / "ops.json").read_text(encoding="utf-8")
    assert secret not in document
    saved = json.loads(document)
    assert saved["keys"][issued["keyId"]]["keyHash"] == issued["keyHash"]
    assert "key" not in saved["keys"][issued["keyId"]]
    with mgmt_client(monkeypatch, OPS_STORE_BACKEND="fs", OPS_STORE_DIR=str(directory)) as client:
        listed = client.get("/v1/mgmt/projects", headers=SERVICE)
        assert any(item["projectId"] == "acme" and item["tokenQuota"] == 80 for item in listed.json()["items"])
        called = client.post(
            "/v1/core/jobs",
            headers={"X-API-Key": secret},
            json={"type": "video"},
        )
        assert called.status_code == 202, called.text
        vision_only = client.get("/v1/core/gateway/health", headers={"X-API-Key": secret})
        assert vision_only.status_code == 403


def test_ops_routes_require_the_service_key(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        assert client.get("/v1/mgmt/projects").status_code == 401
        _create(client)
        issued = _issue(client)
        denied = client.get("/v1/mgmt/audit", headers={"X-API-Key": issued["key"]})
        assert denied.status_code == 401


def test_env_project_is_listed_and_not_rewritten(monkeypatch: pytest.MonkeyPatch):
    raw = json.dumps(
        [{"project_id": "alpha", "key": "alpha-secret", "rate_limit_per_min": 30, "token_quota": 40}]
    )
    with mgmt_client(monkeypatch, PROJECT_API_KEYS=raw) as client:
        listed = client.get("/v1/mgmt/projects", headers=SERVICE)
        alpha = next(item for item in listed.json()["items"] if item["projectId"] == "alpha")
        assert alpha["source"] == "env"
        assert alpha["rateLimitPerMin"] == 30
        patched = client.patch("/v1/mgmt/projects/alpha", headers=SERVICE, json={"tokenQuota": 9})
        assert patched.status_code == 409
        assert _code(patched) == "env_project"
        issued = client.post(
            "/v1/mgmt/projects/alpha/keys",
            headers=SERVICE,
            json={"scopes": ["face"]},
        )
        assert issued.status_code == 409
