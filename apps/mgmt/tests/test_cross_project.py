"""Cross-project copy on /v1/mgmt/copy (ADR-020): service key only, all-or-nothing."""

from __future__ import annotations

import json
import os
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}
ALPHA = {"X-API-Key": "alpha-secret"}
BETA = {"X-API-Key": "beta-secret"}
PNG = b"\x89PNG\r\n\x1a\ncross-project"


def _keys() -> str:
    return json.dumps(
        [
            {"project_id": "alpha", "key": "alpha-secret", "rate_limit_per_min": 1000, "token_quota": 100000},
            {"project_id": "beta", "key": "beta-secret", "rate_limit_per_min": 1000, "token_quota": 100000},
        ]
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
        "RAG_EMBED_BACKEND": "hash",
    }
    values.update(env)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    with TestClient(app) as client:
        yield client


def _code(response) -> str:
    body = response.json()
    detail = body.get("detail", body)
    return detail.get("error", detail)["code"]


def _create(client: TestClient, *project_ids: str) -> None:
    for project_id in project_ids:
        response = client.post(
            "/v1/mgmt/projects",
            headers=SERVICE,
            json={"projectId": project_id, "name": project_id, "rateLimitPerMin": 100, "tokenQuota": 1000},
        )
        assert response.status_code in (201, 409), response.text


def _upload(client: TestClient, project_id: str, label: str = "helmet") -> dict:
    _create(client, project_id)
    response = client.post(
        "/v1/mgmt/media",
        headers=SERVICE,
        data={"projectId": project_id, "kind": "dataset", "label": label},
        files={"file": ("frame.png", PNG, "image/png")},
    )
    assert response.status_code == 201, response.text
    return response.json()


def _ingest(client: TestClient, headers: dict, text: str, title: str = "Dock") -> str:
    response = client.post("/v1/core/rag/documents", headers=headers, json={"title": title, "text": text})
    assert response.status_code == 200, response.text
    return response.json()["document_id"]


def _copy(client: TestClient, headers: dict = SERVICE, **body):
    return client.post("/v1/mgmt/copy", headers=headers, json=body)


def test_media_copy_points_at_the_same_blob(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client, "media-a", "media-b")
        source = _upload(client, "media-a")
        response = _copy(client, kind="media", fromProjectId="media-a", toProjectId="media-b", ids=[source["imageId"]])
        assert response.status_code == 201, response.text
        body = response.json()
        assert body["copied"] == 1
        item = body["items"][0]
        assert item["sourceId"] == source["imageId"]
        assert item["id"] != source["imageId"]
        assert item["sha256"] == source["sha256"]

        copied = client.get(f"/v1/mgmt/media/{item['id']}", headers=SERVICE, params={"project_id": "media-b"}).json()
        assert copied["projectId"] == "media-b"
        assert copied["sha256"] == source["sha256"]
        assert copied["storageUri"] == source["storageUri"]
        assert copied["label"] == "helmet"
        assert copied["kind"] == "dataset"
        assert copied["bytes"] == source["bytes"]
        content = client.get(f"/v1/mgmt/media/{item['id']}/content", headers=SERVICE, params={"project_id": "media-b"})
        assert content.content == PNG

        # The source is untouched, and the two rows are independent.
        assert len(client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "media-a"}).json()["items"]) == 1
        client.delete(f"/v1/mgmt/media/{item['id']}", headers=SERVICE, params={"project_id": "media-b"})
        still = client.get(f"/v1/mgmt/media/{source['imageId']}", headers=SERVICE, params={"project_id": "media-a"})
        assert still.status_code == 200

        audit = client.get("/v1/mgmt/audit", headers=SERVICE, params={"project_id": "media-b"}).json()["items"]
        row = next(r for r in audit if r["path"] == "/v1/mgmt/copy")
        assert '"fromProjectId": "media-a"' in row["input"]
        assert source["imageId"] in row["input"]


def test_rag_copy_is_queryable_by_the_target_key_only(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        doc_id = _ingest(client, ALPHA, "spare pump on the dock. " * 40)
        before = client.get("/v1/core/rag/documents", headers=ALPHA).json()["documents"][0]
        assert before["chunks"] >= 1

        response = _copy(client, kind="rag", fromProjectId="alpha", toProjectId="beta", ids=[doc_id])
        assert response.status_code == 201, response.text
        new_id = response.json()["items"][0]["id"]
        assert new_id != doc_id
        assert response.json()["items"][0]["chunks"] == before["chunks"]

        beta_docs = client.get("/v1/core/rag/documents", headers=BETA).json()["documents"]
        assert [d["document_id"] for d in beta_docs] == [new_id]
        assert beta_docs[0]["title"] == "Dock"
        assert beta_docs[0]["chunks"] == before["chunks"]
        found = client.post("/v1/core/rag/query", headers=BETA, json={"query": "pump", "top_k": 3}).json()
        assert found["matches"] and found["matches"][0]["document_id"] == new_id
        assert found["matches"][0]["project_id"] == "beta"

        # Each project key still sees only its own rows: the other id is 404.
        assert client.delete(f"/v1/core/rag/documents/{doc_id}", headers=BETA).status_code == 404
        assert client.delete(f"/v1/core/rag/documents/{new_id}", headers=ALPHA).status_code == 404
        # Deleting the copy leaves the source.
        assert client.delete(f"/v1/core/rag/documents/{new_id}", headers=BETA).status_code == 200
        alpha_docs = client.get("/v1/core/rag/documents", headers=ALPHA).json()["documents"]
        assert [d["document_id"] for d in alpha_docs] == [doc_id]
        assert client.post("/v1/core/rag/query", headers=ALPHA, json={"query": "pump"}).json()["matches"]


def test_project_keys_cannot_copy(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        doc_id = _ingest(client, ALPHA, "pump")
        for headers in (ALPHA, BETA, {}):
            response = _copy(client, headers, kind="rag", fromProjectId="alpha", toProjectId="beta", ids=[doc_id])
            assert response.status_code == 401
        assert client.get("/v1/core/rag/documents", headers=BETA).json()["documents"] == []


def test_one_missing_id_copies_nothing(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        good = _upload(client, "media-a")["imageId"]
        beta_own = _upload(client, "media-b")["imageId"]
        response = _copy(
            client, kind="media", fromProjectId="media-a", toProjectId="media-b", ids=[good, "m_missing0000", beta_own]
        )
        assert response.status_code == 404
        assert _code(response) == "not_found"
        message = response.json()["detail"]["error"]["message"]
        assert "m_missing0000" in message and beta_own in message and good not in message
        assert len(client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "media-b"}).json()["items"]) == 1

        doc_id = _ingest(client, ALPHA, "pump")
        response = _copy(client, kind="rag", fromProjectId="alpha", toProjectId="beta", ids=[doc_id, "nope"])
        assert response.status_code == 404
        assert client.get("/v1/core/rag/documents", headers=BETA).json()["documents"] == []


@pytest.mark.parametrize(
    "body, status, code",
    [
        ({"kind": "jobs", "fromProjectId": "alpha", "toProjectId": "beta", "ids": ["x"]}, 400, "bad_request"),
        ({"kind": "media", "fromProjectId": "alpha", "toProjectId": "alpha", "ids": ["x"]}, 400, "bad_request"),
        ({"kind": "media", "fromProjectId": "alpha", "toProjectId": "beta", "ids": []}, 400, "bad_request"),
        ({"kind": "media", "fromProjectId": "alpha", "toProjectId": "beta", "ids": [1]}, 400, "bad_request"),
        ({"kind": "media", "fromProjectId": "alpha", "ids": ["x"]}, 400, "bad_request"),
        (
            {"kind": "media", "fromProjectId": "alpha", "toProjectId": "beta", "ids": [f"m{i}" for i in range(101)]},
            400,
            "bad_request",
        ),
        ({"kind": "media", "fromProjectId": "alpha", "toProjectId": "ghost", "ids": ["x"]}, 404, "not_found"),
        ({"kind": "media", "fromProjectId": "../x", "toProjectId": "beta", "ids": ["x"]}, 400, "bad_request"),
        ([], 400, "bad_request"),
    ],
)
def test_bad_requests(monkeypatch: pytest.MonkeyPatch, body, status: int, code: str):
    with mgmt_client(monkeypatch) as client:
        response = client.post("/v1/mgmt/copy", headers=SERVICE, json=body)
        assert response.status_code == status, response.text
        assert _code(response) == code


def test_invalid_json_is_400(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        response = client.post(
            "/v1/mgmt/copy", headers={**SERVICE, "Content-Type": "application/json"}, content=b"{nope"
        )
        assert response.status_code == 400


def test_duplicate_ids_copy_once(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client, "media-a", "media-b")
        image_id = _upload(client, "media-a")["imageId"]
        response = _copy(client, kind="media", fromProjectId="media-a", toProjectId="media-b", ids=[image_id, image_id])
        assert response.json()["copied"] == 1


def test_target_capacity_is_checked_first(monkeypatch: pytest.MonkeyPatch):
    import app.services.project_copy as project_copy

    monkeypatch.setattr(project_copy, "MEDIA_CAP", 2)
    with mgmt_client(monkeypatch, RAG_MAX_CHUNKS_PER_PROJECT="1") as client:
        ids = [_upload(client, "media-a")["imageId"] for _ in range(2)]
        _upload(client, "media-b")
        response = _copy(client, kind="media", fromProjectId="media-a", toProjectId="media-b", ids=ids)
        assert response.status_code == 413
        assert len(client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "media-b"}).json()["items"]) == 1

        # One chunk per project: beta already holds its one, so copying alpha's is refused.
        own = _ingest(client, BETA, "valve on line two")
        docs = [_ingest(client, ALPHA, "pump 0")]
        response = _copy(client, kind="rag", fromProjectId="alpha", toProjectId="beta", ids=docs)
        assert response.status_code == 413
        kept = client.get("/v1/core/rag/documents", headers=BETA).json()["documents"]
        assert [row["document_id"] for row in kept] == [own]


def test_fs_copy_survives_a_restart(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    env = {"OPS_STORE_BACKEND": "fs", "OPS_STORE_DIR": str(tmp_path / "ops"), "REGISTRY_BACKEND": "fs",
           "REGISTRY_DATA_DIR": str(tmp_path / "registry")}
    with mgmt_client(monkeypatch, **env) as client:
        _create(client, "media-a", "media-b")
        image = _upload(client, "media-a")
        doc_id = _ingest(client, ALPHA, "spare pump on the dock")
        media = _copy(client, kind="media", fromProjectId="media-a", toProjectId="media-b", ids=[image["imageId"]])
        rag = _copy(client, kind="rag", fromProjectId="alpha", toProjectId="beta", ids=[doc_id])
        media_id = media.json()["items"][0]["id"]
        rag_id = rag.json()["items"][0]["id"]
    with mgmt_client(monkeypatch, **env) as client:
        row = client.get(f"/v1/mgmt/media/{media_id}", headers=SERVICE, params={"project_id": "media-b"})
        assert row.status_code == 200 and row.json()["sha256"] == image["sha256"]
        found = client.post("/v1/core/rag/query", headers=BETA, json={"query": "pump"}).json()
        assert found["matches"][0]["document_id"] == rag_id


def test_media_needs_store_projects_but_rag_takes_env_projects(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        image_id = _upload(client, "media-a")["imageId"]
        response = _copy(client, kind="media", fromProjectId="media-a", toProjectId="beta", ids=[image_id])
        assert response.status_code == 404
        assert "ops store" in response.json()["detail"]["error"]["message"]

        _create(client, "media-b")
        doc_id = _ingest(client, ALPHA, "pump")
        response = _copy(client, kind="rag", fromProjectId="alpha", toProjectId="media-b", ids=[doc_id])
        assert response.status_code == 201, response.text


@pytest.fixture()
def postgres_url() -> Iterator[str]:
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core").strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3)
    except Exception as exc:
        pytest.skip(f"Postgres is not reachable ({type(exc).__name__}); set OPS_DATABASE_URL to run this.")
    schema = "ops_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    admin.commit()
    admin.close()
    joiner = "&" if "?" in base else "?"
    try:
        yield f"{base}{joiner}options=-csearch_path%3D{schema}"
    finally:
        admin = psycopg.connect(base, connect_timeout=3)
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.commit()
        admin.close()


def test_postgres_copy_survives_a_restart(monkeypatch: pytest.MonkeyPatch, postgres_url: str):
    env = {"OPS_STORE_BACKEND": "postgres", "OPS_DATABASE_URL": postgres_url}
    with mgmt_client(monkeypatch, **env) as client:
        _create(client, "media-a", "media-b")
        image = _upload(client, "media-a")
        doc_id = _ingest(client, ALPHA, "spare pump on the dock. " * 30)
        media = _copy(client, kind="media", fromProjectId="media-a", toProjectId="media-b", ids=[image["imageId"]])
        rag = _copy(client, kind="rag", fromProjectId="alpha", toProjectId="beta", ids=[doc_id])
        assert media.status_code == 201 and rag.status_code == 201, (media.text, rag.text)
        media_id = media.json()["items"][0]["id"]
        rag_id = rag.json()["items"][0]["id"]
    with mgmt_client(monkeypatch, **env) as client:
        row = client.get(f"/v1/mgmt/media/{media_id}", headers=SERVICE, params={"project_id": "media-b"})
        assert row.status_code == 200 and row.json()["sha256"] == image["sha256"]
        docs = client.get("/v1/core/rag/documents", headers=BETA).json()
        assert docs["index"] == "postgres"
        assert [d["document_id"] for d in docs["documents"]] == [rag_id]
        found = client.post("/v1/core/rag/query", headers=BETA, json={"query": "pump"}).json()
        assert found["matches"][0]["document_id"] == rag_id
        assert client.get("/v1/core/rag/documents", headers=ALPHA).json()["documents"][0]["document_id"] == doc_id
