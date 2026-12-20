"""Resolve a presented key and the service scope a /v1/core path needs.

Environment keys (CORE_API_KEYS / PROJECT_API_KEYS) keep every service scope.
Keys issued from the console are hash-only records in the ops store.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from fastapi import Request

from app.core.keys import KeyDirectory
from app.jobs.models import normalize_job_type
from app.ops.store import SERVICES, OpsStoreSurface

ALL_SCOPES = frozenset(SERVICES)


@dataclass(frozen=True)
class Caller:
    project_id: str
    key_id: str | None
    scopes: frozenset[str]
    source: str  # env | issued


def digest_key(raw_key: str) -> str:
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def resolve_caller(raw_key: str, directory: KeyDirectory, store: OpsStoreSurface) -> Caller | None:
    """Issued hashes win. A revoked issued key does not fall through to an env key."""
    if not raw_key:
        return None
    issued = store.key_by_hash(digest_key(raw_key))
    if issued is not None:
        if issued.get("revokedAt"):
            return None
        scopes = frozenset(str(item) for item in issued.get("scopes") or [])
        return Caller(
            project_id=str(issued["projectId"]),
            key_id=str(issued["keyId"]),
            scopes=scopes,
            source="issued",
        )
    resolved = directory.resolve(raw_key)
    if resolved is None:
        return None
    project_id, _policy = resolved
    return Caller(project_id=project_id, key_id=None, scopes=ALL_SCOPES, source="env")


def required_scope(path: str, method: str, job_type: str | None) -> str | None:
    """Service segment of /v1/core/{service}.

    Train jobs need registry. RAG ingest needs rag. Video, stream status, and
    OCR jobs stay unscoped so an existing project key can still enqueue them.
    The OCR, stream, guardrail, and inference routes require their own scope.
    `/v1/core/images` requires the gateway scope.
    """
    parts = [part for part in path.split("/") if part]
    if len(parts) < 3 or parts[0] != "v1" or parts[1] != "core":
        return None
    service = parts[2]
    if service in ALL_SCOPES:
        return service
    if service == "images":
        return "gateway"
    if service == "jobs" and method.upper() == "POST" and len(parts) == 3 and job_type:
        try:
            kind = normalize_job_type(job_type)
        except ValueError:
            return None
        if kind == "train":
            return "registry"
        if kind == "rag":
            return "rag"
    return None


async def submitted_job_type(request: Request) -> str | None:
    path = request.url.path.rstrip("/") or "/"
    if request.method.upper() != "POST" or path != "/v1/core/jobs":
        return None
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        form = await request.form()
        value = form.get("type")
        return str(value).strip() if value else None
    raw = await request.body()
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return None
    if isinstance(data, dict) and data.get("type") is not None:
        return str(data.get("type")).strip()
    return None
