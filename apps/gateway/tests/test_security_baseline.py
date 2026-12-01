"""Production guard and key check on an upstream process (same module in face, vision, registry)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient


def _start(monkeypatch: pytest.MonkeyPatch, **env: str) -> None:
    from app.core.settings import get_settings
    from app.main import app

    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
    finally:
        get_settings.cache_clear()


def test_production_refuses_dev_key_and_wildcard_cors(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="APP_ENV=production"):
        _start(monkeypatch, APP_ENV="production", CORE_API_KEYS="dev-key-change-me", CORS_ALLOW_ORIGINS="*")


def test_production_refuses_short_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="at least 24 characters"):
        _start(
            monkeypatch,
            APP_ENV="production",
            CORE_API_KEYS="short-but-unique",
            CORS_ALLOW_ORIGINS="https://console.example.com",
        )


def test_production_starts_with_strong_key(monkeypatch: pytest.MonkeyPatch) -> None:
    _start(
        monkeypatch,
        APP_ENV="production",
        CORE_API_KEYS="proxy-key-0123456789abcdef01234",
        CORS_ALLOW_ORIGINS="https://console.example.com",
    )


def test_wrong_key_prefix_is_rejected(client, auth_headers) -> None:
    assert client.post("/v1/embeddings", headers={"X-API-Key": "test-ke"}, json={"texts": ["a"]}).status_code == 401
    assert client.post("/v1/embeddings", headers=auth_headers, json={"texts": ["a"]}).status_code == 200


def test_request_id_and_metrics(client, auth_headers) -> None:
    response = client.post(
        "/v1/embeddings", headers={**auth_headers, "X-Request-Id": "gw-1"}, json={"texts": ["a"]}
    )
    assert response.headers["X-Request-Id"] == "gw-1"
    text = client.get("/metrics").text
    assert 'ai_core_http_requests_total{service="gateway",method="POST",route="/v1/embeddings",status="200"}' in text
