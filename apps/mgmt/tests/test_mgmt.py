"""Unit tests for management catalog + status (httpx mocked)."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app


@pytest.fixture(autouse=True)
def _clear_settings():
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("GATEWAY_URL", "http://gw.test")
    monkeypatch.setenv("FACE_URL", "http://face.test")
    monkeypatch.setenv("VISION_URL", "http://vision.test")
    monkeypatch.setenv("REGISTRY_URL", "http://reg.test")
    get_settings.cache_clear()
    with TestClient(app) as c:
        yield c


def test_health(client: TestClient):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json()["service"] == "mgmt"


def test_catalog_requires_key(client: TestClient):
    assert client.get("/v1/mgmt/catalog").status_code == 401
    res = client.get("/v1/mgmt/catalog", headers={"X-API-Key": "test-mgmt-key"})
    assert res.status_code == 200
    body = res.json()
    assert len(body["processes"]) == 4
    assert body["processes"][0]["envHint"].startswith("AI_CORE_")


def test_status_aggregates(client: TestClient):
    mock_res = MagicMock()
    mock_res.is_success = True
    mock_res.status_code = 200
    mock_res.headers = {"content-type": "application/json"}
    mock_res.json.return_value = {"status": "ok"}

    mock_client = MagicMock()
    mock_client.get = AsyncMock(return_value=mock_res)

    with patch("app.api.v1.mgmt.get_http_client", return_value=mock_client):
        res = client.get("/v1/mgmt/status", headers={"X-API-Key": "test-mgmt-key"})
    assert res.status_code == 200
    body = res.json()
    assert body["ok"] is True
    assert len(body["processes"]) == 4


def test_proxy_unknown_process(client: TestClient):
    res = client.get("/v1/core/nope/health", headers={"X-API-Key": "test-mgmt-key"})
    assert res.status_code == 404
