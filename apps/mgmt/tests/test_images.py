"""Nano Banana 3 generate-and-store on the BFF."""

from __future__ import annotations

import base64
import json
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}
ALPHA = {"X-API-Key": "alpha-secret"}
PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nops-generated").decode("ascii")


def _keys() -> str:
    return json.dumps(
        [{"project_id": "alpha", "key": "alpha-secret", "rate_limit_per_min": 1000, "token_quota": 100000}]
    )


@contextmanager
def mgmt_client(monkeypatch: pytest.MonkeyPatch, **env: str) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_TRAIN_EXECUTOR": "stub",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "OPS_STORE_BACKEND": "memory",
        "PROJECT_API_KEYS": _keys(),
        "REGISTRY_BACKEND": "mock",
    }
    values.update(env)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    with TestClient(app) as client:
        yield client


def _create(client: TestClient, project_id: str = "alpha") -> None:
    store = client.app.state.ops
    if store.project(project_id) is None:
        store.create_project(project_id, project_id, 100, 1000)


class _Resp:
    def __init__(self, status_code: int, payload: dict | None = None, text: str = "") -> None:
        self.status_code = status_code
        self._payload = payload or {}
        self.text = text or ""

    def json(self) -> dict:
        return self._payload


def test_generate_stores_generated_kind(monkeypatch: pytest.MonkeyPatch):
    posts: list[tuple] = []

    class Fake:
        async def post(self, url, json=None, headers=None, timeout=None):
            posts.append((url, json, headers))
            return _Resp(
                200,
                {
                    "imageBase64": PNG,
                    "mimeType": "image/png",
                    "images": [{"imageBase64": PNG, "mimeType": "image/png"}],
                    "text": "ok",
                    "model": "gemini-nano-banana-3",
                    "provider": "gemini",
                    "liveModel": True,
                },
            )

    with patch("app.services.images.get_http_client", return_value=Fake()):
        with mgmt_client(monkeypatch) as client:
            _create(client, "alpha")
            created = client.post(
                "/v1/core/images/generate",
                headers=ALPHA,
                json={"prompt": "empty state illustration", "label": "empty-hero", "background": "transparent"},
            )
            assert created.status_code == 200, created.text
            body = created.json()
            assert body["stored"] is True
            assert body["image"]["kind"] == "generated"
            assert body["model"] == "gemini-nano-banana-3"
            image_id = body["image"]["imageId"]

            listed = client.get("/v1/core/images", headers=ALPHA)
            assert listed.status_code == 200, listed.text
            assert listed.json()["items"][0]["imageId"] == image_id

            content = client.get(f"/v1/core/images/{image_id}/content", headers=ALPHA)
            assert content.status_code == 200
            assert content.content.startswith(b"\x89PNG")

            ops = client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "alpha", "kind": "generated"})
            assert ops.status_code == 200, ops.text
            assert ops.json()["items"][0]["imageId"] == image_id

    assert posts[0][0] == "http://gw.test/v1/images/generate"
    assert posts[0][1]["prompt"] == "empty state illustration"
    assert posts[0][2]["X-Project-Id"] == "alpha"


def test_generate_requires_store_project(monkeypatch: pytest.MonkeyPatch):
    class Fake:
        async def post(self, url, json=None, headers=None, timeout=None):
            return _Resp(
                200,
                {
                    "imageBase64": PNG,
                    "mimeType": "image/png",
                    "model": "gemini-nano-banana-3",
                    "provider": "gemini",
                    "liveModel": True,
                },
            )

    with patch("app.services.images.get_http_client", return_value=Fake()):
        with mgmt_client(monkeypatch) as client:
            missing = client.post(
                "/v1/core/images/generate",
                headers=ALPHA,
                json={"prompt": "badge"},
            )
            assert missing.status_code == 404


def test_generate_without_store_skips_project(monkeypatch: pytest.MonkeyPatch):
    class Fake:
        async def post(self, url, json=None, headers=None, timeout=None):
            return _Resp(
                200,
                {
                    "imageBase64": PNG,
                    "mimeType": "image/png",
                    "model": "gemini-nano-banana-3",
                    "provider": "gemini",
                    "liveModel": True,
                },
            )

    with patch("app.services.images.get_http_client", return_value=Fake()):
        with mgmt_client(monkeypatch) as client:
            created = client.post(
                "/v1/core/images/generate",
                headers=ALPHA,
                json={"prompt": "badge", "store": False},
            )
            assert created.status_code == 200, created.text
            assert created.json()["stored"] is False
            assert created.json()["image"] is None
