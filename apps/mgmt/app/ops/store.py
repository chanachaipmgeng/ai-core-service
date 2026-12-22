"""Projects, hashed API keys, usage counters, audit rows, GPU reports, and media metadata.

``OPS_STORE_BACKEND=memory`` (default) keeps this in the BFF process.
``OPS_STORE_BACKEND=fs`` writes one JSON file, including GPU reports and image metadata.
``OPS_STORE_BACKEND=postgres`` is this same store (see ``pg_store``): projects,
key hashes, usage_logs, audit_logs, in-process jobs, dataset/gallery image metadata,
project_controls, gpu_reports, and RAG documents with JSON chunk embeddings.
Image bytes stay on the registry artifact path. The RAG file for ``fs`` is
``OPS_STORE_DIR/rag.json``.
On postgres, spent tokens are rebuilt from usage_logs at startup.
memory and fs keep the rate window, spent tokens, and circuit breaker in the
process. Do not add a second directory.
"""

from __future__ import annotations

import hashlib
import json
import os
import secrets
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Protocol, runtime_checkable

from app.core.keys import KeyDirectory, ProjectPolicy, valid_project_id
from app.core.settings import Settings

SERVICES: tuple[str, ...] = (
    "gateway",
    "face",
    "vision",
    "registry",
    "ocr",
    "rag",
    "stream",
    "guardrails",
    "inference",
)

AUDIT_CAP = 2000
_MEMORY = {"memory", "inmemory", "in-memory", "in-process", "inprocess", "local"}
_GPU_FIELDS = ("name", "utilization", "memoryUsedMb", "memoryTotalMb")

REPORT_SHAPE = {
    "workerId": "string",
    "gpu": {
        "name": "string",
        "utilization": "number 0-100",
        "memoryUsedMb": "integer",
        "memoryTotalMb": "integer",
    },
    "detail": "string",
}

MEDIA_KINDS: tuple[str, ...] = ("dataset", "gallery", "generated")
MEDIA_CAP = 2000
MEDIA_NOTE = (
    "Ops images for this project. Bytes are on the registry artifact path "
    "(REGISTRY_BACKEND mock|fs|s3, blobs/{sha256}). Metadata is this ops store and does not include the file. "
    "This list is not the product face gallery, enroll database, or attendance source of truth. "
    "The Face lab gallery stays in the browser."
)

STORE_NOTE = (
    "Issued keys are sha256 only; the raw secret is returned once. "
    "OPS_STORE_BACKEND=memory keeps projects, hashes, usage, audit, and GPU reports in this process. "
    "fs writes OPS_STORE_DIR/ops.json, including GPU reports and image metadata. "
    "postgres writes projects, api_keys, usage_logs, audit_logs, in-process jobs, "
    "dataset/gallery image metadata, project_controls, and gpu_reports to OPS_DATABASE_URL. "
    "Image bytes stay on the registry artifact path. "
    "On postgres startup, spent tokens are SUM(usage_logs.tokens), so a restart does not "
    "re-admit a project that already hit quota. memory and fs keep the rate window, spent "
    "tokens, and circuit breaker in the process (CONTROLS_BACKEND=memory; Redis is that same swap). "
    "RAG documents and chunk embeddings for a project_id use this same backend: process memory, "
    "OPS_STORE_DIR/rag.json, or rag_documents and rag_chunks. Embeddings are JSON and cosine "
    "runs in the BFF, or Postgres returns the nearest chunks with RAG_VECTOR_BACKEND=pgvector. "
    "Stream registrations and guardrail evals "
    "use this same backend too."
)


@runtime_checkable
class OpsStoreSurface(Protocol):
    """Memory, fs, and postgres share this surface. Callers must not branch on a second store."""

    backend: str

    def apply_policies(self, directory: KeyDirectory) -> None: ...

    def project(self, project_id: str) -> dict | None: ...

    def list_projects(self) -> list[dict]: ...

    def create_project(self, project_id: str, name: str, rate_limit_per_min: int, token_quota: int) -> dict: ...

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        rate_limit_per_min: int | None = None,
        token_quota: int | None = None,
    ) -> dict | None: ...

    def issue_key(self, project_id: str, name: str, scopes: list[str]) -> tuple[dict, str]: ...

    def list_keys(self, project_id: str) -> list[dict]: ...

    def revoke_key(self, project_id: str, key_id: str) -> dict | None: ...

    def key_by_hash(self, digest: str) -> dict | None: ...

    def record_call(self, event: dict) -> dict: ...

    def list_audit(self, project_id: str | None, limit: int) -> list[dict]: ...

    def usage(self, project_id: str | None) -> list[dict]: ...

    def report_gpu(self, worker_id: str, gpu: dict | None, detail: str | None) -> dict: ...

    def gpu_snapshot(self) -> dict: ...

    def add_image(
        self,
        *,
        project_id: str,
        kind: str,
        label: str,
        filename: str,
        content_type: str,
        sha256: str,
        storage_uri: str,
        size: int,
    ) -> dict: ...

    def list_images(self, project_id: str, kind: str | None) -> list[dict]: ...

    def get_image(self, image_id: str, project_id: str) -> dict | None: ...

    def delete_image(self, image_id: str, project_id: str) -> dict | None: ...

    def contains_secret(self, secret: str) -> bool: ...

    # Stream registrations (status only) and guardrail eval results. Shared by every BFF replica
    # and the Redis worker when the backend is fs or postgres.
    def add_stream_source(self, row: dict) -> dict: ...

    def get_stream_source(self, project_id: str, source_id: str) -> dict | None: ...

    def list_stream_sources(self, project_id: str) -> list[dict]: ...

    def put_guardrail_eval(self, project_id: str, model_key: str, version: str, record: dict) -> None: ...

    def get_guardrail_eval(self, project_id: str, model_key: str, version: str) -> dict | None: ...

    # Upstream provider keys (ADR-026). Rows carry ciphertext only; services/provider_keys.py
    # encrypts and decrypts. Ordered by provider, then priority.
    def list_provider_keys(self) -> list[dict]: ...

    def add_provider_key(self, row: dict) -> dict: ...

    def update_provider_key(self, key_id: str, changes: dict) -> dict | None: ...

    def delete_provider_key(self, key_id: str) -> dict | None: ...


def assemble_gpu_snapshot(reported: list[dict]) -> dict:
    """GPU snapshot from reported workers. The host adds no invented NVIDIA metrics."""
    rows = [dict(row) for row in reported]
    if not any(row["workerId"] == "local" for row in rows):
        rows.insert(
            0,
            {
                "workerId": "local",
                "gpu": None,
                "reportedAt": None,
                "detail": (
                    "No GPU reporter is attached. "
                    "POST /v1/mgmt/gpu/report with workerId and a gpu object."
                ),
            },
        )
    available = any(_gpu_reported(row.get("gpu")) for row in rows)
    if available:
        detail = "At least one worker reported GPU or VRAM metrics."
    else:
        detail = (
            "GPU and VRAM are unavailable on this host. "
            "This process does not invent NVIDIA metrics. "
            "A worker can POST /v1/mgmt/gpu/report with workerId and a gpu object "
            "(name, utilization, memoryUsedMb, memoryTotalMb)."
        )
    rows.sort(key=lambda row: (row["workerId"] != "local", row["workerId"]))
    return {
        "available": available,
        "detail": detail,
        "reportPath": "/v1/mgmt/gpu/report",
        "reportShape": REPORT_SHAPE,
        "workers": rows,
    }


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _gpu_reported(gpu: dict | None) -> bool:
    if not isinstance(gpu, dict):
        return False
    return any(gpu.get(field) is not None for field in _GPU_FIELDS)


class OpsStore:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.backend = "fs" if path is not None else "memory"
        self._lock = threading.Lock()
        self._projects: dict[str, dict] = {}
        self._keys: dict[str, dict] = {}
        self._by_hash: dict[str, str] = {}
        self._audit: list[dict] = []
        self._usage: dict[str, dict] = {}
        self._gpu: dict[str, dict] = {}
        self._media: dict[str, dict] = {}
        self._streams: dict[str, dict] = {}
        self._evals: dict[str, dict] = {}
        self._provider_keys: dict[str, dict] = {}
        if path is not None:
            self._load()

    def apply_policies(self, directory: KeyDirectory) -> None:
        with self._lock:
            projects = [dict(row) for row in self._projects.values()]
        for row in projects:
            directory.upsert_policy(
                ProjectPolicy(
                    project_id=row["projectId"],
                    rate_limit_per_min=int(row["rateLimitPerMin"]),
                    token_quota=int(row["tokenQuota"]),
                )
            )

    def project(self, project_id: str) -> dict | None:
        with self._lock:
            row = self._projects.get(project_id)
            return dict(row) if row else None

    def list_projects(self) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._projects.values()]
        rows.sort(key=lambda row: row["projectId"])
        return rows

    def create_project(self, project_id: str, name: str, rate_limit_per_min: int, token_quota: int) -> dict:
        if not valid_project_id(project_id):
            raise ValueError(f"Invalid project_id {project_id!r}")
        if rate_limit_per_min < 1 or token_quota < 1:
            raise ValueError("rateLimitPerMin and tokenQuota must be >= 1")
        cleaned = _clean_name(name, fallback=project_id)
        with self._lock:
            if project_id in self._projects:
                raise ValueError(f"Project {project_id} already exists")
            row = {
                "projectId": project_id,
                "name": cleaned,
                "rateLimitPerMin": rate_limit_per_min,
                "tokenQuota": token_quota,
                "createdAt": _utcnow(),
                "source": "store",
            }
            self._projects[project_id] = row
            self._persist()
            return dict(row)

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        rate_limit_per_min: int | None = None,
        token_quota: int | None = None,
    ) -> dict | None:
        if rate_limit_per_min is not None and rate_limit_per_min < 1:
            raise ValueError("rateLimitPerMin must be >= 1")
        if token_quota is not None and token_quota < 1:
            raise ValueError("tokenQuota must be >= 1")
        cleaned = _clean_name(name, fallback=project_id) if name is not None else None
        with self._lock:
            current = self._projects.get(project_id)
            if current is None:
                return None
            if cleaned is not None:
                current["name"] = cleaned
            if rate_limit_per_min is not None:
                current["rateLimitPerMin"] = rate_limit_per_min
            if token_quota is not None:
                current["tokenQuota"] = token_quota
            self._persist()
            return dict(current)

    def issue_key(self, project_id: str, name: str, scopes: list[str]) -> tuple[dict, str]:
        """Returns the public record and the raw key. The raw key is not stored."""
        normalized = _normalize_scopes(scopes)
        secret = "ak_" + secrets.token_urlsafe(24)
        digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        key_id = "k_" + uuid.uuid4().hex[:12]
        with self._lock:
            if project_id not in self._projects:
                raise KeyError(project_id)
            if digest in self._by_hash:
                raise ValueError("Duplicate API key")
            record = {
                "keyId": key_id,
                "projectId": project_id,
                "name": _clean_name(name, fallback="key"),
                "prefix": secret[:8],
                "keyHash": digest,
                "scopes": normalized,
                "createdAt": _utcnow(),
                "revokedAt": None,
            }
            self._keys[key_id] = record
            self._by_hash[digest] = key_id
            self._persist()
            return dict(record), secret

    def list_keys(self, project_id: str) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._keys.values() if row["projectId"] == project_id]
        rows.sort(key=lambda row: row["createdAt"])
        return rows

    def revoke_key(self, project_id: str, key_id: str) -> dict | None:
        with self._lock:
            row = self._keys.get(key_id)
            if row is None or row["projectId"] != project_id:
                return None
            if not row.get("revokedAt"):
                row["revokedAt"] = _utcnow()
                self._persist()
            return dict(row)

    def key_by_hash(self, digest: str) -> dict | None:
        with self._lock:
            key_id = self._by_hash.get(digest)
            if not key_id:
                return None
            row = self._keys.get(key_id)
            return dict(row) if row else None

    def record_call(self, event: dict) -> dict:
        row = {
            "id": "a_" + uuid.uuid4().hex[:12],
            "projectId": event["projectId"],
            "keyId": event.get("keyId"),
            "method": event["method"],
            "path": event["path"],
            "status": int(event["status"]),
            "latencyMs": int(event["latencyMs"]),
            "tokens": int(event["tokens"]),
            "input": str(event.get("input") or "")[:1500],
            "output": str(event.get("output") or "")[:1500],
            "error": event.get("error"),
            "createdAt": _utcnow(),
        }
        project_id = row["projectId"]
        with self._lock:
            self._audit.append(row)
            if len(self._audit) > AUDIT_CAP:
                self._audit = self._audit[-AUDIT_CAP:]
            usage = self._usage.setdefault(
                project_id,
                {"requests": 0, "tokens": 0, "latencyMsSum": 0, "errors": 0},
            )
            usage["requests"] += 1
            usage["tokens"] += row["tokens"]
            usage["latencyMsSum"] += row["latencyMs"]
            if row["status"] >= 400:
                usage["errors"] += 1
            self._persist()
            return dict(row)

    def list_audit(self, project_id: str | None, limit: int) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._audit]
        if project_id:
            rows = [row for row in rows if row["projectId"] == project_id]
        rows.reverse()
        return rows[:limit]

    def usage(self, project_id: str | None) -> list[dict]:
        with self._lock:
            items = {pid: dict(row) for pid, row in self._usage.items()}
        if project_id:
            items = {project_id: items.get(project_id, {"requests": 0, "tokens": 0, "latencyMsSum": 0, "errors": 0})}
        rows = []
        for pid, row in sorted(items.items()):
            count = int(row["requests"])
            avg = round(row["latencyMsSum"] / count, 1) if count else 0
            rows.append(
                {
                    "projectId": pid,
                    "requests": count,
                    "tokens": int(row["tokens"]),
                    "avgLatencyMs": avg,
                    "errors": int(row["errors"]),
                }
            )
        return rows

    def report_gpu(self, worker_id: str, gpu: dict | None, detail: str | None) -> dict:
        row = {
            "workerId": worker_id,
            "gpu": gpu,
            "reportedAt": _utcnow(),
            "detail": detail,
        }
        with self._lock:
            self._gpu[worker_id] = row
            self._persist()
            return dict(row)

    def gpu_snapshot(self) -> dict:
        with self._lock:
            reported = [dict(row) for row in self._gpu.values()]
        return assemble_gpu_snapshot(reported)

    def add_image(
        self,
        *,
        project_id: str,
        kind: str,
        label: str,
        filename: str,
        content_type: str,
        sha256: str,
        storage_uri: str,
        size: int,
    ) -> dict:
        row = _new_image(
            project_id=project_id,
            kind=kind,
            label=label,
            filename=filename,
            content_type=content_type,
            sha256=sha256,
            storage_uri=storage_uri,
            size=size,
        )
        with self._lock:
            if project_id not in self._projects:
                raise ValueError(f"Project {project_id} is not in the ops store")
            owned = sum(1 for item in self._media.values() if item["projectId"] == project_id)
            if owned >= MEDIA_CAP:
                raise ValueError(f"Project {project_id} already has {MEDIA_CAP} images")
            self._media[row["imageId"]] = row
            self._persist()
            return dict(row)

    def list_images(self, project_id: str, kind: str | None) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._media.values() if row["projectId"] == project_id]
        if kind:
            rows = [row for row in rows if row["kind"] == kind]
        rows.sort(key=lambda row: row["createdAt"], reverse=True)
        return rows

    def get_image(self, image_id: str, project_id: str) -> dict | None:
        with self._lock:
            row = self._media.get(image_id)
            if row is None or row["projectId"] != project_id:
                return None
            return dict(row)

    def delete_image(self, image_id: str, project_id: str) -> dict | None:
        with self._lock:
            row = self._media.get(image_id)
            if row is None or row["projectId"] != project_id:
                return None
            removed = dict(row)
            del self._media[image_id]
            self._persist()
            return removed

    def add_stream_source(self, row: dict) -> dict:
        with self._lock:
            self._streams[str(row["source_id"])] = dict(row)
            self._persist()
            return dict(row)

    def get_stream_source(self, project_id: str, source_id: str) -> dict | None:
        with self._lock:
            row = self._streams.get(source_id)
            return dict(row) if row and row["project_id"] == project_id else None

    def list_stream_sources(self, project_id: str) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._streams.values() if row["project_id"] == project_id]
        rows.sort(key=lambda row: row["created_at"])
        return rows

    def put_guardrail_eval(self, project_id: str, model_key: str, version: str, record: dict) -> None:
        with self._lock:
            self._evals[_eval_key(project_id, model_key, version)] = dict(record)
            self._persist()

    def get_guardrail_eval(self, project_id: str, model_key: str, version: str) -> dict | None:
        with self._lock:
            row = self._evals.get(_eval_key(project_id, model_key, version))
            return dict(row) if row else None

    def list_provider_keys(self) -> list[dict]:
        with self._lock:
            rows = [dict(row) for row in self._provider_keys.values()]
        rows.sort(key=provider_key_order)
        return rows

    def add_provider_key(self, row: dict) -> dict:
        with self._lock:
            self._provider_keys[str(row["keyId"])] = dict(row)
            self._persist()
            return dict(row)

    def update_provider_key(self, key_id: str, changes: dict) -> dict | None:
        with self._lock:
            row = self._provider_keys.get(key_id)
            if row is None:
                return None
            row.update(changes)
            row["updatedAt"] = _utcnow()
            self._persist()
            return dict(row)

    def delete_provider_key(self, key_id: str) -> dict | None:
        with self._lock:
            row = self._provider_keys.pop(key_id, None)
            if row is not None:
                self._persist()
            return dict(row) if row else None

    def _load(self) -> None:
        path = self.path
        if path is None or not path.is_file():
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError(f"Ops store {path} must be a JSON object")
        projects = data.get("projects") or {}
        keys = data.get("keys") or {}
        if not isinstance(projects, dict) or not isinstance(keys, dict):
            raise RuntimeError(f"Ops store {path} is missing projects/keys objects")
        self._projects = {str(pid): dict(row) for pid, row in projects.items()}
        self._keys = {str(kid): dict(row) for kid, row in keys.items()}
        self._by_hash = {
            str(row["keyHash"]): str(row["keyId"])
            for row in self._keys.values()
            if row.get("keyHash") and row.get("keyId")
        }
        audit = data.get("audit") or []
        usage = data.get("usage") or {}
        gpu = data.get("gpu") or {}
        media = data.get("media") or {}
        self._audit = [dict(row) for row in audit] if isinstance(audit, list) else []
        self._usage = {str(pid): dict(row) for pid, row in usage.items()} if isinstance(usage, dict) else {}
        self._gpu = {str(wid): dict(row) for wid, row in gpu.items()} if isinstance(gpu, dict) else {}
        self._media = {str(image_id): dict(row) for image_id, row in media.items()} if isinstance(media, dict) else {}
        streams = data.get("streams") or {}
        evals = data.get("guardrailEvals") or {}
        self._streams = {str(sid): dict(row) for sid, row in streams.items()} if isinstance(streams, dict) else {}
        self._evals = {str(key): dict(row) for key, row in evals.items()} if isinstance(evals, dict) else {}
        pkeys = data.get("providerKeys") or {}
        self._provider_keys = {str(k): dict(row) for k, row in pkeys.items()} if isinstance(pkeys, dict) else {}

    def _persist(self) -> None:
        path = self.path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "projects": self._projects,
            "keys": self._keys,
            "audit": self._audit,
            "usage": self._usage,
            "gpu": self._gpu,
            "media": self._media,
            "streams": self._streams,
            "guardrailEvals": self._evals,
            "providerKeys": self._provider_keys,
        }
        blob = json.dumps(payload, indent=2, sort_keys=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(blob, encoding="utf-8")
        os.replace(tmp, path)

    def contains_secret(self, secret: str) -> bool:
        """True when a raw key leaked into the persisted document. Tests use this."""
        if self.path is None or not self.path.is_file():
            blob = json.dumps(
                {
                    "projects": self._projects,
                    "keys": self._keys,
                    "audit": self._audit,
                    "media": self._media,
                    "providerKeys": self._provider_keys,
                },
                ensure_ascii=False,
            )
        else:
            blob = self.path.read_text(encoding="utf-8")
        return secret in blob


def provider_key_order(row: dict) -> tuple:
    return (str(row.get("provider") or ""), int(row.get("priority") or 0), str(row.get("createdAt") or ""))


def _eval_key(project_id: str, model_key: str, version: str) -> str:
    # JSON object keys must be strings; the separator cannot appear in a project id.
    return "\x1f".join((project_id, model_key, version))


def clean_label(label: str | None) -> str:
    cleaned = " ".join((label or "").split())
    if len(cleaned) > 80:
        raise ValueError("label must be 80 characters or fewer")
    return cleaned


def _new_image(
    *,
    project_id: str,
    kind: str,
    label: str,
    filename: str,
    content_type: str,
    sha256: str,
    storage_uri: str,
    size: int,
) -> dict:
    if kind not in MEDIA_KINDS:
        raise ValueError("kind must be dataset, gallery, or generated")
    if not sha256 or not storage_uri:
        raise ValueError("storageUri is required")
    safe_name = Path(filename or "image").name
    if safe_name in {"", ".", ".."}:
        safe_name = "image"
    return {
        "imageId": "m_" + uuid.uuid4().hex[:12],
        "projectId": project_id,
        "kind": kind,
        "label": clean_label(label),
        "filename": safe_name,
        "contentType": content_type,
        "sha256": sha256,
        "storageUri": storage_uri,
        "bytes": int(size),
        "createdAt": _utcnow(),
    }


def _clean_name(name: str, *, fallback: str) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > 80:
        raise ValueError("name must be 80 characters or fewer")
    return cleaned


def _normalize_scopes(scopes: list[str]) -> list[str]:
    allowed = ", ".join(SERVICES)
    if not isinstance(scopes, list) or not scopes:
        raise ValueError(f"scopes must include at least one of {allowed}")
    ordered: list[str] = []
    for item in scopes:
        name = str(item).strip().lower()
        if name not in SERVICES:
            raise ValueError(f"Unknown scope {item!r}. Use {allowed}")
        if name not in ordered:
            ordered.append(name)
    return ordered


def postgres_selected(settings: Settings) -> bool:
    return (settings.ops_store_backend or "memory").strip().lower() in {"postgres", "postgresql"}


def require_database_url(settings: Settings) -> str:
    url = (settings.ops_database_url or "").strip()
    if not url:
        raise RuntimeError(
            "OPS_DATABASE_URL is required when OPS_STORE_BACKEND=postgres. "
            "Leave OPS_STORE_BACKEND=memory for pytest."
        )
    return url


def build_ops_store(settings: Settings) -> OpsStoreSurface:
    backend = (settings.ops_store_backend or "memory").strip().lower()
    if backend in _MEMORY:
        return OpsStore(path=None)
    if backend == "fs":
        root = Path(settings.ops_store_dir or "./data/ops")
        return OpsStore(path=root / "ops.json")
    if postgres_selected(settings):
        from app.ops.pg_store import PostgresOpsStore

        return PostgresOpsStore(require_database_url(settings))
    raise RuntimeError(
        f"Unknown OPS_STORE_BACKEND={backend!r}. Use memory (default), fs, or postgres. "
        "Postgres is this store, not a second directory."
    )
