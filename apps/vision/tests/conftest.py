"""Vision app test fixtures — always use mock engine."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

os.environ["VISION_ENGINE"] = "mock"
os.environ["CORE_API_KEYS"] = "test-vision-key"
os.environ["VISION_REQUIRE_MODEL"] = "false"
os.environ["VISION_ALLOW_CPU_FALLBACK"] = "true"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("VISION_ENGINE", "mock")
    monkeypatch.setenv("CORE_API_KEYS", "test-vision-key")
    from app.core.settings import get_settings
    from app.services.vision.queue import reset_vision_queue_for_tests
    from app.services.vision.service import reset_engine_cache

    get_settings.cache_clear()
    reset_engine_cache()
    reset_vision_queue_for_tests()

    from app.main import app

    with TestClient(app) as c:
        yield c

    get_settings.cache_clear()
    reset_engine_cache()
    reset_vision_queue_for_tests()


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": "test-vision-key"}


@pytest.fixture()
def tiny_png() -> bytes:
    return (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\x0f\x00"
        b"\x00\x01\x01\x00\x05\x18\xd8N\x00\x00\x00\x00IEND\xaeB`\x82"
    )
