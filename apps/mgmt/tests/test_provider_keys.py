"""Provider keys on /v1/mgmt/provider-keys (ADR-026): encrypted, masked, ordered, gateway-only resolve."""

from __future__ import annotations

import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}
PROJECT = {"X-API-Key": "alpha-secret"}
RAW = "AIzaSyTEST-provider-key-0001"
_DEFAULT_URL = "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core"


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
        "PROJECT_API_KEYS": json.dumps(
            [{"project_id": "alpha", "key": "alpha-secret", "rate_limit_per_min": 1000, "token_quota": 100000}]
        ),
        "REGISTRY_BACKEND": "mock",
        "RAG_EMBED_BACKEND": "hash",
        "RAG_VECTOR_BACKEND": "json",
        "PROXY_API_KEY": "",
        "PROVIDER_KEYS_SECRET": "unit-test-provider-secret-0123456789",
    }
    values.update(env)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    with TestClient(app) as client:
        yield client


@pytest.fixture(params=["memory", "fs", "postgres"])
def backend_env(request, tmp_path: Path) -> Iterator[dict[str, str]]:
    if request.param == "memory":
        yield {"OPS_STORE_BACKEND": "memory"}
        return
    if request.param == "fs":
        yield {"OPS_STORE_BACKEND": "fs", "OPS_STORE_DIR": str(tmp_path / "ops")}
        return
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or _DEFAULT_URL).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3, autocommit=True)
    except Exception as exc:
        pytest.skip(f"Postgres is not reachable ({type(exc).__name__})")
    schema = "pkeys_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    joiner = "&" if "?" in base else "?"
    try:
        yield {"OPS_STORE_BACKEND": "postgres", "OPS_DATABASE_URL": f"{base}{joiner}options=-csearch_path%3D{schema}"}
    finally:
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()


def test_crud_is_masked_ordered_and_encrypted(monkeypatch, backend_env) -> None:
    with mgmt_client(monkeypatch, **backend_env) as client:
        first = client.post("/v1/mgmt/provider-keys", headers=SERVICE, json={"provider": "google", "apiKey": RAW})
        assert first.status_code == 201, first.text
        row = first.json()
        assert row["masked"] == "••••0001"
        assert RAW not in first.text and "ciphertext" not in row
        assert row["priority"] == 10 and row["enabled"] is True

        second = client.post(
            "/v1/mgmt/provider-keys",
            headers=SERVICE,
            json={"provider": "google", "apiKey": "backup-key-9999", "label": "Backup", "priority": 5},
        )
        assert second.status_code == 201
        dup = client.post("/v1/mgmt/provider-keys", headers=SERVICE, json={"provider": "google", "apiKey": RAW})
        assert dup.status_code == 409

        listed = client.get("/v1/mgmt/provider-keys", headers=SERVICE).json()
        assert [k["label"] for k in listed["keys"]] == ["Backup", row["label"]]
        google = next(p for p in listed["providers"] if p["id"] == "google")
        assert google["keys"] == 2 and google["enabledKeys"] == 2
        assert {p["id"] for p in listed["providers"]} >= {"google", "openai", "elevenlabs"}

        patched = client.patch(
            f"/v1/mgmt/provider-keys/{second.json()['keyId']}", headers=SERVICE, json={"enabled": False}
        )
        assert patched.status_code == 200 and patched.json()["enabled"] is False

        resolved = client.get("/v1/mgmt/provider-keys/resolve", headers=SERVICE).json()
        assert resolved["keys"]["google"] == [RAW]
        assert resolved["keys"]["openai"] == []

        assert not app.state.ops.contains_secret(RAW)
        gone = client.delete(f"/v1/mgmt/provider-keys/{row['keyId']}", headers=SERVICE)
        assert gone.status_code == 204
        assert client.get("/v1/mgmt/provider-keys/resolve", headers=SERVICE).json()["keys"]["google"] == []

        audit = client.get("/v1/mgmt/audit", headers=SERVICE)
        if audit.status_code == 200:
            assert RAW not in audit.text


def test_project_key_cannot_manage_or_resolve(monkeypatch) -> None:
    with mgmt_client(monkeypatch) as client:
        assert client.get("/v1/mgmt/provider-keys", headers=PROJECT).status_code == 401
        assert client.post(
            "/v1/mgmt/provider-keys", headers=PROJECT, json={"provider": "google", "apiKey": RAW}
        ).status_code == 401
        assert client.get("/v1/mgmt/provider-keys/resolve", headers=PROJECT).status_code == 401
        assert client.get("/v1/mgmt/provider-keys/resolve").status_code == 401


def test_resolve_accepts_only_the_upstream_key(monkeypatch) -> None:
    with mgmt_client(monkeypatch, PROXY_API_KEY="upstream-only-key") as client:
        client.post("/v1/mgmt/provider-keys", headers=SERVICE, json={"provider": "openai", "apiKey": "sk-test-1234"})
        # A client service key manages keys but cannot read them back raw.
        assert client.get("/v1/mgmt/provider-keys/resolve", headers=SERVICE).status_code == 401
        ok = client.get("/v1/mgmt/provider-keys/resolve", headers={"X-API-Key": "upstream-only-key"})
        assert ok.status_code == 200 and ok.json()["keys"]["openai"] == ["sk-test-1234"]


def test_validation(monkeypatch) -> None:
    with mgmt_client(monkeypatch) as client:
        bad = [
            {"provider": "nope", "apiKey": "x"},
            {"provider": "google", "apiKey": ""},
            {"provider": "google", "apiKey": "has space"},
            {"provider": "google", "apiKey": "abc", "priority": -1},
        ]
        for body in bad:
            assert client.post("/v1/mgmt/provider-keys", headers=SERVICE, json=body).status_code == 400
        missing = client.patch("/v1/mgmt/provider-keys/pk_missing", headers=SERVICE, json={"enabled": True})
        assert missing.status_code == 404
        assert client.delete("/v1/mgmt/provider-keys/pk_missing", headers=SERVICE).status_code == 404


def test_rotating_the_secret_hides_old_rows(monkeypatch, tmp_path) -> None:
    env = {"OPS_STORE_BACKEND": "fs", "OPS_STORE_DIR": str(tmp_path / "ops")}
    with mgmt_client(monkeypatch, **env) as client:
        client.post("/v1/mgmt/provider-keys", headers=SERVICE, json={"provider": "google", "apiKey": RAW})
    with mgmt_client(monkeypatch, PROVIDER_KEYS_SECRET="another-secret-0123456789abcdef", **env) as client:
        assert client.get("/v1/mgmt/provider-keys/resolve", headers=SERVICE).json()["keys"]["google"] == []


def test_test_button_records_status(monkeypatch) -> None:
    calls: list[tuple[str, dict]] = []

    async def fake_get(url, headers=None, timeout=None):
        calls.append((url, dict(headers or {})))
        return httpx.Response(402 if "googleapis" in url else 200)

    with mgmt_client(monkeypatch) as client:
        from app.api.v1 import provider_keys as route

        class _Client:
            get = staticmethod(fake_get)

        monkeypatch.setattr(route, "get_http_client", lambda: _Client())
        key_id = client.post(
            "/v1/mgmt/provider-keys", headers=SERVICE, json={"provider": "google", "apiKey": RAW}
        ).json()["keyId"]
        tested = client.post(f"/v1/mgmt/provider-keys/{key_id}/test", headers=SERVICE)
        assert tested.status_code == 200
        assert tested.json()["lastTestOk"] is False and tested.json()["lastTestStatus"] == 402
        assert calls[0][1] == {"x-goog-api-key": RAW}
        openai_id = client.post(
            "/v1/mgmt/provider-keys", headers=SERVICE, json={"provider": "openai", "apiKey": "sk-abc"}
        ).json()["keyId"]
        ok = client.post(f"/v1/mgmt/provider-keys/{openai_id}/test", headers=SERVICE).json()
        assert ok["lastTestOk"] is True
        assert calls[-1][1] == {"authorization": "Bearer sk-abc"}
