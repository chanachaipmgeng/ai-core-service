"""Project-scoped training images and face gallery. Bytes stay off the ops document."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app.core.settings import get_settings
from app.main import app
from app.ops.artifacts import S3ArtifactStore, set_artifact_override
from app.ops.migrate import discover

SERVICE = {"X-API-Key": "test-mgmt-key"}
PNG = b"\x89PNG\r\n\x1a\nops-image"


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
        "PROJECT_API_KEYS": "",
        "REGISTRY_BACKEND": "mock",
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
    error = detail.get("error", detail)
    return error["code"]


def _create(client: TestClient, project_id: str) -> None:
    response = client.post(
        "/v1/mgmt/projects",
        headers=SERVICE,
        json={"projectId": project_id, "name": project_id, "rateLimitPerMin": 100, "tokenQuota": 1000},
    )
    assert response.status_code == 201, response.text


def _upload(
    client: TestClient, project_id: str, kind: str, name: str = "frame.png", label: str = "", data: bytes = PNG
):
    return client.post(
        "/v1/mgmt/media",
        headers=SERVICE,
        data={"projectId": project_id, "kind": kind, "label": label},
        files={"file": (name, data, "image/png")},
    )


def test_schema_media_table_has_no_file_bytes():
    # Every migration, so a later file cannot add file bytes or a vector column either.
    sql = "\n".join(m.sql for m in discover()).lower()
    assert "create table if not exists media_images" in sql
    assert "create table if not exists rag_documents" in sql
    assert "create table if not exists rag_chunks" in sql
    assert "embedding jsonb" in sql
    assert "bytea" not in sql
    assert "vector" not in sql


def test_upload_list_isolated_by_project_and_kind(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client, "acme")
        _create(client, "beta")
        dataset = _upload(client, "acme", "dataset", label="helmet")
        assert dataset.status_code == 201, dataset.text
        body = dataset.json()
        assert body["projectId"] == "acme"
        assert body["kind"] == "dataset"
        assert body["label"] == "helmet"
        assert body["storageUri"].startswith("mock://blobs/")
        assert body["sha256"]
        assert "bytes" in body and isinstance(body["bytes"], int)
        gallery = _upload(client, "acme", "gallery", name="face.png", label="Person A")
        assert gallery.status_code == 201, gallery.text
        other = _upload(client, "beta", "dataset", name="other.png")
        assert other.status_code == 201, other.text

        listed = client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "acme", "kind": "dataset"})
        assert listed.status_code == 200, listed.text
        payload = listed.json()
        assert [item["imageId"] for item in payload["items"]] == [body["imageId"]]
        assert payload["artifactBackend"] == "mock"
        assert "not the product face gallery" in payload["note"]
        assert "Face lab gallery stays in the browser" in payload["note"]

        faces = client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "acme", "kind": "gallery"})
        assert [item["label"] for item in faces.json()["items"]] == ["Person A"]
        beta = client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "beta", "kind": "dataset"})
        assert [item["imageId"] for item in beta.json()["items"]] == [other.json()["imageId"]]

        hidden = client.get(
            f"/v1/mgmt/media/{body['imageId']}",
            headers=SERVICE,
            params={"project_id": "beta"},
        )
        assert hidden.status_code == 404
        content = client.get(
            f"/v1/mgmt/media/{body['imageId']}/content",
            headers=SERVICE,
            params={"project_id": "acme"},
        )
        assert content.status_code == 200
        assert content.content == PNG
        leaked = client.get(
            f"/v1/mgmt/media/{body['imageId']}/content",
            headers=SERVICE,
            params={"project_id": "beta"},
        )
        assert leaked.status_code == 404
        usage = client.get("/v1/mgmt/usage", headers=SERVICE, params={"project_id": "acme"})
        assert usage.json()["items"] == [
            {"projectId": "acme", "requests": 0, "tokens": 0, "avgLatencyMs": 0, "errors": 0}
        ]


def test_rejects_non_image_unknown_project_and_kind(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        _create(client, "acme")
        missing = _upload(client, "nope", "dataset")
        assert missing.status_code == 404
        bad_kind = _upload(client, "acme", "enroll")
        assert bad_kind.status_code == 400
        assert _code(bad_kind) == "bad_request"
        text = client.post(
            "/v1/mgmt/media",
            headers=SERVICE,
            data={"projectId": "acme", "kind": "gallery"},
            files={"file": ("notes.txt", b"hello", "text/plain")},
        )
        assert text.status_code == 400
        empty = client.post(
            "/v1/mgmt/media",
            headers=SERVICE,
            data={"projectId": "acme", "kind": "dataset"},
            files={"file": ("frame.png", b"", "image/png")},
        )
        assert empty.status_code == 400
        denied = client.get("/v1/mgmt/media", params={"project_id": "acme"})
        assert denied.status_code == 401


def test_fs_writes_blob_and_keeps_bytes_out_of_ops_json(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    registry = tmp_path / "registry"
    ops = tmp_path / "ops"
    with mgmt_client(
        monkeypatch,
        REGISTRY_BACKEND="fs",
        REGISTRY_DATA_DIR=str(registry),
        OPS_STORE_BACKEND="fs",
        OPS_STORE_DIR=str(ops),
    ) as client:
        _create(client, "acme")
        uploaded = _upload(client, "acme", "gallery", label="Ada")
        assert uploaded.status_code == 201, uploaded.text
        digest = uploaded.json()["sha256"]
        blob = registry / "blobs" / digest
        assert blob.read_bytes() == PNG
        assert uploaded.json()["storageUri"] == f"file://{blob.resolve()}"
        assert not (registry / "index.json").exists()
        document = (ops / "ops.json").read_text(encoding="utf-8")
        assert digest in document
        assert "Ada" in document
        assert PNG.decode("latin1") not in document
        image_id = uploaded.json()["imageId"]

    with mgmt_client(
        monkeypatch,
        REGISTRY_BACKEND="fs",
        REGISTRY_DATA_DIR=str(registry),
        OPS_STORE_BACKEND="fs",
        OPS_STORE_DIR=str(ops),
    ) as client:
        listed = client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "acme", "kind": "gallery"})
        assert [item["imageId"] for item in listed.json()["items"]] == [image_id]
        content = client.get(
            f"/v1/mgmt/media/{image_id}/content",
            headers=SERVICE,
            params={"project_id": "acme"},
        )
        assert content.content == PNG
        removed = client.delete(
            f"/v1/mgmt/media/{image_id}",
            headers=SERVICE,
            params={"project_id": "acme"},
        )
        assert removed.status_code == 200
        assert removed.json()["bytesKept"] is True
        assert blob.read_bytes() == PNG
        gone = client.get("/v1/mgmt/media", headers=SERVICE, params={"project_id": "acme", "kind": "gallery"})
        assert gone.json()["items"] == []


class _FakeBody:
    def __init__(self, data: bytes) -> None:
        self._data = data

    def read(self) -> bytes:
        return self._data


class FakeS3:
    def __init__(self) -> None:
        self.objects: dict[tuple[str, str], bytes] = {}

    def head_bucket(self, Bucket: str) -> None:  # noqa: N803
        return None

    def put_object(self, Bucket: str, Key: str, Body: bytes) -> None:  # noqa: N803
        self.objects[(Bucket, Key)] = Body

    def get_object(self, Bucket: str, Key: str) -> dict:  # noqa: N803
        return {"Body": _FakeBody(self.objects[(Bucket, Key)])}


def test_s3_put_uses_registry_blob_key(monkeypatch: pytest.MonkeyPatch):
    fake = FakeS3()
    set_artifact_override(
        S3ArtifactStore(
            endpoint="http://minio:9000",
            bucket="ai-core-registry",
            access_key="x",
            secret_key="y",
            client=fake,
        )
    )
    with mgmt_client(monkeypatch, REGISTRY_BACKEND="s3") as client:
        _create(client, "acme")
        uploaded = _upload(client, "acme", "dataset", name="train.jpg", label="vest")
        assert uploaded.status_code == 201, uploaded.text
        digest = uploaded.json()["sha256"]
        assert uploaded.json()["storageUri"] == f"s3://ai-core-registry/blobs/{digest}"
        assert fake.objects[("ai-core-registry", f"blobs/{digest}")] == PNG
        content = client.get(
            f"/v1/mgmt/media/{uploaded.json()['imageId']}/content",
            headers=SERVICE,
            params={"project_id": "acme"},
        )
        assert content.content == PNG
