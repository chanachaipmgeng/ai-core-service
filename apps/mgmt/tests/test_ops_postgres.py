"""Postgres ops store. Skips when no server is reachable. Memory tests do not use this."""

from __future__ import annotations

import os
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.jobs.queue import build_queue
from app.main import app
from app.ops.store import build_ops_store

SERVICE = {"X-API-Key": "test-mgmt-key"}
_DEFAULT_URL = "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core"


def test_postgres_without_a_url_fails_closed(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("OPS_STORE_BACKEND", "postgres")
    monkeypatch.setenv("OPS_DATABASE_URL", "")
    monkeypatch.setenv("JOB_QUEUE_BACKEND", "memory")
    get_settings.cache_clear()
    settings = get_settings()
    with pytest.raises(RuntimeError, match="OPS_DATABASE_URL"):
        build_ops_store(settings)
    with pytest.raises(RuntimeError, match="OPS_DATABASE_URL"):
        build_queue(settings)


@pytest.fixture()
def postgres_url() -> Iterator[str]:
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or _DEFAULT_URL).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3)
    except Exception as exc:
        pytest.skip(
            "Postgres is not reachable, so the durable ops-store test was not run "
            f"({type(exc).__name__}). Start the postgres service in "
            "deploy/docker-compose.mgmt.yml or set OPS_DATABASE_URL."
        )
    schema = "ops_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    admin.commit()
    admin.close()
    joiner = "&" if "?" in base else "?"
    scoped = f"{base}{joiner}options=-csearch_path%3D{schema}"
    try:
        yield scoped
    finally:
        admin = psycopg.connect(base, connect_timeout=3)
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.commit()
        admin.close()


@contextmanager
def _client(monkeypatch: pytest.MonkeyPatch, url: str, **extra: str) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_TRAIN_EXECUTOR": "stub",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "OPS_STORE_BACKEND": "postgres",
        "OPS_DATABASE_URL": url,
        "PROJECT_API_KEYS": "",
    }
    values.update(extra)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    with TestClient(app) as client:
        yield client


def _code(response) -> str:
    body = response.json()
    detail = body.get("detail", body)
    error = detail.get("error", detail)
    return error["code"]


def _wait_job(client: TestClient, job_id: str, headers: dict[str, str]) -> dict:
    last = {}
    for _ in range(50):
        response = client.get(f"/v1/core/jobs/{job_id}", headers=headers)
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in {"succeeded", "failed", "cancelled"}:
            return last
        time.sleep(0.05)
    raise AssertionError(f"job did not finish: {last}")


def test_postgres_schema_and_durable_ops(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    psycopg = pytest.importorskip("psycopg")
    with _client(monkeypatch, postgres_url) as client:
        created = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "acme", "name": "Acme", "rateLimitPerMin": 1000, "tokenQuota": 50},
        )
        assert created.status_code == 201, created.text
        assert created.json()["status"] == "active"
        assert created.json()["source"] == "store"
        issued = client.post(
            "/v1/mgmt/projects/acme/keys",
            headers=SERVICE,
            json={"name": "lab", "scopes": ["vision"]},
        )
        assert issued.status_code == 201, issued.text
        secret = issued.json()["key"]
        assert issued.json()["shownOnce"] is True
        assert issued.json()["rateLimit"] == 1000
        assert issued.json()["expiresAt"] is None
        assert client.app.state.ops.contains_secret(secret) is False
        listed = client.get("/v1/mgmt/projects/acme/keys", headers=SERVICE)
        assert secret not in listed.text
        headers = {"X-API-Key": secret}
        submitted = client.post("/v1/core/jobs", headers=headers, json={"type": "video"})
        assert submitted.status_code == 202, submitted.text
        job_id = submitted.json()["job_id"]
        finished = _wait_job(client, job_id, headers)
        assert finished["status"] == "succeeded"
        assert finished["project_id"] == "acme"
        usage = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "acme"})
        assert usage.json()["items"][0]["requests"] >= 1
        audit = client.get("/v1/mgmt/audit", headers=SERVICE, params={"project_id": "acme"})
        assert any(row["path"] == "/v1/core/jobs" for row in audit.json()["items"])
        reported = client.post(
            "/v1/mgmt/gpu/report",
            headers=SERVICE,
            json={"workerId": "gpu-0", "gpu": {"name": "T4", "utilization": 1, "memoryUsedMb": 8, "memoryTotalMb": 16}},
        )
        assert reported.status_code == 200
        assert client.get("/v1/mgmt/gpu", headers=SERVICE).json()["available"] is True
        uploaded = client.post(
            "/v1/mgmt/media",
            headers=SERVICE,
            data={"projectId": "acme", "kind": "gallery", "label": "Ada"},
            files={"file": ("face.png", b"\x89PNG\r\n\x1a\nface", "image/png")},
        )
        assert uploaded.status_code == 201, uploaded.text
        image_id = uploaded.json()["imageId"]
        assert uploaded.json()["storageUri"].startswith("mock://blobs/")

    with psycopg.connect(postgres_url, connect_timeout=3) as conn:
        tables = {
            row[0]
            for row in conn.execute(
                """
                SELECT table_name FROM information_schema.tables
                WHERE table_schema = current_schema() AND table_type = 'BASE TABLE'
                """
            ).fetchall()
        }
        assert tables == {
            "schema_migrations",
            "stream_sources",
            "guardrail_evals",
            "provider_keys",
            "projects",
            "api_keys",
            "usage_logs",
            "audit_logs",
            "jobs",
            "media_images",
            "project_controls",
            "gpu_reports",
            "rag_documents",
            "rag_chunks",
        }
        columns = {
            table: {row[0] for row in conn.execute(
                """
                SELECT column_name FROM information_schema.columns
                WHERE table_schema = current_schema() AND table_name = %s
                """,
                (table,),
            ).fetchall()}
            for table in ("projects", "api_keys", "usage_logs", "jobs", "project_controls", "gpu_reports")
        }
        assert {"id", "name", "status", "quota_config"} <= columns["projects"]
        assert {"project_id", "key_hash", "scopes", "rate_limit", "expires_at"} <= columns["api_keys"]
        assert "project_id" in columns["usage_logs"]
        assert {"job_id", "project_id", "status", "payload"} <= columns["jobs"]
        media_types = {
            row[0]
            for row in conn.execute(
                """
                SELECT data_type FROM information_schema.columns
                WHERE table_schema = current_schema() AND table_name = 'media_images'
                """
            ).fetchall()
        }
        assert "bytea" not in media_types
        stored_image = conn.execute(
            "SELECT project_id, kind, label, storage_uri FROM media_images WHERE image_id = %s",
            (image_id,),
        ).fetchone()
        assert stored_image[0] == "acme"
        assert stored_image[1] == "gallery"
        assert stored_image[2] == "Ada"
        assert stored_image[3].startswith("mock://blobs/")
        assert {
            "project_id",
            "tokens_used",
            "window_start",
            "window_count",
            "failures",
            "state",
            "opened_at",
        } <= columns["project_controls"]
        assert {"worker_id", "gpu", "detail", "reported_at"} <= columns["gpu_reports"]
        project = conn.execute("SELECT status, quota_config FROM projects WHERE id = 'acme'").fetchone()
        assert project[0] == "active"
        assert project[1]["tokenQuota"] == 50
        stored = conn.execute("SELECT key_hash, prefix, expires_at FROM api_keys").fetchone()
        assert secret not in stored[0]
        assert stored[1] == secret[:8]
        assert stored[2] is None
        job = conn.execute("SELECT project_id, status FROM jobs WHERE job_id = %s", (job_id,)).fetchone()
        assert job[0] == "acme"
        assert job[1] == "succeeded"
        gpu = conn.execute("SELECT gpu->>'name' FROM gpu_reports WHERE worker_id = 'gpu-0'").fetchone()
        assert gpu[0] == "T4"
        extensions = {row[0] for row in conn.execute("SELECT extname FROM pg_extension").fetchall()}
        assert "vector" not in extensions
        assert conn.execute("SELECT to_regclass('gpu')").fetchone()[0] is None
        assert conn.execute("SELECT to_regclass('gpu_reports')").fetchone()[0] is not None

    with _client(monkeypatch, postgres_url) as client:
        again = client.get(f"/v1/core/jobs/{job_id}", headers={"X-API-Key": secret})
        assert again.status_code == 200, again.text
        assert again.json()["job_id"] == job_id
        assert again.json()["status"] == "succeeded"
        gpu_body = client.get("/v1/mgmt/gpu", headers=SERVICE).json()
        assert gpu_body["available"] is True
        worker = next(item for item in gpu_body["workers"] if item["workerId"] == "gpu-0")
        assert worker["gpu"]["name"] == "T4"
        assert worker["gpu"]["memoryUsedMb"] == 8
        kept_media = client.get(
            "/v1/mgmt/media",
            headers=SERVICE,
            params={"project_id": "acme", "kind": "gallery"},
        )
        assert kept_media.status_code == 200, kept_media.text
        assert [item["imageId"] for item in kept_media.json()["items"]] == [image_id]
        kept = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "acme"})
        assert kept.json()["items"][0]["requests"] >= 1
        blocked = client.post(
            "/v1/core/gateway/v1/llm/generate",
            headers={"X-API-Key": secret},
            json={"messages": [{"role": "user", "content": "hi"}]},
        )
        assert blocked.status_code == 403


def test_spent_quota_is_rebuilt_from_usage_after_restart(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    psycopg = pytest.importorskip("psycopg")
    with _client(monkeypatch, postgres_url) as client:
        created = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "quota", "name": "Quota", "rateLimitPerMin": 1000, "tokenQuota": 1},
        )
        assert created.status_code == 201, created.text
        issued = client.post(
            "/v1/mgmt/projects/quota/keys",
            headers=SERVICE,
            json={"name": "lab", "scopes": ["vision"]},
        )
        secret = issued.json()["key"]
        headers = {"X-API-Key": secret}
        first = client.post("/v1/core/jobs", headers=headers, json={"type": "ocr"})
        assert first.status_code == 202, first.text
        second = client.post("/v1/core/jobs", headers=headers, json={"type": "ocr"})
        assert second.status_code == 429
        assert _code(second) == "quota_exceeded"
        before = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "quota"})
        usage = before.json()["items"][0]
        assert usage["requests"] >= 2
        assert usage["tokens"] == 1

    with psycopg.connect(postgres_url, connect_timeout=3) as conn:
        conn.execute("UPDATE project_controls SET tokens_used = 0 WHERE project_id = 'quota'")

    with _client(monkeypatch, postgres_url) as client:
        kept = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "quota"})
        assert kept.json()["items"][0]["requests"] == usage["requests"]
        assert kept.json()["items"][0]["tokens"] == 1
        with psycopg.connect(postgres_url, connect_timeout=3) as conn:
            rebuilt = conn.execute(
                "SELECT tokens_used FROM project_controls WHERE project_id = 'quota'"
            ).fetchone()
            assert rebuilt[0] == 1
        third = client.post("/v1/core/jobs", headers={"X-API-Key": secret}, json={"type": "ocr"})
        assert third.status_code == 429
        assert _code(third) == "quota_exceeded"


def test_rate_window_survives_restart(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    with _client(monkeypatch, postgres_url) as client:
        created = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "rate", "name": "Rate", "rateLimitPerMin": 1, "tokenQuota": 1000},
        )
        assert created.status_code == 201, created.text
        secret = client.post(
            "/v1/mgmt/projects/rate/keys",
            headers=SERVICE,
            json={"name": "lab", "scopes": ["gateway"]},
        ).json()["key"]
        headers = {"X-API-Key": secret}
        first = client.get("/v1/core/gateway/health", headers=headers)
        assert first.status_code == 502
        second = client.get("/v1/core/gateway/health", headers=headers)
        assert second.status_code == 429
        assert _code(second) == "rate_limited"

    with _client(monkeypatch, postgres_url) as client:
        third = client.get("/v1/core/gateway/health", headers={"X-API-Key": secret})
        assert third.status_code == 429
        assert _code(third) == "rate_limited"


def test_circuit_breaker_survives_restart(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    with _client(
        monkeypatch,
        postgres_url,
        BREAKER_FAILURE_THRESHOLD="1",
        BREAKER_RECOVERY_SECONDS="300",
    ) as client:
        created = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "breaker", "name": "Breaker", "rateLimitPerMin": 1000, "tokenQuota": 1000},
        )
        assert created.status_code == 201, created.text
        secret = client.post(
            "/v1/mgmt/projects/breaker/keys",
            headers=SERVICE,
            json={"name": "lab", "scopes": ["gateway"]},
        ).json()["key"]
        headers = {"X-API-Key": secret}
        failed = client.get("/v1/core/gateway/health", headers=headers)
        assert failed.status_code == 502
        opened = client.get("/v1/core/gateway/health", headers=headers)
        assert opened.status_code == 503
        assert _code(opened) == "circuit_open"

    with _client(
        monkeypatch,
        postgres_url,
        BREAKER_FAILURE_THRESHOLD="1",
        BREAKER_RECOVERY_SECONDS="300",
    ) as client:
        still = client.get("/v1/core/gateway/health", headers={"X-API-Key": secret})
        assert still.status_code == 503
        assert _code(still) == "circuit_open"


def test_inflight_and_half_open_probe_reset_on_startup(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    psycopg = pytest.importorskip("psycopg")
    with _client(monkeypatch, postgres_url, BREAKER_MAX_INFLIGHT="1") as client:
        created = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "inflight", "name": "Inflight", "rateLimitPerMin": 1000, "tokenQuota": 1000},
        )
        assert created.status_code == 201, created.text
        secret = client.post(
            "/v1/mgmt/projects/inflight/keys",
            headers=SERVICE,
            json={"name": "lab", "scopes": ["gateway", "vision"]},
        ).json()["key"]
        admitted = client.post("/v1/core/jobs", headers={"X-API-Key": secret}, json={"type": "ocr"})
        assert admitted.status_code == 202, admitted.text

    with psycopg.connect(postgres_url, connect_timeout=3) as conn:
        conn.execute(
            """
            UPDATE project_controls
            SET inflight = 1, state = 'half_open', probe = TRUE, failures = 1, opened_at = NOW()
            WHERE project_id = 'inflight'
            """
        )

    with _client(monkeypatch, postgres_url, BREAKER_MAX_INFLIGHT="1") as client:
        probed = client.get("/v1/core/gateway/health", headers={"X-API-Key": secret})
        assert probed.status_code == 502, probed.text


def test_postgres_rag_query_reads_durable_rows(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    psycopg = pytest.importorskip("psycopg")
    with _client(monkeypatch, postgres_url, RAG_EMBED_BACKEND="hash") as client:
        saved = client.post(
            "/v1/core/rag/documents",
            headers=SERVICE,
            json={"title": "Dock", "text": "spare pump on the dock"},
        )
        assert saved.status_code == 200, saved.text
        body = saved.json()
        assert body["index"] == "postgres"
        assert body["project_id"] == "service"
        doc_id = body["document_id"]
        issued = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "other", "name": "Other", "rateLimitPerMin": 100, "tokenQuota": 1000},
        )
        assert issued.status_code == 201, issued.text
        other_key = client.post(
            "/v1/mgmt/projects/other/keys",
            headers=SERVICE,
            json={"name": "rag", "scopes": ["rag"]},
        ).json()["key"]

    with psycopg.connect(postgres_url, connect_timeout=3) as conn:
        row = conn.execute(
            "SELECT project_id, chunk_text, jsonb_typeof(embedding) FROM rag_chunks WHERE document_id = %s",
            (doc_id,),
        ).fetchone()
        assert row[0] == "service"
        assert "pump" in row[1]
        assert row[2] == "array"
        extensions = {item[0] for item in conn.execute("SELECT extname FROM pg_extension").fetchall()}
        assert "vector" not in extensions

    with _client(monkeypatch, postgres_url, RAG_EMBED_BACKEND="hash") as client:
        found = client.post(
            "/v1/core/rag/query",
            headers=SERVICE,
            json={"query": "pump", "top_k": 3},
        )
        assert found.status_code == 200, found.text
        payload = found.json()
        assert payload["index"] == "postgres"
        assert payload["matches"]
        assert payload["matches"][0]["document_id"] == doc_id
        assert payload["matches"][0]["project_id"] == "service"
        assert "pump" in payload["matches"][0]["text"]
        hidden = client.get("/v1/core/rag/documents", headers={"X-API-Key": other_key})
        assert hidden.status_code == 200, hidden.text
        assert hidden.json()["documents"] == []
        missed = client.post(
            "/v1/core/rag/query",
            headers={"X-API-Key": other_key},
            json={"query": "pump"},
        )
        assert missed.json()["matches"] == []
