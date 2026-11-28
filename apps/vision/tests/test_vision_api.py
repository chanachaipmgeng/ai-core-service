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
