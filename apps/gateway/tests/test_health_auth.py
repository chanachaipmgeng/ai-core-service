"""Health + auth smoke tests."""

from __future__ import annotations


def test_health(client) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_ready(client) -> None:
    resp = client.get("/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert "gemini" in body["providers"]


def test_llm_requires_api_key(client) -> None:
    resp = client.post("/v1/llm/generate", json={"messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 401


def test_llm_rejects_bad_key(client) -> None:
    resp = client.post(
        "/v1/llm/generate",
        json={"messages": [{"role": "user", "content": "hi"}]},
        headers={"X-API-Key": "wrong"},
    )
    assert resp.status_code == 401
