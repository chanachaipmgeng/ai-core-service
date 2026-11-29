"""Ops Console door: projects, hashed keys, usage, audit, GPU reports.

These routes use the service X-API-Key (CORE_API_KEYS), same as /v1/mgmt/status.
Project keys call /v1/core/* and do not administer this directory.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, Field

from app.core.auth import require_api_key
from app.core.errors import error_body
from app.core.guard import request_id_for
from app.core.keys import KeyDirectory, ProjectPolicy, valid_project_id
from app.ops.store import STORE_NOTE, OpsStoreSurface

router = APIRouter(prefix="/v1/mgmt", tags=["mgmt"], dependencies=[Depends(require_api_key)])


class ProjectCreate(BaseModel):
    projectId: str
    name: str = ""
    rateLimitPerMin: int = Field(default=600, ge=1)
    tokenQuota: int = Field(default=1_000_000, ge=1)


class ProjectPatch(BaseModel):
    name: str | None = None
    rateLimitPerMin: int | None = Field(default=None, ge=1)
    tokenQuota: int | None = Field(default=None, ge=1)


class KeyCreate(BaseModel):
    name: str = "key"
    scopes: list[str]


class GpuFields(BaseModel):
    name: str | None = None
    utilization: float | None = Field(default=None, ge=0, le=100)
    memoryUsedMb: int | None = Field(default=None, ge=0)
    memoryTotalMb: int | None = Field(default=None, ge=0)


class GpuReportIn(BaseModel):
    workerId: str
    gpu: GpuFields | None = None
    detail: str | None = None


def _store(request: Request) -> OpsStoreSurface:
    store = getattr(request.app.state, "ops", None)
    if not isinstance(store, OpsStoreSurface):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_body("misconfigured", "Ops store is not ready", 503, request_id_for(request)),
        )
    return store


def _directory(request: Request) -> KeyDirectory:
    keys = getattr(request.app.state, "keys", None)
    if not isinstance(keys, KeyDirectory):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_body("misconfigured", "Key directory is not ready", 503, request_id_for(request)),
        )
    return keys


def _fail(request: Request, code: str, message: str, status_code: int) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=error_body(code, message, status_code, request_id_for(request)),
    )


def _project_view(row: dict, directory: KeyDirectory) -> dict[str, Any]:
    policy = directory.policy(row["projectId"])
    view = dict(row)
    if policy is not None:
        view["rateLimitPerMin"] = policy.rate_limit_per_min
        view["tokenQuota"] = policy.token_quota
    view["source"] = row.get("source") or "store"
    return view


def _env_project(project_id: str, directory: KeyDirectory) -> dict[str, Any] | None:
    policy = directory.policy(project_id)
    if policy is None:
        return None
    return {
        "projectId": project_id,
        "name": project_id,
        "rateLimitPerMin": policy.rate_limit_per_min,
        "tokenQuota": policy.token_quota,
        "createdAt": None,
        "source": "env",
    }


@router.get("/projects")
async def list_projects(request: Request) -> dict[str, Any]:
    store = _store(request)
    directory = _directory(request)
    stored = {row["projectId"]: _project_view(row, directory) for row in store.list_projects()}
    items = list(stored.values())
    for project_id in directory.project_ids:
        if project_id not in stored:
            env_row = _env_project(project_id, directory)
            if env_row is not None:
                items.append(env_row)
    items.sort(key=lambda row: row["projectId"])
    return {"items": items, "store": store.backend, "note": STORE_NOTE}


@router.post("/projects", status_code=status.HTTP_201_CREATED)
async def create_project(body: ProjectCreate, request: Request) -> dict[str, Any]:
    store = _store(request)
    directory = _directory(request)
    project_id = body.projectId.strip()
    if not valid_project_id(project_id):
        raise _fail(request, "bad_request", "projectId must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", 400)
    if directory.policy(project_id) is not None or store.project(project_id) is not None:
        raise _fail(request, "conflict", f"Project {project_id} already exists", 409)
    try:
        row = store.create_project(project_id, body.name, body.rateLimitPerMin, body.tokenQuota)
    except ValueError as exc:
        raise _fail(request, "bad_request", str(exc), 400) from exc
    directory.upsert_policy(
        ProjectPolicy(
            project_id=project_id,
            rate_limit_per_min=row["rateLimitPerMin"],
            token_quota=row["tokenQuota"],
        )
    )
    return _project_view(row, directory)


@router.patch("/projects/{project_id}")
async def patch_project(project_id: str, body: ProjectPatch, request: Request) -> dict[str, Any]:
    store = _store(request)
    directory = _directory(request)
    if store.project(project_id) is None:
        if directory.policy(project_id) is not None:
            raise _fail(
                request,
                "env_project",
                "This project comes from CORE_API_KEYS or PROJECT_API_KEYS. Edit those and restart.",
                409,
            )
        raise _fail(request, "not_found", "Unknown project", 404)
    try:
        row = store.update_project(
            project_id,
            name=body.name,
            rate_limit_per_min=body.rateLimitPerMin,
            token_quota=body.tokenQuota,
        )
    except ValueError as exc:
        raise _fail(request, "bad_request", str(exc), 400) from exc
    if row is None:
        raise _fail(request, "not_found", "Unknown project", 404)
    directory.upsert_policy(
        ProjectPolicy(
            project_id=project_id,
            rate_limit_per_min=int(row["rateLimitPerMin"]),
            token_quota=int(row["tokenQuota"]),
        )
    )
    return _project_view(row, directory)


@router.get("/projects/{project_id}/keys")
async def list_keys(project_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    directory = _directory(request)
    if store.project(project_id) is None and directory.policy(project_id) is None:
        raise _fail(request, "not_found", "Unknown project", 404)
    issued = [{**row, "source": "store"} for row in store.list_keys(project_id)]
    env_keys = [
        {
            "keyId": None,
            "projectId": project_id,
            "name": "environment",
            "prefix": None,
            "keyHash": digest,
            "scopes": ["gateway", "face", "vision", "registry"],
            "createdAt": None,
            "revokedAt": None,
            "source": "env",
        }
        for digest in directory.hashes_for(project_id)
    ]
    return {"items": issued + env_keys}


@router.post("/projects/{project_id}/keys", status_code=status.HTTP_201_CREATED)
async def issue_key(project_id: str, body: KeyCreate, request: Request) -> dict[str, Any]:
    store = _store(request)
    directory = _directory(request)
    if store.project(project_id) is None:
        if directory.policy(project_id) is not None:
            raise _fail(
                request,
                "env_project",
                "Issue scoped keys on a project created here. Environment keys stay in the process env.",
                409,
            )
        raise _fail(request, "not_found", "Unknown project", 404)
    try:
        record, secret = store.issue_key(project_id, body.name, body.scopes)
    except ValueError as exc:
        raise _fail(request, "bad_request", str(exc), 400) from exc
    except KeyError as exc:
        raise _fail(request, "not_found", "Unknown project", 404) from exc
    # `key` is returned only from this response. The store keeps keyHash.
    return {**record, "key": secret, "shownOnce": True, "source": "store"}


@router.post("/projects/{project_id}/keys/{key_id}/revoke")
async def revoke_key(project_id: str, key_id: str, request: Request) -> dict[str, Any]:
    store = _store(request)
    row = store.revoke_key(project_id, key_id)
    if row is None:
        raise _fail(request, "not_found", "Unknown key", 404)
    return row


@router.get("/usage")
async def usage(
    request: Request,
    project_id: str | None = Query(default=None),
) -> dict[str, Any]:
    store = _store(request)
    if project_id is not None and project_id != "" and not valid_project_id(project_id):
        raise _fail(request, "bad_request", "Invalid project_id", 400)
    filt = project_id or None
    return {"items": store.usage(filt), "note": "Tokens are the quota debited on admitted /v1/core requests."}


@router.get("/audit")
async def audit(
    request: Request,
    project_id: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    store = _store(request)
    if project_id is not None and project_id != "" and not valid_project_id(project_id):
        raise _fail(request, "bad_request", "Invalid project_id", 400)
    return {"items": store.list_audit(project_id or None, limit)}


@router.get("/gpu")
async def gpu(request: Request) -> dict[str, Any]:
    return _store(request).gpu_snapshot()


@router.post("/gpu/report")
async def gpu_report(body: GpuReportIn, request: Request) -> dict[str, Any]:
    worker_id = body.workerId.strip()
    if not valid_project_id(worker_id):
        raise _fail(
            request,
            "bad_request",
            "workerId must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$",
            400,
        )
    gpu_body = body.gpu.model_dump() if body.gpu is not None else None
    detail = body.detail.strip() if isinstance(body.detail, str) and body.detail.strip() else None
    return _store(request).report_gpu(worker_id, gpu_body, detail)
