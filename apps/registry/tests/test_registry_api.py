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
    assert len(body["versions"]) == 2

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
