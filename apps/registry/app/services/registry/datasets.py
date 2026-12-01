"""Thin dataset stage helper — multipart zip / YOLO dir → pullable datasetUri.

Annotate round trip (ADR-019): export the staged ``data/`` tree as a zip for an external
editor (CVAT, Label Studio), then import the labeled zip back under the same ``datasetUri``.
Core has no editor, no version history, and no RBAC: an import replaces ``data/`` and bumps
``revision``.

Layout under the stage root::

    {datasetId}/stage.json   metadata (datasetUri, revision, timestamps)
    {datasetId}/data/        the tree a train job reads (zip and file-tree stages)
    {datasetId}/<upload>     the original upload (a zip, or one raw blob)
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import uuid
import zipfile
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

META_NAME = "stage.json"
DATA_DIR = "data"
DATASET_ID = re.compile(r"[0-9a-f]{12}")
DEFAULT_MAX_EXTRACT_BYTES = 2 * 1024 * 1024 * 1024


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class DatasetNotFound(LookupError):
    """No staged dataset with that id."""


class DatasetConflict(RuntimeError):
    """The request does not fit the dataset's current state (revision, or no data tree)."""


@dataclass
class StageResult:
    datasetId: str
    datasetUri: str
    bytes: int
    path: str | None = None
    createdAt: str | None = None
    revision: int = 1
    updatedAt: str | None = None
    source: str = "stage"
    files: int | None = None


def _tree_stats(root: Path) -> tuple[int, int]:
    files = [p for p in root.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def _extract_zip(source: Path, target: Path, max_bytes: int) -> None:
    """Unpack ``source`` into ``target``. zipfile drops absolute and ``..`` parts itself."""
    try:
        with zipfile.ZipFile(source) as zf:
            declared = sum(info.file_size for info in zf.infolist())
            if declared > max_bytes:
                raise ValueError(
                    f"Zip unpacks to {declared} bytes, above DATASET_MAX_EXTRACT_BYTES ({max_bytes})"
                )
            zf.extractall(target)
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid zip archive") from exc


class DatasetStager:
    def __init__(
        self,
        stage_dir: str,
        *,
        backend: str = "fs",
        max_extract_bytes: int = DEFAULT_MAX_EXTRACT_BYTES,
        editor_url: str = "",
    ) -> None:
        self.root = Path(stage_dir)
        self.backend = (backend or "fs").strip().lower()
        self.max_extract_bytes = int(max_extract_bytes)
        url = (editor_url or "").strip()
        self.editor_url = url if url.lower().startswith(("http://", "https://")) else ""
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------ stage

    def stage_bytes(self, data: bytes, *, filename: str | None = None) -> StageResult:
        if not data:
            raise ValueError("Empty dataset upload")
        dataset_id = uuid.uuid4().hex[:12]
        created = _utcnow()
        with self._lock:
            dest = self.root / dataset_id
            dest.mkdir(parents=True, exist_ok=True)
            name = Path(filename or "dataset.bin").name or "dataset.bin"
            if name == META_NAME:
                name = "dataset.json"
            files: int | None = None
            if name.lower().endswith(".zip"):
                zip_path = dest / name
                zip_path.write_bytes(data)
                extract_dir = dest / DATA_DIR
                extract_dir.mkdir(parents=True, exist_ok=True)
                try:
                    _extract_zip(zip_path, extract_dir, self.max_extract_bytes)
                except ValueError:
                    shutil.rmtree(dest, ignore_errors=True)
                    raise
                # Prefer extracted tree as the train URI
                uri_path = extract_dir
                files, size = _tree_stats(extract_dir)
            else:
                # Treat as a single file or raw YOLO payload
                out = dest / name
                out.write_bytes(data)
                uri_path = dest
                size = len(data)

            if self.backend == "mock":
                digest = hashlib.sha256(data).hexdigest()[:16]
                uri = f"mock://datasets/{dataset_id}/{digest}"
            else:
                uri = f"file://{uri_path.resolve()}"

            result = StageResult(
                datasetId=dataset_id,
                datasetUri=uri,
                bytes=int(size),
                path=str(uri_path),
                createdAt=created,
                updatedAt=created,
                files=files,
            )
            self._write_meta(dest, result)
            return result

    def stage_files(self, files: list[tuple[str, bytes]]) -> StageResult:
        """Stage a YOLO-like directory from multiple multipart files (relative names)."""
        if not files:
            raise ValueError("At least one file is required")
        dataset_id = uuid.uuid4().hex[:12]
        created = _utcnow()
        with self._lock:
            dest = self.root / dataset_id / DATA_DIR
            dest.mkdir(parents=True, exist_ok=True)
            total = 0
            count = 0
            for rel, blob in files:
                safe = Path(rel).name
                if not safe or safe in {".", ".."}:
                    continue
                # Allow simple subdirs like images/train.jpg via sanitized parts
                parts = [p for p in Path(rel).parts if p not in {".", "..", ""} and p != Path(rel).anchor]
                if not parts:
                    continue
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
                total += len(blob)
                count += 1
            if total == 0:
                shutil.rmtree(dest.parent, ignore_errors=True)
                raise ValueError("No usable files in upload")
            if self.backend == "mock":
                uri = f"mock://datasets/{dataset_id}"
            else:
                uri = f"file://{dest.resolve()}"
            result = StageResult(
                datasetId=dataset_id,
                datasetUri=uri,
                bytes=total,
                path=str(dest),
                createdAt=created,
                updatedAt=created,
                files=count,
            )
            self._write_meta(dest.parent, result)
            return result

    # ------------------------------------------------------------- round trip

    def get(self, dataset_id: str) -> StageResult:
        with self._lock:
            return self._load_meta(self._dataset_dir(dataset_id))

    def export_zip(self, dataset_id: str) -> tuple[StageResult, Path]:
        """Write the ``data/`` tree to a temp zip. The caller deletes the returned file."""
        with self._lock:
            dest = self._dataset_dir(dataset_id)
            meta = self._load_meta(dest)
            data = self._data_dir(dest)
            fd, tmp = tempfile.mkstemp(prefix=f"dataset-{dataset_id}-", suffix=".zip")
            os.close(fd)
            tmp_path = Path(tmp)
            try:
                with zipfile.ZipFile(tmp_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
                    for item in sorted(data.rglob("*")):
                        if item.is_file():
                            zf.write(item, item.relative_to(data).as_posix())
            except Exception:
                tmp_path.unlink(missing_ok=True)
                raise
            return meta, tmp_path

    def import_zip(
        self,
        dataset_id: str,
        data: bytes,
        *,
        expected_revision: int | None = None,
    ) -> StageResult:
        """Replace ``data/`` with a labeled zip. ``datasetUri`` stays; ``revision`` goes up by one."""
        if not data:
            raise ValueError("Empty dataset upload")
        with self._lock:
            dest = self._dataset_dir(dataset_id)
            meta = self._load_meta(dest)
            current = self._data_dir(dest)
            if expected_revision is not None and expected_revision != meta.revision:
                raise DatasetConflict(
                    f"Dataset is at revision {meta.revision}, not {expected_revision}. "
                    "Export it again before importing."
                )

            incoming = dest / "data.import"
            previous = dest / "data.previous"
            upload = dest / "import.zip.part"
            shutil.rmtree(incoming, ignore_errors=True)
            shutil.rmtree(previous, ignore_errors=True)
            incoming.mkdir(parents=True)
            try:
                upload.write_bytes(data)
                _extract_zip(upload, incoming, self.max_extract_bytes)
                files, size = _tree_stats(incoming)
                if files == 0:
                    raise ValueError("Zip holds no files")
            except Exception:
                shutil.rmtree(incoming, ignore_errors=True)
                raise
            finally:
                upload.unlink(missing_ok=True)

            # Same filesystem: two renames, so a train job sees either the old tree or the new one
            # except for the instant between them.
            current.rename(previous)
            incoming.rename(current)
            shutil.rmtree(previous, ignore_errors=True)
            # The original upload no longer matches data/. Keep only metadata and the tree.
            for item in dest.iterdir():
                if item.name not in {META_NAME, DATA_DIR}:
                    if item.is_dir():
                        shutil.rmtree(item, ignore_errors=True)
                    else:
                        item.unlink(missing_ok=True)

            meta.revision += 1
            meta.updatedAt = _utcnow()
            meta.bytes = size
            meta.files = files
            meta.source = "import"
            self._write_meta(dest, meta)
            return meta

    # ---------------------------------------------------------------- helpers

    def _dataset_dir(self, dataset_id: str) -> Path:
        if not DATASET_ID.fullmatch(dataset_id or ""):
            raise DatasetNotFound(dataset_id)
        dest = self.root / dataset_id
        if not dest.is_dir():
            raise DatasetNotFound(dataset_id)
        return dest

    @staticmethod
    def _data_dir(dest: Path) -> Path:
        data = dest / DATA_DIR
        if not data.is_dir():
            raise DatasetConflict(
                "This dataset was staged as one raw file, so it has no data tree to export or "
                "replace. Stage a zip instead."
            )
        return data

    def _load_meta(self, dest: Path) -> StageResult:
        meta_path = dest / META_NAME
        if meta_path.is_file():
            raw = json.loads(meta_path.read_text(encoding="utf-8"))
            known = StageResult.__dataclass_fields__
            return StageResult(**{k: v for k, v in raw.items() if k in known})
        # Staged before stage.json existed: rebuild what the tree shows.
        data = dest / DATA_DIR
        uri_path = data if data.is_dir() else dest
        files, size = _tree_stats(uri_path)
        created = datetime.fromtimestamp(dest.stat().st_mtime, timezone.utc)
        stamp = created.replace(microsecond=0).isoformat().replace("+00:00", "Z")
        uri = f"mock://datasets/{dest.name}" if self.backend == "mock" else f"file://{uri_path.resolve()}"
        return StageResult(
            datasetId=dest.name,
            datasetUri=uri,
            bytes=size,
            path=str(uri_path),
            createdAt=stamp,
            updatedAt=stamp,
            files=files,
        )

    @staticmethod
    def _write_meta(dest: Path, result: StageResult) -> None:
        tmp = dest / f"{META_NAME}.tmp"
        tmp.write_text(json.dumps(asdict(result), indent=2), encoding="utf-8")
        tmp.replace(dest / META_NAME)


_stager: DatasetStager | None = None


def get_dataset_stager() -> DatasetStager:
    global _stager
    if _stager is None:
        from app.core.settings import get_settings

        settings = get_settings()
        stage_dir = (settings.dataset_stage_dir or "").strip()
        if not stage_dir:
            stage_dir = str(Path(settings.registry_data_dir) / "datasets")
        backend = (settings.registry_backend or "mock").strip().lower()
        # mock registry still writes staged bytes under a temp-ish dir for URI pull tests
        _stager = DatasetStager(
            stage_dir,
            backend="mock" if backend == "mock" else "fs",
            max_extract_bytes=settings.dataset_max_extract_bytes,
            editor_url=settings.annotate_editor_url,
        )
    return _stager


def reset_dataset_stager() -> None:
    global _stager
    _stager = None


def stage_result_dict(result: StageResult) -> dict[str, Any]:
    return {
        "datasetId": result.datasetId,
        "datasetUri": result.datasetUri,
        "bytes": result.bytes,
        "path": result.path,
        "createdAt": result.createdAt,
    }
