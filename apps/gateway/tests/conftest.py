"""Shared fixtures."""

from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

# Ensure deterministic keys before app import.
os.environ.setdefault("CORE_API_KEYS", "test-key")
os.environ.setdefault("GOOGLE_API_KEY", "")
os.environ.setdefault("EMBEDDING_PROVIDER", "local")


@pytest.fixture()
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setenv("CORE_API_KEYS", "test-key")
    monkeypatch.setenv("GOOGLE_API_KEY", "")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")

    from app.core.settings import get_settings

    get_settings.cache_clear()

    from app.main import app

    with TestClient(app) as c:
        yield c

    get_settings.cache_clear()


@pytest.fixture()
def auth_headers() -> dict[str, str]:
    return {"X-API-Key": "test-key"}
