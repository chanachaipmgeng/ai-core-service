"""Image bytes on the registry artifact path.

``REGISTRY_BACKEND=mock|fs|s3`` is the same switch the registry process uses.
Blobs are ``blobs/{sha256}`` (``mock://``, ``file://``, or ``s3://``). This writer
does not touch ``index.json``. Metadata stays in the ops store. Pytest uses mock
and does not import boto3.
"""

from __future__ import annotations

import hashlib
import threading
from pathlib import Path
from typing import Any, Protocol

from app.core.settings import Settings


def blob_name(digest: str) -> str:
    return f"blobs/{digest}"


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class ArtifactStore(Protocol):
    backend: str

    def put(self, data: bytes) -> tuple[str, str]:
        """Store bytes. Returns ``(sha256, storageUri)``."""

    def get(self, digest: str) -> bytes | None:
        """Return bytes for ``sha256``, or None when the blob is absent."""


class MockArtifactStore:
    def __init__(self) -> None:
        self.backend = "mock"
        self._lock = threading.Lock()
        self._blobs: dict[str, bytes] = {}

    def put(self, data: bytes) -> tuple[str, str]:
        digest = sha256_bytes(data)
        with self._lock:
            self._blobs[digest] = data
        return digest, f"mock://{blob_name(digest)}"

    def get(self, digest: str) -> bytes | None:
        with self._lock:
            return self._blobs.get(digest)


class FsArtifactStore:
    """``{REGISTRY_DATA_DIR}/blobs/{sha256}``, same layout as the registry fs store."""

    def __init__(self, data_dir: str) -> None:
        self.backend = "fs"
        self.root = Path(data_dir)
        self.blobs = self.root / "blobs"
        self._lock = threading.Lock()
        self.blobs.mkdir(parents=True, exist_ok=True)

    def put(self, data: bytes) -> tuple[str, str]:
        digest = sha256_bytes(data)
        path = self.blobs / digest
        with self._lock:
            if not path.exists():
                path.write_bytes(data)
        return digest, f"file://{path.resolve()}"

    def get(self, digest: str) -> bytes | None:
        path = self.blobs / digest
        if not path.is_file():
            return None
        return path.read_bytes()


class S3ArtifactStore:
    """``s3://{bucket}/blobs/{sha256}``, same key as the registry s3 store."""

    def __init__(
        self,
        *,
        endpoint: str,
        bucket: str,
        access_key: str,
        secret_key: str,
        region: str = "us-east-1",
        client: Any | None = None,
    ) -> None:
        self.backend = "s3"
        self.bucket = bucket
        if client is not None:
            self._s3 = client
        else:
            try:
                import boto3
                from botocore.client import Config
            except ImportError as exc:  # pragma: no cover
                raise RuntimeError(
                    "boto3 is required for REGISTRY_BACKEND=s3. "
                    "Pytest keeps REGISTRY_BACKEND=mock."
                ) from exc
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

    def put(self, data: bytes) -> tuple[str, str]:
        digest = sha256_bytes(data)
        self._s3.put_object(Bucket=self.bucket, Key=blob_name(digest), Body=data)
        return digest, f"s3://{self.bucket}/{blob_name(digest)}"

    def get(self, digest: str) -> bytes | None:
        try:
            obj = self._s3.get_object(Bucket=self.bucket, Key=blob_name(digest))
            return obj["Body"].read()
        except Exception:
            return None


_override: ArtifactStore | None = None


def set_artifact_override(store: ArtifactStore | None) -> None:
    """Test seam. Production leaves this unset."""
    global _override
    _override = store


def build_artifact_store(settings: Settings) -> ArtifactStore:
    if _override is not None:
        return _override
    backend = (settings.registry_backend or "mock").strip().lower()
    if backend in {"", "mock"}:
        return MockArtifactStore()
    if backend == "fs":
        return FsArtifactStore(settings.registry_data_dir or "./data/registry")
    if backend == "s3":
        return S3ArtifactStore(
            endpoint=settings.registry_s3_endpoint,
            bucket=settings.registry_s3_bucket or "ai-core-registry",
            access_key=settings.registry_s3_access_key,
            secret_key=settings.registry_s3_secret_key,
            region=settings.registry_s3_region or "us-east-1",
        )
    raise RuntimeError(
        f"Unknown REGISTRY_BACKEND={backend!r} for image bytes. Use mock (default), fs, or s3."
    )
