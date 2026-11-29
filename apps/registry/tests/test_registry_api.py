"""Mock-backend HTTP tests for model-registry + training stub."""

from __future__ import annotations

import time


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "registry"
    assert body["backend"] == "mock"


def test_ready(client):
    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ready"] is True
    assert body["backend"] == "mock"
    assert body.get("storeOk") is True
    assert body.get("trainOk") is True


def test_ready_requires_ultralytics_engine(monkeypatch):
    monkeypatch.setenv("REGISTRY_BACKEND", "mock")
    monkeypatch.setenv("TRAIN_BACKEND", "ultralytics")
    monkeypatch.setenv("TRAIN_REQUIRE_ENGINE", "true")
    monkeypatch.setenv("CORE_API_KEYS", "test-registry-key")

    from app.core.settings import get_settings
    from app.services.registry.store import reset_store_cache
    from app.services.registry.train import reset_train_store

    get_settings.cache_clear()
    reset_store_cache()
    reset_train_store()

    import builtins

    real_import = builtins.__import__

    def _block_ultralytics(name, *args, **kwargs):  # noqa: ANN001
        if name == "ultralytics" or str(name).startswith("ultralytics."):
            raise ImportError("blocked for test")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _block_ultralytics)

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        resp = c.get("/ready")
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["ready"] is False
        assert detail["trainOk"] is False
        assert detail["trainBackend"] == "ultralytics"

    get_settings.cache_clear()
    reset_store_cache()
    reset_train_store()


def test_auth_required(client):
    resp = client.get("/v1/models")
    assert resp.status_code == 401


def test_list_seed_models(client, auth_headers):
    resp = client.get("/v1/models", headers=auth_headers)
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert any(i["modelKey"] == "yolov8n" for i in items)


def test_register_list_activate_get(client, auth_headers):
    # register via JSON
    reg = client.post(
        "/v1/models/register",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={
            "modelKey": "ppe-detect",
            "version": "0.1.0",
            "classList": ["helmet", "vest"],
            "metrics": {"mAP50": 0.61},
            "activate": True,
            "artifactBase64": "cHBlLXdlight",
        },
    )
    assert reg.status_code == 201, reg.text
    entry = reg.json()
    assert entry["modelKey"] == "ppe-detect"
    assert entry["version"] == "0.1.0"
    assert entry["isCurrent"] is True
    assert entry["stage"] == "production"
    assert entry["sha256"]

    # list includes new key
    listed = client.get("/v1/models", headers=auth_headers).json()["items"]
    assert any(i["modelKey"] == "ppe-detect" and i["currentVersion"] == "0.1.0" for i in listed)

    # register another version without activate
    reg2 = client.post(
        "/v1/models/register",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={
            "modelKey": "ppe-detect",
            "version": "0.2.0",
            "activate": False,
            "artifactBase64": "cHBlLXYy",
        },
    )
    assert reg2.status_code == 201
    assert reg2.json()["isCurrent"] is False
    assert reg2.json()["stage"] == "staging"

    # activate 0.2.0
    act = client.post(
        "/v1/models/ppe-detect/versions/0.2.0/activate",
        headers=auth_headers,
    )
    assert act.status_code == 200
    assert act.json()["isCurrent"] is True
    assert act.json()["version"] == "0.2.0"

    # get detail
    detail = client.get("/v1/models/ppe-detect", headers=auth_headers)
    assert detail.status_code == 200
    body = detail.json()
    assert body["currentVersion"] == "0.2.0"
    assert body["previousProductionVersion"] == "0.1.0"
    assert len(body["versions"]) == 2
    stages = {item["version"]: item["stage"] for item in body["versions"]}
    assert stages["0.1.0"] == "production"
    assert stages["0.2.0"] == "production"

    # download artifact
    art = client.get("/v1/models/ppe-detect/versions/0.2.0/artifact", headers=auth_headers)
    assert art.status_code == 200
    assert art.content == b"ppe-v2"
    assert "application/octet-stream" in art.headers.get("content-type", "")


def test_register_multipart(client, auth_headers):
    resp = client.post(
        "/v1/models/register",
        headers=auth_headers,
        data={
            "modelKey": "upload-model",
            "version": "1.0.0",
            "activate": "true",
            "classList": "a,b",
        },
        files={"file": ("w.bin", b"weight-bytes", "application/octet-stream")},
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["modelKey"] == "upload-model"
    assert resp.json()["fileSizeBytes"] == len(b"weight-bytes")


def test_train_job_create_poll_completed(client, auth_headers):
    create = client.post(
        "/v1/train/jobs",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"modelKey": "yolov8n", "epochs": 2, "notes": "stub"},
    )
    assert create.status_code == 201, create.text
    job = create.json()
    assert job["jobId"]
    assert job["status"] in ("queued", "running", "completed")

    job_id = job["jobId"]
    final = None
    for _ in range(40):
        got = client.get(f"/v1/train/jobs/{job_id}", headers=auth_headers)
        assert got.status_code == 200
        final = got.json()
        if final["status"] == "completed":
            break
        time.sleep(0.05)
    assert final is not None
    assert final["status"] == "completed"
    assert final["metrics"] and final["metrics"].get("stub") is True
    assert len(final["history"]) == 2
    assert final["history"][0]["epoch"] == 1
    assert "loss" in final["history"][-1]
    assert any("epoch 2/2" in line for line in final["logs"])

    listed = client.get("/v1/train/jobs", headers=auth_headers)
    assert listed.status_code == 200
    assert any(j["jobId"] == job_id for j in listed.json()["items"])


def test_train_job_cancel(client, auth_headers, monkeypatch):
    from app.core.settings import get_settings
    from app.services.registry.train import reset_train_store

    monkeypatch.setenv("TRAIN_STUB_DURATION_MS", "5000")
    get_settings.cache_clear()
    reset_train_store()

    create = client.post(
        "/v1/train/jobs",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"modelKey": "yolov8n", "notes": "cancel-me"},
    )
    assert create.status_code == 201
    job_id = create.json()["jobId"]

    cancel = client.post(f"/v1/train/jobs/{job_id}/cancel", headers=auth_headers)
    assert cancel.status_code == 200, cancel.text
    assert cancel.json()["status"] == "cancelled"

    got = client.get(f"/v1/train/jobs/{job_id}", headers=auth_headers)
    assert got.json()["status"] == "cancelled"


def test_rollback_restores_previous_production(client, auth_headers):
    for version, activate in (("1.0.0", True), ("1.1.0", True)):
        reg = client.post(
            "/v1/models/register",
            headers={**auth_headers, "Content-Type": "application/json"},
            json={
                "modelKey": "rollback-demo",
                "version": version,
                "activate": activate,
                "artifactBase64": "YWI=",
            },
        )
        assert reg.status_code == 201, reg.text

    rolled = client.post("/v1/models/rollback-demo/rollback", headers=auth_headers)
    assert rolled.status_code == 200, rolled.text
    body = rolled.json()
    assert body["version"] == "1.0.0"
    assert body["isCurrent"] is True
    assert body["rolledBackFrom"] == "1.1.0"
    assert "rolled back" in (body.get("detail") or "")

    detail = client.get("/v1/models/rollback-demo", headers=auth_headers).json()
    assert detail["currentVersion"] == "1.0.0"
    assert detail["previousProductionVersion"] == "1.1.0"

    explicit = client.post(
        "/v1/models/rollback-demo/rollback",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"version": "1.1.0"},
    )
    assert explicit.status_code == 200, explicit.text
    assert explicit.json()["version"] == "1.1.0"


def test_rollback_without_previous_is_400(client, auth_headers):
    resp = client.post("/v1/models/yolov8n/rollback", headers=auth_headers)
    assert resp.status_code == 400, resp.text


def test_ops_history_roundtrip(client, auth_headers):
    created = client.post(
        "/v1/ops/history",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={
            "lab": "gateway",
            "action": "generate",
            "ok": True,
            "summary": "hello",
            "requestPreview": "prompt",
            "responsePreview": "reply",
        },
    )
    assert created.status_code == 201, created.text
    event_id = created.json()["id"]
    listed = client.get("/v1/ops/history?lab=gateway", headers=auth_headers)
    assert listed.status_code == 200
    assert any(item["id"] == event_id for item in listed.json()["items"])
    other = client.get("/v1/ops/history?lab=face", headers=auth_headers)
    assert all(item["id"] != event_id for item in other.json()["items"])
    deleted = client.delete(f"/v1/ops/history/{event_id}", headers=auth_headers)
    assert deleted.status_code == 204
    missing = client.delete(f"/v1/ops/history/{event_id}", headers=auth_headers)
    assert missing.status_code == 404


def test_workers_gpu_unavailable_until_report(client, auth_headers):
    snap = client.get("/v1/train/workers", headers=auth_headers)
    assert snap.status_code == 200, snap.text
    body = snap.json()
    assert body["available"] is False
    local = next(worker for worker in body["workers"] if worker["workerId"] == "local")
    assert local["gpu"] is None
    assert "unavailable" in body["detail"].lower()

    reported = client.post(
        "/v1/train/workers/report",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={
            "workerId": "gpu-0",
            "status": "busy",
            "backend": "ultralytics",
            "gpu": {"name": "NVIDIA T4", "utilization": 41.5, "memoryUsedMb": 1024, "memoryTotalMb": 16384},
        },
    )
    assert reported.status_code == 200, reported.text
    again = client.get("/v1/train/workers", headers=auth_headers).json()
    assert again["available"] is True
    gpu = next(worker for worker in again["workers"] if worker["workerId"] == "gpu-0")
    assert gpu["gpu"]["name"] == "NVIDIA T4"
    assert gpu["gpu"]["utilization"] == 41.5


def test_fs_store_remembers_previous_production(tmp_path):
    from app.services.registry.store import FsRegistryStore

    store = FsRegistryStore(str(tmp_path))
    store.register(model_key="m", version="1", artifact=b"a", activate=True)
    store.register(model_key="m", version="2", artifact=b"b", activate=False)
    detail = store.get_model("m")
    assert detail is not None
    staging = next(item for item in detail.versions if item.version == "2")
    assert staging.stage == "staging"
    assert staging.isCurrent is False
    store.activate("m", "2")
    detail = store.get_model("m")
    assert detail is not None
    assert detail.currentVersion == "2"
    assert detail.previousProductionVersion == "1"
