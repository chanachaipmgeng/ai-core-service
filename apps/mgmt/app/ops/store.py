"""Projects, hashed API keys, usage counters, audit rows, and GPU reports.

``OPS_STORE_BACKEND=memory`` (default) keeps this in the BFF process.
``OPS_STORE_BACKEND=fs`` writes one JSON file. Postgres is the same method
surface and is not implemented — it is not in compose. Do not add a second store.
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

from app.core.keys import KeyDirectory, ProjectPolicy, valid_project_id
from app.core.settings import Settings

SERVICES: tuple[str, ...] = ("gateway", "face", "vision", "registry")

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

STORE_NOTE = (
    "Key material is sha256 only. OPS_STORE_BACKEND=memory keeps projects, hashes, "
    "usage, and audit in the BFF process (lost on restart). "
    "OPS_STORE_BACKEND=fs writes that document to OPS_STORE_DIR/ops.json. "
    "Postgres is the later swap of this same store and is not in compose."
)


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
        if not any(row["workerId"] == "local" for row in reported):
            reported.insert(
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
        available = any(_gpu_reported(row.get("gpu")) for row in reported)
        if available:
            detail = "At least one worker reported GPU or VRAM metrics."
        else:
            detail = (
                "GPU and VRAM are unavailable on this host. "
                "This process does not invent NVIDIA metrics. "
                "A worker can POST /v1/mgmt/gpu/report with workerId and a gpu object "
                "(name, utilization, memoryUsedMb, memoryTotalMb)."
            )
        reported.sort(key=lambda row: (row["workerId"] != "local", row["workerId"]))
        return {
            "available": available,
            "detail": detail,
            "reportPath": "/v1/mgmt/gpu/report",
            "reportShape": REPORT_SHAPE,
            "workers": reported,
        }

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
        self._audit = [dict(row) for row in audit] if isinstance(audit, list) else []
        self._usage = {str(pid): dict(row) for pid, row in usage.items()} if isinstance(usage, dict) else {}
        self._gpu = {str(wid): dict(row) for wid, row in gpu.items()} if isinstance(gpu, dict) else {}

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
        }
        blob = json.dumps(payload, indent=2, sort_keys=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(blob, encoding="utf-8")
        os.replace(tmp, path)

    def contains_secret(self, secret: str) -> bool:
        """True when a raw key leaked into the persisted document. Tests use this."""
        if self.path is None or not self.path.is_file():
            blob = json.dumps(
                {"projects": self._projects, "keys": self._keys, "audit": self._audit},
                ensure_ascii=False,
            )
        else:
            blob = self.path.read_text(encoding="utf-8")
        return secret in blob


def _clean_name(name: str, *, fallback: str) -> str:
    cleaned = " ".join((name or "").split())
    if not cleaned:
        cleaned = fallback
    if len(cleaned) > 80:
        raise ValueError("name must be 80 characters or fewer")
    return cleaned


def _normalize_scopes(scopes: list[str]) -> list[str]:
    if not isinstance(scopes, list) or not scopes:
        raise ValueError("scopes must include at least one of gateway, face, vision, registry")
    ordered: list[str] = []
    for item in scopes:
        name = str(item).strip().lower()
        if name not in SERVICES:
            raise ValueError(f"Unknown scope {item!r}. Use gateway, face, vision, or registry")
        if name not in ordered:
            ordered.append(name)
    return ordered


def build_ops_store(settings: Settings) -> OpsStore:
    backend = (settings.ops_store_backend or "memory").strip().lower()
    if backend in _MEMORY:
        return OpsStore(path=None)
    if backend == "fs":
        root = Path(settings.ops_store_dir or "./data/ops")
        return OpsStore(path=root / "ops.json")
    if backend in {"postgres", "postgresql"}:
        raise RuntimeError(
            "OPS_STORE_BACKEND=postgres is the documented swap of OpsStore and is not implemented. "
            "Postgres is not in compose. Use memory (default) or fs."
        )
    raise RuntimeError(
        f"Unknown OPS_STORE_BACKEND={backend!r}. Use memory (default) or fs. "
        "Postgres is the later swap of this store, not a second directory."
    )
