"""Mock-engine HTTP tests for vision-inference."""

from __future__ import annotations

import base64


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "vision"


def test_ready(client):
    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ready"] is True
    assert body["modelLoaded"] is True
    assert body["engine"] == "mock"


def test_auth_required(client, tiny_png):
    resp = client.post(
        "/v1/vision/detect",
        files={"file": ("t.png", tiny_png, "image/png")},
    )
    assert resp.status_code == 401


def test_models(client, auth_headers):
    resp = client.get("/v1/vision/models", headers=auth_headers)
    assert resp.status_code == 200
    body = resp.json()
    assert body["engine"] == "mock"
    assert body["defaultModelId"]
    assert isinstance(body["models"], list)
    assert any(m.get("default") for m in body["models"])


def test_detect_multipart(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/detect",
        headers=auth_headers,
        files={"file": ("t.png", tiny_png, "image/png")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["width"] > 0 and body["height"] > 0
    assert body["modelId"]
    assert isinstance(body["detections"], list)
    assert len(body["detections"]) >= 1
    det = body["detections"][0]
    assert len(det["bbox"]) == 4
    assert "confidence" in det and "label" in det and "classId" in det


def test_detect_json(client, auth_headers, tiny_png):
    b64 = base64.b64encode(tiny_png).decode()
    resp = client.post(
        "/v1/vision/detect",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"imageBase64": b64, "confidence": 0.1},
    )
    assert resp.status_code == 200
    assert len(resp.json()["detections"]) >= 1


def test_detect_class_filter(client, auth_headers, tiny_png):
    b64 = base64.b64encode(tiny_png).decode()
    # Impossible class filter → empty detections
    resp = client.post(
        "/v1/vision/detect",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"imageBase64": b64, "classes": ["___no_such_class___"]},
    )
    assert resp.status_code == 200
    assert resp.json()["detections"] == []


def test_detect_batch_multipart(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/detect/batch",
        headers=auth_headers,
        files=[
            ("files", ("a.png", tiny_png, "image/png")),
            ("files", ("b.png", tiny_png, "image/png")),
        ],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["modelId"]
    assert len(body["results"]) == 2
    assert all("detections" in r for r in body["results"])


def test_detect_batch_json(client, auth_headers, tiny_png):
    b64 = base64.b64encode(tiny_png).decode()
    resp = client.post(
        "/v1/vision/detect/batch",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"imagesBase64": [b64, b64]},
    )
    assert resp.status_code == 200
    assert len(resp.json()["results"]) == 2


def test_detect_deterministic(client, auth_headers, tiny_png):
    r1 = client.post(
        "/v1/vision/detect",
        headers=auth_headers,
        files={"file": ("t.png", tiny_png, "image/png")},
    ).json()
    r2 = client.post(
        "/v1/vision/detect",
        headers=auth_headers,
        files={"file": ("t.png", tiny_png, "image/png")},
    ).json()
    assert r1["detections"] == r2["detections"]


def test_reload_and_registry_meta(auth_headers, tiny_png, tmp_path, monkeypatch):
    import json

    monkeypatch.setenv("VISION_MODELS_DIR", str(tmp_path))
    monkeypatch.setenv("VISION_ENGINE", "mock")
    monkeypatch.setenv("CORE_API_KEYS", "test-vision-key")

    (tmp_path / "ppe-deploy.pt").write_bytes(b"fake")
    (tmp_path / "ppe-deploy.meta.json").write_text(
        json.dumps(
            {
                "modelKey": "ppe-deploy",
                "modelId": "ppe-deploy",
                "version": "0.1.0",
                "classList": ["helmet", "vest"],
                "metrics": {"mAP50": 0.55},
            }
        ),
        encoding="utf-8",
    )

    from app.core.settings import get_settings
    from app.services.vision.queue import reset_vision_queue_for_tests
    from app.services.vision.service import reset_engine_cache

    get_settings.cache_clear()
    reset_engine_cache()
    reset_vision_queue_for_tests()

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        reload = c.post("/v1/vision/reload", headers=auth_headers)
        assert reload.status_code == 200
        assert reload.json()["reloaded"] is True

        models = c.get("/v1/vision/models", headers=auth_headers).json()
        assert any(m["id"] == "ppe-deploy" and m.get("fromRegistry") for m in models["models"])

        b64 = base64.b64encode(tiny_png).decode()
        det = c.post(
            "/v1/vision/detect",
            headers={**auth_headers, "Content-Type": "application/json"},
            json={"imageBase64": b64, "modelId": "ppe-deploy", "confidence": 0.1},
        )
        assert det.status_code == 200
        body = det.json()
        assert body["modelId"] == "ppe-deploy"
        assert body["classList"] == ["helmet", "vest"]
        assert body["metrics"]["mAP50"] == 0.55

    get_settings.cache_clear()
    reset_engine_cache()
    reset_vision_queue_for_tests()


def test_ready_ultralytics_requires_model(monkeypatch):
    """When VISION_REQUIRE_MODEL=true and Ultralytics fails to load, /ready is 503."""
    monkeypatch.setenv("VISION_ENGINE", "ultralytics")
    monkeypatch.setenv("VISION_REQUIRE_MODEL", "true")
    monkeypatch.setenv("VISION_ALLOW_CPU_FALLBACK", "false")
    monkeypatch.setenv("CORE_API_KEYS", "test-vision-key")
    monkeypatch.setenv("VISION_DEVICE", "cuda:0")

    from app.core.settings import get_settings
    from app.services.vision.queue import reset_vision_queue_for_tests
    from app.services.vision.service import reset_engine_cache

    get_settings.cache_clear()
    reset_engine_cache()
    reset_vision_queue_for_tests()

    class _BrokenUltralytics:
        name = "ultralytics"
        model_id = "yolov8n"
        device = "cuda:0"
        loaded = False

        def load(self, model_id=None) -> None:
            raise RuntimeError("simulated CUDA / model failure")

        def list_models(self):  # pragma: no cover
            return []

        def detect(self, *args, **kwargs):  # pragma: no cover
            raise RuntimeError("not loaded")

        def detect_batch(self, *args, **kwargs):  # pragma: no cover
            raise RuntimeError("not loaded")

    monkeypatch.setattr(
        "app.services.vision.ultralytics_engine.UltralyticsVisionEngine",
        lambda **kwargs: _BrokenUltralytics(),
    )

    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as c:
        resp = c.get("/ready")
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert detail["ready"] is False
        assert detail["modelLoaded"] is False
        assert detail["engine"] == "ultralytics"

    get_settings.cache_clear()
    reset_engine_cache()
    reset_vision_queue_for_tests()
