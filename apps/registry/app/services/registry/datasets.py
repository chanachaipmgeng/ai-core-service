"""Thin dataset stage helper — multipart zip / YOLO dir → pullable datasetUri.

No annotate / RBAC / version CMS. Train jobs consume the returned URI.
"""

from __future__ import annotations

import hashlib
import shutil
import threading
import uuid
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass
class StageResult:
    datasetId: str
    datasetUri: str
    bytes: int
    path: str | None = None
    createdAt: str | None = None


class DatasetStager:
    def __init__(self, stage_dir: str, *, backend: str = "fs") -> None:
        self.root = Path(stage_dir)
        self.backend = (backend or "fs").strip().lower()
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)

    def stage_bytes(self, data: bytes, *, filename: str | None = None) -> StageResult:
        if not data:
            raise ValueError("Empty dataset upload")
        dataset_id = uuid.uuid4().hex[:12]
        created = _utcnow()
        with self._lock:
            dest = self.root / dataset_id
            dest.mkdir(parents=True, exist_ok=True)
            name = Path(filename or "dataset.bin").name or "dataset.bin"
            if name.lower().endswith(".zip"):
                zip_path = dest / name
                zip_path.write_bytes(data)
                extract_dir = dest / "data"
                extract_dir.mkdir(parents=True, exist_ok=True)
                try:
                    with zipfile.ZipFile(zip_path) as zf:
                        zf.extractall(extract_dir)
                except zipfile.BadZipFile as exc:
                    shutil.rmtree(dest, ignore_errors=True)
                    raise ValueError("Invalid zip archive") from exc
                # Prefer extracted tree as the train URI
                uri_path = extract_dir
                size = sum(p.stat().st_size for p in extract_dir.rglob("*") if p.is_file())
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

            return StageResult(
                datasetId=dataset_id,
                datasetUri=uri,
                bytes=int(size),
                path=str(uri_path),
                createdAt=created,
            )

    def stage_files(self, files: list[tuple[str, bytes]]) -> StageResult:
        """Stage a YOLO-like directory from multiple multipart files (relative names)."""
        if not files:
            raise ValueError("At least one file is required")
        dataset_id = uuid.uuid4().hex[:12]
        created = _utcnow()
        with self._lock:
            dest = self.root / dataset_id / "data"
            dest.mkdir(parents=True, exist_ok=True)
            total = 0
            for rel, blob in files:
                safe = Path(rel).name
                if not safe or safe in {".", ".."}:
                    continue
                # Allow simple subdirs like images/train.jpg via sanitized parts
                parts = [p for p in Path(rel).parts if p not in {".", "..", ""}]
                if not parts:
                    continue
                target = dest.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
                total += len(blob)
            if total == 0:
                shutil.rmtree(dest.parent, ignore_errors=True)
                raise ValueError("No usable files in upload")
            if self.backend == "mock":
                uri = f"mock://datasets/{dataset_id}"
            else:
                uri = f"file://{dest.resolve()}"
            return StageResult(
                datasetId=dataset_id,
                datasetUri=uri,
                bytes=total,
                path=str(dest),
                createdAt=created,
            )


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
        _stager = DatasetStager(stage_dir, backend="mock" if backend == "mock" else "fs")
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
