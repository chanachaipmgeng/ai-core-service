"""RAG on pgvector (ADR-020). Needs a Postgres with the vector extension available.

Each test gets its own database, so the extension never leaks into the shared test database
(test_ops_postgres.py checks that the default JSON backend does not install it).
Skips unless PGVECTOR_TEST_URL (or the default below) reaches a server that offers `vector`.
"""

from __future__ import annotations

import os
import uuid
from contextlib import contextmanager
from typing import Iterator
from urllib.parse import urlsplit, urlunsplit

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}
_DEFAULT = "postgresql://ai_core:ai_core@127.0.0.1:5433/ai_core"

DOCS = [
    ("Dock", "spare pump on the dock next to gate three"),
    ("Forklift", "forklift battery charging schedule for the night shift"),
    ("Safety", "helmet and vest rules in the loading area"),
    ("Pump manual", "how to prime the pump and check the pump seal"),
    ("Cafeteria", "lunch menu and opening hours of the cafeteria"),
]


@pytest.fixture()
def pgvector_url() -> Iterator[str]:
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("PGVECTOR_TEST_URL") or _DEFAULT).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3, autocommit=True)
    except Exception as exc:
        pytest.skip(f"pgvector Postgres is not reachable ({type(exc).__name__})")
    available = admin.execute("SELECT 1 FROM pg_available_extensions WHERE name = 'vector'").fetchone()
    if not available:
        admin.close()
        pytest.skip("this Postgres does not offer the vector extension")
    name = "pgv_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE DATABASE "{name}"')
    parts = urlsplit(base)
    try:
        yield urlunsplit(parts._replace(path=f"/{name}"))
    finally:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()


@contextmanager
def client(monkeypatch, url: str, **env: str) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "OPS_STORE_BACKEND": "postgres",
        "OPS_DATABASE_URL": url,
        "PROJECT_API_KEYS": "",
        "RAG_EMBED_BACKEND": "hash",
        "RAG_VECTOR_BACKEND": "pgvector",
        **env,
    }
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        with TestClient(app) as c:
            yield c
    finally:
        get_settings.cache_clear()


def _ingest(c: TestClient) -> None:
    for title, text in DOCS:
        saved = c.post("/v1/core/rag/documents", headers=SERVICE, json={"title": title, "text": text})
        assert saved.status_code == 200, saved.text


def _query(c: TestClient, text: str, top_k: int = 3) -> dict:
    found = c.post("/v1/core/rag/query", headers=SERVICE, json={"query": text, "top_k": top_k})
    assert found.status_code == 200, found.text
    return found.json()


def _vector_column(url: str) -> tuple[int, int]:
    import psycopg

    with psycopg.connect(url) as conn:
        total, filled = conn.execute(
            "SELECT COUNT(*), COUNT(embedding_vec) FROM rag_chunks"
        ).fetchone()
    return int(total), int(filled)


def test_pgvector_ranks_the_same_as_the_scan(monkeypatch, pgvector_url):
    queries = ["pump seal", "forklift battery", "helmet rules", "lunch"]
    with client(monkeypatch, pgvector_url, RAG_VECTOR_BACKEND="json") as scan:
        _ingest(scan)
        expected = {q: [m["chunk_id"] for m in _query(scan, q)["matches"]] for q in queries}
        assert _query(scan, "pump")["retrieval"] == "scan"

    # Same rows; turning pgvector on backfills the vector column (migration 1001).
    with client(monkeypatch, pgvector_url) as vec:
        assert _vector_column(pgvector_url) == (len(DOCS), len(DOCS))
        for q in queries:
            body = _query(vec, q)
            assert body["retrieval"] == "pgvector"
            assert body["index"] == "postgres"
            assert [m["chunk_id"] for m in body["matches"]] == expected[q], q
        _ingest(vec)  # new rows are written with the vector column too
        assert _vector_column(pgvector_url) == (2 * len(DOCS), 2 * len(DOCS))


def test_turning_pgvector_off_again_still_starts(monkeypatch, pgvector_url):
    with client(monkeypatch, pgvector_url) as vec:
        _ingest(vec)
    # The pgvector track is known to this code even when it is not applied, so 1001 in the
    # ledger is not mistaken for a newer schema.
    with client(monkeypatch, pgvector_url, RAG_VECTOR_BACKEND="json") as scan:
        body = _query(scan, "pump")
        assert body["retrieval"] == "scan"
        assert body["matches"][0]["title"] in {"Dock", "Pump manual"}


def test_other_projects_and_other_engines_are_not_candidates(monkeypatch, pgvector_url):
    import psycopg

    with client(monkeypatch, pgvector_url) as vec:
        _ingest(vec)
        vec.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "other", "name": "Other", "rateLimitPerMin": 100, "tokenQuota": 100000},
        )
        other_key = vec.post(
            "/v1/mgmt/projects/other/keys", headers=SERVICE, json={"name": "rag", "scopes": ["rag"]}
        ).json()["key"]
        theirs = vec.post(
            "/v1/core/rag/query", headers={"X-API-Key": other_key}, json={"query": "pump", "top_k": 5}
        )
        assert theirs.status_code == 200 and theirs.json()["matches"] == []

    with psycopg.connect(pgvector_url) as conn:
        conn.execute("UPDATE rag_chunks SET engine = 'gemini' WHERE chunk_text LIKE '%%cafeteria%%'")
    with client(monkeypatch, pgvector_url) as vec:
        body = _query(vec, "lunch menu", top_k=5)
        assert all("cafeteria" not in m["text"] for m in body["matches"])
        assert "skipped" in body.get("warning", "")


def test_pgvector_needs_the_postgres_store(monkeypatch, tmp_path):
    monkeypatch.setenv("OPS_STORE_DIR", str(tmp_path))
    with pytest.raises(RuntimeError, match="needs OPS_STORE_BACKEND=postgres"):
        with client(monkeypatch, "", OPS_STORE_BACKEND="fs"):
            pass


def test_postgres_returns_the_nearest_candidates_when_limited(monkeypatch, pgvector_url):
    from app.services.rag import cosine, embed_hash
    from app.services.rag_store import get_rag_store

    with client(monkeypatch, pgvector_url) as vec:
        _ingest(vec)
        store = get_rag_store()
        everything = store.chunks_for("service")
        for text in ["pump seal", "battery night shift", "helmet vest"]:
            vector = embed_hash(text)
            expected = sorted(everything, key=lambda c: cosine(vector, c.vector), reverse=True)[:2]
            got, skipped = store.candidates("service", everything[0].engine, vector, 2)
            assert skipped == 0
            assert [c.chunk_id for c in got] == [c.chunk_id for c in expected], text


def test_documents_copied_to_another_project_are_searchable(monkeypatch, pgvector_url):
    with client(monkeypatch, pgvector_url) as vec:
        saved = vec.post("/v1/core/rag/documents", headers=SERVICE, json={"title": "Pump", "text": "prime the pump"})
        vec.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": "other", "name": "Other", "rateLimitPerMin": 100, "tokenQuota": 100000},
        )
        copied = vec.post(
            "/v1/mgmt/copy",
            headers=SERVICE,
            json={
                "kind": "rag",
                "fromProjectId": "service",
                "toProjectId": "other",
                "ids": [saved.json()["document_id"]],
            },
        )
        assert copied.status_code == 201, copied.text
        key = vec.post(
            "/v1/mgmt/projects/other/keys", headers=SERVICE, json={"name": "r", "scopes": ["rag"]}
        ).json()["key"]
        found = vec.post(
            "/v1/core/rag/query", headers={"X-API-Key": key}, json={"query": "pump", "top_k": 3}
        ).json()
        assert found["retrieval"] == "pgvector"
        assert [m["title"] for m in found["matches"]] == ["Pump"]
    assert _vector_column(pgvector_url) == (2, 2)
