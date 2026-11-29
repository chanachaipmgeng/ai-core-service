"""Materialize + dataset stage + metadata hardening tests."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path


def test_normalize_class_list_on_register(client, auth_headers):
    reg = client.post(
        "/v1/models/register",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={
            "modelKey": "meta-ppe",
            "version": "1.0.0",
            "classList": [" Helmet ", "helmet", "vest", ""],
            "metrics": {"mAP50": 0.7},
            "framework": "Ultralytics",
            "task": "Detect",
            "activate": True,
            "artifactBase64": "d2VpZ2h0cw==",
        },
    )
    assert reg.status_code == 201, reg.text
    body = reg.json()
    assert body["classList"] == ["Helmet", "vest"]
    assert body["framework"] == "ultralytics"
    assert body["task"] == "detect"
    assert body["metrics"]["mAP50"] == 0.7


def test_activate_materializes_into_dir(client, auth_headers, tmp_path, monkeypatch):
    monkeypatch.setenv("REGISTRY_MATERIALIZE_DIR", str(tmp_path))
    monkeypatch.setenv("REGISTRY_MATERIALIZE_ON_ACTIVATE", "true")
    monkeypatch.setenv("CORE_API_KEYS", "test-registry-key")

    from app.core.settings import get_settings
    from app.services.registry.store import reset_store_cache

    get_settings.cache_clear()
    reset_store_cache()

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        headers = {"X-API-Key": "test-registry-key"}
        reg = c.post(
            "/v1/models/register",
            headers={**headers, "Content-Type": "application/json"},
            json={
                "modelKey": "ppe-deploy",
                "version": "0.1.0",
                "classList": ["helmet", "vest"],
                "activate": False,
                "artifactBase64": "cHBlLXdlaWdodA==",
            },
        )
        assert reg.status_code == 201
        act = c.post("/v1/models/ppe-deploy/versions/0.1.0/activate", headers=headers)
        assert act.status_code == 200, act.text
        entry = act.json()
        assert entry["materializedPath"]
        weight = Path(entry["materializedPath"])
        assert weight.is_file()
        assert weight.read_bytes() == b"ppe-weight"
        meta = weight.with_suffix(".meta.json")
        # stem.meta.json lives beside stem.pt
        meta = Path(str(tmp_path) ) / "ppe-deploy.meta.json"
        assert meta.is_file()
        payload = json.loads(meta.read_text())
        assert payload["classList"] == ["helmet", "vest"]
        assert payload["modelId"] == "ppe-deploy"

        deploy = c.post(
            "/v1/models/ppe-deploy/deploy",
            headers={**headers, "Content-Type": "application/json"},
            json={"version": "0.1.0"},
        )
        assert deploy.status_code == 200, deploy.text
        assert deploy.json()["materialized"] is True

    get_settings.cache_clear()
    reset_store_cache()


def test_dataset_stage_zip(client, auth_headers, tmp_path, monkeypatch):
    monkeypatch.setenv("DATASET_STAGE_DIR", str(tmp_path / "datasets"))
    monkeypatch.setenv("REGISTRY_BACKEND", "mock")
    monkeypatch.setenv("CORE_API_KEYS", "test-registry-key")

    from app.core.settings import get_settings
    from app.services.registry.datasets import reset_dataset_stager
    from app.services.registry.store import reset_store_cache

    get_settings.cache_clear()
    reset_store_cache()
    reset_dataset_stager()

    from fastapi.testclient import TestClient

    from app.main import app

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("images/train/a.jpg", b"fake-jpg")
        zf.writestr("labels/train/a.txt", b"0 0.5 0.5 0.1 0.1")
    data = buf.getvalue()

    with TestClient(app) as c:
        headers = {"X-API-Key": "test-registry-key"}
        resp = c.post(
            "/v1/datasets/stage",
            headers=headers,
            files={"file": ("ppe.zip", data, "application/zip")},
        )
        assert resp.status_code == 201, resp.text
        body = resp.json()
        assert body["datasetId"]
        assert body["datasetUri"].startswith("mock://datasets/")
        assert body["bytes"] > 0

        # staged URI usable by train job create
        job = c.post(
            "/v1/train/jobs",
            headers={**headers, "Content-Type": "application/json"},
            json={"modelKey": "yolov8n", "datasetUri": body["datasetUri"], "epochs": 1},
        )
        assert job.status_code == 201, job.text
        assert job.json()["datasetUri"] == body["datasetUri"]

    get_settings.cache_clear()
    reset_store_cache()
    reset_dataset_stager()
