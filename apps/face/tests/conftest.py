"""Face app test fixtures — always use mock engine."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

# Must set before importing app modules that cache settings/engine
os.environ["FACE_ENGINE"] = "mock"
os.environ["CORE_API_KEYS"] = "test-face-key"
os.environ["FACE_REQUIRE_MODEL"] = "false"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("FACE_ENGINE", "mock")
    monkeypatch.setenv("CORE_API_KEYS", "test-face-key")
    from app.core.settings import get_settings
    from app.services.face.service import reset_engine_cache

    get_settings.cache_clear()
    reset_engine_cache()

    from app.main import app

    with TestClient(app) as c:
        yield c

    get_settings.cache_clear()
    reset_engine_cache()


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": "test-face-key"}


@pytest.fixture()
def tiny_png() -> bytes:
    # 1x1 PNG
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
        b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )
