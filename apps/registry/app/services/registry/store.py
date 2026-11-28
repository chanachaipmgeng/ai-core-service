"""Model artifact registry backends: mock (CI) and filesystem (dev)."""

from __future__ import annotations

import hashlib
import json
import threading
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas.registry import ModelDetailResponse, ModelSummary, ModelVersionEntry


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class RegistryStore(ABC):
    @abstractmethod
    def list_models(self) -> list[ModelSummary]:
        ...

    @abstractmethod
    def get_model(self, model_key: str) -> ModelDetailResponse | None:
        ...

    @abstractmethod
    def register(
        self,
        *,
        model_key: str,
        version: str,
        artifact: bytes | None = None,
        storage_uri: str | None = None,
        sha256: str | None = None,
        class_list: list[str] | None = None,
        metrics: dict[str, Any] | None = None,
        framework: str | None = None,
        task: str | None = None,
        activate: bool = False,
    ) -> ModelVersionEntry:
        ...

    @abstractmethod
    def activate(self, model_key: str, version: str) -> ModelVersionEntry | None:
        ...

    @abstractmethod
    def get_artifact(self, model_key: str, version: str) -> bytes | None:
        ...


class MockRegistryStore(RegistryStore):
    """In-memory deterministic store for CI — no disk."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        # modelKey -> {"current": version|None, "versions": {version: entry_dict}}
        self._models: dict[str, dict[str, Any]] = {
            "yolov8n": {
                "current": "1.0.0",
                "versions": {
                    "1.0.0": {
                        "modelKey": "yolov8n",
                        "version": "1.0.0",
                        "sha256": "0" * 64,
                        "storageUri": "mock://yolov8n/1.0.0",
                        "fileSizeBytes": 12,
                        "classList": ["person", "helmet"],
                        "metrics": {"mAP50": 0.42},
                        "isCurrent": True,
                        "createdAt": "2026-01-01T00:00:00Z",
                        "artifact": b"mock-yolov8n-v1",
                    }
                },
            }
        }

    def list_models(self) -> list[ModelSummary]:
        with self._lock:
            items: list[ModelSummary] = []
            for key, meta in sorted(self._models.items()):
                current = meta.get("current") or ""
                items.append(
                    ModelSummary(
                        modelKey=key,
                        currentVersion=str(current),
                        versionCount=len(meta.get("versions") or {}),
                    )
                )
            return items

    def get_model(self, model_key: str) -> ModelDetailResponse | None:
        with self._lock:
            meta = self._models.get(model_key)
            if not meta:
                return None
            versions = [
                ModelVersionEntry(**{k: v for k, v in entry.items() if k != "artifact"})
                for entry in meta["versions"].values()
            ]
            versions.sort(key=lambda e: e.version)
            return ModelDetailResponse(
                modelKey=model_key,
                currentVersion=str(meta.get("current") or ""),
                versions=versions,
            )

    def register(
        self,
        *,
        model_key: str,
        version: str,
        artifact: bytes | None = None,
        storage_uri: str | None = None,
        sha256: str | None = None,
        class_list: list[str] | None = None,
        metrics: dict[str, Any] | None = None,
        framework: str | None = None,
        task: str | None = None,
        activate: bool = False,
    ) -> ModelVersionEntry:
        blob = artifact if artifact is not None else b"mock-artifact"
        digest = sha256 or _sha256_bytes(blob)
        uri = storage_uri or f"mock://{model_key}/{version}"
        with self._lock:
            meta = self._models.setdefault(model_key, {"current": None, "versions": {}})
            if activate or not meta.get("current"):
                for existing in meta["versions"].values():
                    existing["isCurrent"] = False
                meta["current"] = version
                is_current = True
            else:
                is_current = False
            entry = {
                "modelKey": model_key,
                "version": version,
                "sha256": digest,
                "storageUri": uri,
                "fileSizeBytes": len(blob),
                "classList": class_list,
                "metrics": metrics,
                "framework": framework,
                "task": task,
                "isCurrent": is_current,
                "createdAt": _utcnow(),
                "artifact": blob,
            }
            meta["versions"][version] = entry
            return ModelVersionEntry(**{k: v for k, v in entry.items() if k != "artifact"})

    def activate(self, model_key: str, version: str) -> ModelVersionEntry | None:
        with self._lock:
            meta = self._models.get(model_key)
            if not meta or version not in meta["versions"]:
                return None
            for existing in meta["versions"].values():
                existing["isCurrent"] = False
            meta["versions"][version]["isCurrent"] = True
            meta["current"] = version
            entry = meta["versions"][version]
            return ModelVersionEntry(**{k: v for k, v in entry.items() if k != "artifact"})

    def get_artifact(self, model_key: str, version: str) -> bytes | None:
        with self._lock:
            meta = self._models.get(model_key)
            if not meta or version not in meta["versions"]:
                return None
            return meta["versions"][version].get("artifact")


class FsRegistryStore(RegistryStore):
    """Local directory store: index.json + blobs/{sha256}."""

    def __init__(self, data_dir: str) -> None:
        self.root = Path(data_dir)
        self.blobs = self.root / "blobs"
        self.index_path = self.root / "index.json"
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)
        self.blobs.mkdir(parents=True, exist_ok=True)
        if not self.index_path.exists():
            self._write_index({"models": {}})

    def _read_index(self) -> dict[str, Any]:
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _write_index(self, data: dict[str, Any]) -> None:
        self.index_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")

    def list_models(self) -> list[ModelSummary]:
        with self._lock:
            index = self._read_index()
            items: list[ModelSummary] = []
            for key, meta in sorted((index.get("models") or {}).items()):
                items.append(
                    ModelSummary(
                        modelKey=key,
                        currentVersion=str(meta.get("current") or ""),
                        versionCount=len(meta.get("versions") or {}),
                    )
                )
            return items

    def get_model(self, model_key: str) -> ModelDetailResponse | None:
        with self._lock:
            index = self._read_index()
            meta = (index.get("models") or {}).get(model_key)
            if not meta:
                return None
            versions = [ModelVersionEntry(**v) for v in (meta.get("versions") or {}).values()]
            versions.sort(key=lambda e: e.version)
            return ModelDetailResponse(
                modelKey=model_key,
                currentVersion=str(meta.get("current") or ""),
                versions=versions,
            )

    def register(
        self,
        *,
        model_key: str,
        version: str,
        artifact: bytes | None = None,
        storage_uri: str | None = None,
        sha256: str | None = None,
        class_list: list[str] | None = None,
        metrics: dict[str, Any] | None = None,
        framework: str | None = None,
        task: str | None = None,
        activate: bool = False,
    ) -> ModelVersionEntry:
        blob = artifact
        if blob is None and storage_uri and storage_uri.startswith("file://"):
            path = Path(storage_uri[7:])
            blob = path.read_bytes()
        if blob is None and storage_uri and storage_uri.startswith("s3://"):
            raise ValueError("s3:// storage is not supported in this scaffold")
        if blob is None:
            blob = b""
        digest = sha256 or (_sha256_bytes(blob) if blob else (sha256 or ""))
        if blob and digest:
            blob_path = self.blobs / digest
            if not blob_path.exists():
                blob_path.write_bytes(blob)
        uri = storage_uri or (f"file://{self.blobs / digest}" if digest else None)

        with self._lock:
            index = self._read_index()
            models = index.setdefault("models", {})
            meta = models.setdefault(model_key, {"current": None, "versions": {}})
            if activate or not meta.get("current"):
                for existing in meta["versions"].values():
                    existing["isCurrent"] = False
                meta["current"] = version
                is_current = True
            else:
                is_current = False
            entry = {
                "modelKey": model_key,
                "version": version,
                "sha256": digest or None,
                "storageUri": uri,
                "fileSizeBytes": len(blob) if blob else 0,
                "classList": class_list,
                "metrics": metrics,
                "framework": framework,
                "task": task,
                "isCurrent": is_current,
                "createdAt": _utcnow(),
            }
            meta["versions"][version] = entry
            self._write_index(index)
            return ModelVersionEntry(**entry)

    def activate(self, model_key: str, version: str) -> ModelVersionEntry | None:
        with self._lock:
            index = self._read_index()
            meta = (index.get("models") or {}).get(model_key)
            if not meta or version not in (meta.get("versions") or {}):
                return None
            for existing in meta["versions"].values():
                existing["isCurrent"] = False
            meta["versions"][version]["isCurrent"] = True
            meta["current"] = version
            self._write_index(index)
            return ModelVersionEntry(**meta["versions"][version])

    def get_artifact(self, model_key: str, version: str) -> bytes | None:
        with self._lock:
            index = self._read_index()
            meta = (index.get("models") or {}).get(model_key)
            if not meta or version not in (meta.get("versions") or {}):
                return None
            entry = meta["versions"][version]
            digest = entry.get("sha256")
            if digest:
                path = self.blobs / digest
                if path.exists():
                    return path.read_bytes()
            uri = entry.get("storageUri") or ""
            if uri.startswith("file://"):
                path = Path(uri[7:])
                if path.exists():
                    return path.read_bytes()
            return None


class S3RegistryStore(RegistryStore):
    """Metadata index on local disk; blobs in S3-compatible object storage."""

    def __init__(
        self,
        data_dir: str,
        *,
        endpoint: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str = "us-east-1",
        client: Any | None = None,
    ) -> None:
        self.root = Path(data_dir)
        self.index_path = self.root / "index.json"
        self.bucket = bucket
        self._lock = threading.Lock()
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.index_path.exists():
            self._write_index({"models": {}})

        if client is not None:
            self._s3 = client
        else:
            try:
                import boto3
                from botocore.client import Config
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError("boto3 is required for REGISTRY_BACKEND=s3") from exc
            kwargs: dict[str, Any] = {
                "service_name": "s3",
                "aws_access_key_id": access_key,
                "aws_secret_access_key": secret_key,
                "region_name": region,
                "config": Config(signature_version="s3v4"),
            }
            if endpoint:
                kwargs["endpoint_url"] = endpoint
            self._s3 = boto3.client(**kwargs)
            self._ensure_bucket()

    def _ensure_bucket(self) -> None:
        try:
            self._s3.head_bucket(Bucket=self.bucket)
        except Exception:
            try:
                self._s3.create_bucket(Bucket=self.bucket)
            except Exception:
                pass

    def _read_index(self) -> dict[str, Any]:
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _write_index(self, data: dict[str, Any]) -> None:
        self.index_path.write_text(json.dumps(data, indent=2, sort_keys=True), encoding="utf-8")

    def _object_key(self, digest: str) -> str:
        return f"blobs/{digest}"

    def list_models(self) -> list[ModelSummary]:
        with self._lock:
            index = self._read_index()
            items: list[ModelSummary] = []
            for key, meta in sorted((index.get("models") or {}).items()):
                items.append(
                    ModelSummary(
                        modelKey=key,
                        currentVersion=str(meta.get("current") or ""),
                        versionCount=len(meta.get("versions") or {}),
                    )
                )
            return items

    def get_model(self, model_key: str) -> ModelDetailResponse | None:
        with self._lock:
            index = self._read_index()
            meta = (index.get("models") or {}).get(model_key)
            if not meta:
                return None
            versions = [ModelVersionEntry(**v) for v in (meta.get("versions") or {}).values()]
            versions.sort(key=lambda e: e.version)
            return ModelDetailResponse(
                modelKey=model_key,
                currentVersion=str(meta.get("current") or ""),
                versions=versions,
            )

    def register(
        self,
        *,
        model_key: str,
        version: str,
        artifact: bytes | None = None,
        storage_uri: str | None = None,
        sha256: str | None = None,
        class_list: list[str] | None = None,
        metrics: dict[str, Any] | None = None,
        framework: str | None = None,
        task: str | None = None,
        activate: bool = False,
    ) -> ModelVersionEntry:
        blob = artifact
        if blob is None and storage_uri and storage_uri.startswith("file://"):
            blob = Path(storage_uri[7:]).read_bytes()
        if blob is None and storage_uri and storage_uri.startswith("s3://"):
            raise ValueError("direct s3:// source URI not supported for register; upload bytes")
        if blob is None:
            blob = b""
        digest = sha256 or (_sha256_bytes(blob) if blob else "")
        if blob and digest:
            self._s3.put_object(Bucket=self.bucket, Key=self._object_key(digest), Body=blob)
        uri = storage_uri or (f"s3://{self.bucket}/{self._object_key(digest)}" if digest else None)

        with self._lock:
            index = self._read_index()
            models = index.setdefault("models", {})
            meta = models.setdefault(model_key, {"current": None, "versions": {}})
            if activate or not meta.get("current"):
                for existing in meta["versions"].values():
                    existing["isCurrent"] = False
                meta["current"] = version
                is_current = True
            else:
                is_current = False
            entry = {
                "modelKey": model_key,
                "version": version,
                "sha256": digest or None,
                "storageUri": uri,
                "fileSizeBytes": len(blob) if blob else 0,
                "classList": class_list,
                "metrics": metrics,
                "framework": framework,
                "task": task,
                "isCurrent": is_current,
                "createdAt": _utcnow(),
            }
            meta["versions"][version] = entry
            self._write_index(index)
            return ModelVersionEntry(**entry)

    def activate(self, model_key: str, version: str) -> ModelVersionEntry | None:
        with self._lock:
            index = self._read_index()
            meta = (index.get("models") or {}).get(model_key)
            if not meta or version not in (meta.get("versions") or {}):
                return None
            for existing in meta["versions"].values():
                existing["isCurrent"] = False
            meta["versions"][version]["isCurrent"] = True
            meta["current"] = version
            self._write_index(index)
            return ModelVersionEntry(**meta["versions"][version])

    def get_artifact(self, model_key: str, version: str) -> bytes | None:
        with self._lock:
            index = self._read_index()
            meta = (index.get("models") or {}).get(model_key)
            if not meta or version not in (meta.get("versions") or {}):
                return None
            entry = meta["versions"][version]
            digest = entry.get("sha256")
        if not digest:
            return None
        try:
            obj = self._s3.get_object(Bucket=self.bucket, Key=self._object_key(digest))
            return obj["Body"].read()
        except Exception:
            return None


_store: RegistryStore | None = None


def get_store() -> RegistryStore:
    global _store
    if _store is None:
        from app.core.settings import get_settings

        settings = get_settings()
        backend = (settings.registry_backend or "mock").strip().lower()
        if backend == "fs":
            _store = FsRegistryStore(settings.registry_data_dir)
        elif backend == "s3":
            _store = S3RegistryStore(
                settings.registry_data_dir,
                endpoint=settings.registry_s3_endpoint,
                bucket=settings.registry_s3_bucket,
                access_key=settings.registry_s3_access_key,
                secret_key=settings.registry_s3_secret_key,
                region=settings.registry_s3_region,
            )
        else:
            _store = MockRegistryStore()
    return _store


def reset_store_cache() -> None:
    global _store
    _store = None
