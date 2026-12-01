"""Annotate round trip (ADR-019): export a staged dataset, import the labeled zip back."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

KEY = {"X-API-Key": "test-registry-key"}


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


UNLABELED = make_zip({"images/train/a.jpg": b"jpg-a", "images/train/b.jpg": b"jpg-b"})
LABELED = make_zip(
    {
        "data.yaml": b"names: [helmet]\n",
        "images/train/a.jpg": b"jpg-a",
        "images/train/b.jpg": b"jpg-b",
        "labels/train/a.txt": b"0 0.5 0.5 0.2 0.2\n",
        "labels/train/b.txt": b"0 0.4 0.4 0.1 0.1\n",
    }
)


def _client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, backend: str, **env: str) -> Iterator[TestClient]:
    monkeypatch.setenv("DATASET_STAGE_DIR", str(tmp_path / "datasets"))
    monkeypatch.setenv("REGISTRY_BACKEND", backend)
    monkeypatch.setenv("REGISTRY_DATA_DIR", str(tmp_path / "registry"))
    monkeypatch.setenv("CORE_API_KEYS", "test-registry-key")
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    from app.core.settings import get_settings
    from app.services.registry.datasets import reset_dataset_stager
    from app.services.registry.store import reset_store_cache

    get_settings.cache_clear()
    reset_store_cache()
    reset_dataset_stager()
    from app.main import app

    with TestClient(app) as c:
        yield c
    get_settings.cache_clear()
    reset_store_cache()
    reset_dataset_stager()


@pytest.fixture()
def fs_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    yield from _client(
        monkeypatch, tmp_path, "fs", ANNOTATE_EDITOR_URL="https://cvat.example.internal/projects/3"
    )


@pytest.fixture()
def mock_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    yield from _client(monkeypatch, tmp_path, "mock")


def stage(c: TestClient, data: bytes = UNLABELED) -> dict:
    resp = c.post("/v1/datasets/stage", headers=KEY, files={"file": ("ppe.zip", data, "application/zip")})
    assert resp.status_code == 201, resp.text
    return resp.json()


def import_zip(c: TestClient, dataset_id: str, data: bytes, **form: str):
    return c.post(
        f"/v1/datasets/{dataset_id}/import",
        headers=KEY,
        files={"file": ("labeled.zip", data, "application/zip")},
        data=form,
    )


def test_round_trip_keeps_the_uri_and_replaces_the_tree(fs_client: TestClient):
    staged = stage(fs_client)
    dataset_id = staged["datasetId"]

    info = fs_client.get(f"/v1/datasets/{dataset_id}", headers=KEY).json()
    assert info["revision"] == 1
    assert info["datasetUri"] == staged["datasetUri"]
    assert info["files"] == 2
    assert info["editorUrl"] == "https://cvat.example.internal/projects/3"

    exported = fs_client.get(f"/v1/datasets/{dataset_id}/export", headers=KEY)
    assert exported.status_code == 200
    assert exported.headers["content-type"] == "application/zip"
    assert exported.headers["x-dataset-revision"] == "1"
    assert f"dataset-{dataset_id}-r1.zip" in exported.headers["content-disposition"]
    with zipfile.ZipFile(io.BytesIO(exported.content)) as zf:
        assert sorted(zf.namelist()) == ["images/train/a.jpg", "images/train/b.jpg"]

    resp = import_zip(fs_client, dataset_id, LABELED, expectedRevision="1")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["datasetUri"] == staged["datasetUri"]
    assert body["revision"] == 2
    assert body["source"] == "import"
    assert body["files"] == 5

    tree = Path(staged["datasetUri"].removeprefix("file://"))
    assert (tree / "labels/train/a.txt").read_bytes() == b"0 0.5 0.5 0.2 0.2\n"
    assert (tree / "data.yaml").is_file()
    stage_root = tree.parent
    assert sorted(p.name for p in stage_root.iterdir()) == ["data", "stage.json"]

    again = fs_client.get(f"/v1/datasets/{dataset_id}/export", headers=KEY)
    assert again.headers["x-dataset-revision"] == "2"
    with zipfile.ZipFile(io.BytesIO(again.content)) as zf:
        assert "labels/train/b.txt" in zf.namelist()

    # The URI still works for train after the import.
    job = fs_client.post(
        "/v1/train/jobs",
        headers=KEY,
        json={"modelKey": "yolov8n", "datasetUri": staged["datasetUri"], "epochs": 1},
    )
    assert job.status_code == 201, job.text


def test_import_drops_files_missing_from_the_labeled_zip(fs_client: TestClient):
    staged = stage(fs_client)
    resp = import_zip(fs_client, staged["datasetId"], make_zip({"images/train/a.jpg": b"jpg-a"}))
    assert resp.status_code == 200
    tree = Path(staged["datasetUri"].removeprefix("file://"))
    assert not (tree / "images/train/b.jpg").exists()


def test_stale_revision_is_409_and_leaves_the_tree(fs_client: TestClient):
    staged = stage(fs_client)
    dataset_id = staged["datasetId"]
    assert import_zip(fs_client, dataset_id, LABELED, expectedRevision="1").status_code == 200

    stale = import_zip(fs_client, dataset_id, UNLABELED, expectedRevision="1")
    assert stale.status_code == 409
    assert stale.json()["detail"]["error"]["code"] == "conflict"
    tree = Path(staged["datasetUri"].removeprefix("file://"))
    assert (tree / "labels/train/a.txt").is_file()
    assert fs_client.get(f"/v1/datasets/{dataset_id}", headers=KEY).json()["revision"] == 2


def test_bad_zip_is_400_and_leaves_the_tree(fs_client: TestClient):
    staged = stage(fs_client)
    dataset_id = staged["datasetId"]
    assert import_zip(fs_client, dataset_id, b"not a zip").status_code == 400
    assert import_zip(fs_client, dataset_id, make_zip({})).status_code == 400
    tree = Path(staged["datasetUri"].removeprefix("file://"))
    assert (tree / "images/train/a.jpg").is_file()
    assert sorted(p.name for p in tree.parent.iterdir()) == ["data", "ppe.zip", "stage.json"]
    assert fs_client.get(f"/v1/datasets/{dataset_id}", headers=KEY).json()["revision"] == 1


def test_zip_over_the_extract_cap_is_refused(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for c in _client(monkeypatch, tmp_path, "fs", DATASET_MAX_EXTRACT_BYTES="64"):
        big = make_zip({"images/a.jpg": b"x" * 65})
        resp = c.post("/v1/datasets/stage", headers=KEY, files={"file": ("big.zip", big, "application/zip")})
        assert resp.status_code == 400
        assert "DATASET_MAX_EXTRACT_BYTES" in resp.text

        staged = stage(c, make_zip({"a.jpg": b"x"}))
        assert import_zip(c, staged["datasetId"], big).status_code == 400


def test_traversal_entries_stay_inside_the_tree(fs_client: TestClient):
    staged = stage(fs_client)
    evil = make_zip({"../../escape.txt": b"x", "/abs.txt": b"y", "labels/ok.txt": b"0"})
    assert import_zip(fs_client, staged["datasetId"], evil).status_code == 200
    tree = Path(staged["datasetUri"].removeprefix("file://"))
    stage_root = tree.parent.parent
    assert not (stage_root / "escape.txt").exists()
    assert not (stage_root.parent / "escape.txt").exists()
    assert (tree / "labels/ok.txt").is_file()


def test_file_tree_stage_ignores_absolute_paths(fs_client: TestClient, tmp_path: Path):
    outside = tmp_path / "outside.txt"
    resp = fs_client.post(
        "/v1/datasets/stage",
        headers=KEY,
        files=[("files", ("a", b"abs", "text/plain")), ("files", ("b", b"ok", "text/plain"))],
        data={"relativePaths": f"{outside},labels/b.txt"},
    )
    assert resp.status_code == 201, resp.text
    assert not outside.exists()
    tree = Path(resp.json()["datasetUri"].removeprefix("file://"))
    assert (tree / "labels/b.txt").is_file()


@pytest.mark.parametrize("dataset_id", ["..", "../../etc", "/tmp", "abc", "0123456789ab/..", ""])
def test_stager_rejects_path_like_ids(tmp_path: Path, dataset_id: str):
    from app.services.registry.datasets import DatasetNotFound, DatasetStager

    stager = DatasetStager(str(tmp_path / "datasets"))
    (tmp_path / "datasets" / "..").mkdir(exist_ok=True)
    for call in (stager.get, stager.export_zip):
        with pytest.raises(DatasetNotFound):
            call(dataset_id)
    with pytest.raises(DatasetNotFound):
        stager.import_zip(dataset_id, LABELED)


@pytest.mark.parametrize("dataset_id", ["nothere12345", "ABCDEF123456", "x" * 12, "%2E%2E"])
def test_unknown_or_malformed_ids_are_404(fs_client: TestClient, dataset_id: str):
    assert fs_client.get(f"/v1/datasets/{dataset_id}", headers=KEY).status_code == 404
    assert fs_client.get(f"/v1/datasets/{dataset_id}/export", headers=KEY).status_code == 404
    assert import_zip(fs_client, dataset_id, LABELED).status_code == 404


def test_raw_file_stage_cannot_round_trip(fs_client: TestClient):
    resp = fs_client.post(
        "/v1/datasets/stage", headers=KEY, files={"file": ("labels.txt", b"0 0.5", "text/plain")}
    )
    dataset_id = resp.json()["datasetId"]
    assert fs_client.get(f"/v1/datasets/{dataset_id}", headers=KEY).status_code == 200
    assert fs_client.get(f"/v1/datasets/{dataset_id}/export", headers=KEY).status_code == 409
    assert import_zip(fs_client, dataset_id, LABELED).status_code == 409


def test_mock_backend_keeps_its_uri(mock_client: TestClient):
    staged = stage(mock_client)
    assert staged["datasetUri"].startswith("mock://datasets/")
    body = import_zip(mock_client, staged["datasetId"], LABELED).json()
    assert body["datasetUri"] == staged["datasetUri"]
    assert body["editorUrl"] is None


def test_dataset_staged_before_metadata_still_round_trips(fs_client: TestClient):
    staged = stage(fs_client)
    tree = Path(staged["datasetUri"].removeprefix("file://"))
    (tree.parent / "stage.json").unlink()  # as an older build left it

    info = fs_client.get(f"/v1/datasets/{staged['datasetId']}", headers=KEY).json()
    assert info["datasetUri"] == staged["datasetUri"]
    assert info["revision"] == 1
    body = import_zip(fs_client, staged["datasetId"], LABELED).json()
    assert body["datasetUri"] == staged["datasetUri"]
    assert json.loads((tree.parent / "stage.json").read_text())["revision"] == 2


def test_editor_url_must_be_http(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    for c in _client(monkeypatch, tmp_path, "fs", ANNOTATE_EDITOR_URL="javascript:alert(1)"):
        staged = stage(c)
        assert c.get(f"/v1/datasets/{staged['datasetId']}", headers=KEY).json()["editorUrl"] is None


def test_round_trip_needs_the_key(fs_client: TestClient):
    staged = stage(fs_client)
    assert fs_client.get(f"/v1/datasets/{staged['datasetId']}/export").status_code == 401


def test_cross_origin_browser_can_read_the_export_headers(fs_client: TestClient):
    staged = stage(fs_client)
    resp = fs_client.get(
        f"/v1/datasets/{staged['datasetId']}/export",
        headers={**KEY, "Origin": "http://127.0.0.1:8092"},
    )
    exposed = {h.strip().lower() for h in resp.headers["access-control-expose-headers"].split(",")}
    assert {"content-disposition", "x-dataset-revision"} <= exposed
