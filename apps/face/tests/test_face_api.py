"""Mock-engine HTTP tests for face-inference."""

from __future__ import annotations

import base64

from app.schemas.face import EMBED_DIM
from app.services.face.mock_engine import compare_embeddings, _unit_vector


def test_health(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["service"] == "face"


def test_ready(client):
    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["ready"] is True
    assert body["modelLoaded"] is True
    assert body["engine"] == "mock"


def test_auth_required(client, tiny_png):
    resp = client.post(
        "/v1/vision/face/detect",
        files={"file": ("t.png", tiny_png, "image/png")},
    )
    assert resp.status_code == 401


def test_detect_multipart(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/face/detect",
        headers=auth_headers,
        files={"file": ("t.png", tiny_png, "image/png")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["width"] > 0 and body["height"] > 0
    assert len(body["faces"]) >= 1
    face = body["faces"][0]
    assert {"x", "y", "width", "height", "score"} <= set(face)


def test_detect_json(client, auth_headers, tiny_png):
    b64 = base64.b64encode(tiny_png).decode()
    resp = client.post(
        "/v1/vision/face/detect",
        headers={**auth_headers, "Content-Type": "application/json"},
        json={"imageBase64": b64},
    )
    assert resp.status_code == 200
    assert len(resp.json()["faces"]) >= 1


def test_embed_dim_512(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/face/embed",
        headers=auth_headers,
        files={"file": ("t.png", tiny_png, "image/png")},
        data={"maxFaces": "1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["modelVersion"] == "buffalo_l"
    assert len(body["faces"]) == 1
    emb = body["faces"][0]["embedding"]
    assert len(emb) == EMBED_DIM


def test_quality(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/face/quality",
        headers=auth_headers,
        files={"file": ("t.png", tiny_png, "image/png")},
        data={"angle": "FRONT"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["ok"] is True
    assert "scores" in body


def test_liveness_single(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/face/liveness",
        headers=auth_headers,
        files=[("files", ("a.png", tiny_png, "image/png"))],
    )
    assert resp.status_code == 200
    assert resp.json()["passed"] is True


def test_liveness_identical_multiframe_fails(client, auth_headers, tiny_png):
    resp = client.post(
        "/v1/vision/face/liveness",
        headers=auth_headers,
        files=[
            ("files", ("a.png", tiny_png, "image/png")),
            ("files", ("b.png", tiny_png, "image/png")),
        ],
    )
    assert resp.status_code == 200
    assert resp.json()["passed"] is False


def test_compare_threshold_math(client, auth_headers):
    a = _unit_vector(b"same-seed")
    b = _unit_vector(b"same-seed")
    expected = compare_embeddings(a, b, threshold=0.4)
    resp = client.post(
        "/v1/vision/face/compare",
        headers=auth_headers,
        json={"embeddingA": a, "embeddingB": b, "threshold": 0.4},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["match"] is True
    assert abs(body["distance"] - expected["distance"]) < 1e-9
    assert body["similarity"] == 1.0 - body["distance"]


def test_compare_rejects_wrong_dim(client, auth_headers):
    resp = client.post(
        "/v1/vision/face/compare",
        headers=auth_headers,
        json={"embeddingA": [0.0] * 10, "embeddingB": [0.0] * 10},
    )
    assert resp.status_code == 422
