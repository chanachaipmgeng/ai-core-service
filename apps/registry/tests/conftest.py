"""Registry app test fixtures — always use mock backend."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

os.environ["REGISTRY_BACKEND"] = "mock"
os.environ["TRAIN_BACKEND"] = "stub"
os.environ["CORE_API_KEYS"] = "test-registry-key"
os.environ["TRAIN_STUB_DURATION_MS"] = "50"
os.environ["REGISTRY_REQUIRE_STORE"] = "false"
os.environ["TRAIN_REQUIRE_ENGINE"] = "false"


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("REGISTRY_BACKEND", "mock")
    monkeypatch.setenv("CORE_API_KEYS", "test-registry-key")
    monkeypatch.setenv("TRAIN_STUB_DURATION_MS", "50")

    from app.core.settings import get_settings
    from app.services.registry.history import reset_history_store
    from app.services.registry.store import reset_store_cache
    from app.services.registry.train import reset_train_store
    from app.services.registry.workers import reset_worker_reports

    get_settings.cache_clear()
    reset_store_cache()
    reset_train_store()
    reset_history_store()
    reset_worker_reports()

    from app.main import app

    with TestClient(app) as c:
        yield c

    get_settings.cache_clear()
    reset_store_cache()
    reset_train_store()
    reset_history_store()
    reset_worker_reports()


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": "test-registry-key"}
