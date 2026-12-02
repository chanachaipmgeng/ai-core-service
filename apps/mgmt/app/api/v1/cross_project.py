"""Cross-project copy for operators (ADR-020).

Service X-API-Key only, like the rest of /v1/mgmt. A project key cannot reach this route,
and still sees only its own rows on /v1/core/* (another project's id is 404).
"""

from __future__ import annotations

import json
import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth import require_api_key
from app.core.errors import error_body
from app.core.guard import request_id_for
from app.core.keys import KeyDirectory, valid_project_id
from app.ops.store import OpsStoreSurface
from app.services.project_copy import CopyError, copy_media, copy_rag, plan_copy
from app.services.rag import get_rag_index
from app.services.rag_store import RagError

router = APIRouter(prefix="/v1/mgmt", tags=["mgmt"], dependencies=[Depends(require_api_key)])


def _fail(request: Request, status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=error_body(code, message, status_code, request_id_for(request)),
    )


def _store(request: Request) -> OpsStoreSurface:
    store = getattr(request.app.state, "ops", None)
    if not isinstance(store, OpsStoreSurface):
        raise _fail(request, 503, "misconfigured", "Ops store is not ready")
    return store


@router.post("/copy", status_code=status.HTTP_201_CREATED)
async def copy_between_projects(request: Request) -> dict[str, Any]:
    """Copy media rows (same sha256 blob) or RAG documents into another project.

    Body: ``{"kind": "media"|"rag", "fromProjectId", "toProjectId", "ids": [...]}``.
    All ids must exist in the source, or nothing is copied.
    """
    started = time.perf_counter()
    store = _store(request)
    try:
        body = json.loads(await request.body() or b"null")
    except json.JSONDecodeError as exc:
        raise _fail(request, 400, "bad_request", "Body must be JSON") from exc
    try:
        plan = plan_copy(body)
    except CopyError as exc:
        raise _fail(request, exc.status_code, exc.code, exc.message) from exc
    keys = getattr(request.app.state, "keys", None)
    for project_id in (plan.from_project, plan.to_project):
        if not valid_project_id(project_id):
            raise _fail(request, 400, "bad_request", "projectId must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
        in_store = store.project(project_id) is not None
        # Media rows exist only for ops-store projects. RAG also serves env-key projects.
        from_env = plan.kind == "rag" and isinstance(keys, KeyDirectory) and keys.policy(project_id) is not None
        if not (in_store or from_env):
            where = "the ops store" if plan.kind == "media" else "the ops store or the key directory"
            raise _fail(request, 404, "not_found", f"Project {project_id} is not in {where}")

    try:
        if plan.kind == "media":
            items = copy_media(store, plan)
        else:
            items = copy_rag(get_rag_index(), plan)
    except CopyError as exc:
        raise _fail(request, exc.status_code, exc.code, exc.message) from exc
    except RagError as exc:
        code = "payload_too_large" if exc.status_code == 413 else "bad_request"
        raise _fail(request, exc.status_code, code, exc.message) from exc
    except ValueError as exc:
        raise _fail(request, 400, "bad_request", str(exc)) from exc

    result = {
        "kind": plan.kind,
        "fromProjectId": plan.from_project,
        "toProjectId": plan.to_project,
        "copied": len(items),
        "items": items,
    }
    # One audit row on the target, so its log shows where the rows came from.
    store.record_call(
        {
            "projectId": plan.to_project,
            "keyId": None,
            "method": "POST",
            "path": "/v1/mgmt/copy",
            "status": 201,
            "latencyMs": max(0, int((time.perf_counter() - started) * 1000)),
            "tokens": 0,
            "input": json.dumps({"kind": plan.kind, "fromProjectId": plan.from_project, "ids": plan.ids})[:1500],
            "output": json.dumps({"ids": [item["id"] for item in items]})[:1500],
            "error": None,
        }
    )
    return result
