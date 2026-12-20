"""Nano Banana 3 generate-and-store for one project.

The gateway owns the Gemini call. This BFF stores the bytes on the registry
artifact path as media kind ``generated``. Project keys see only their own rows.
"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.api.v1.deps import fail, project_id_of
from app.core.settings import get_settings
from app.ops.artifacts import ArtifactStore
from app.ops.store import OpsStoreSurface
from app.services.images import ImageServiceError, generate_via_gateway, store_generated

router = APIRouter(prefix="/v1/core/images", tags=["images"])


def _store(request: Request) -> OpsStoreSurface:
    store = getattr(request.app.state, "ops", None)
    if not isinstance(store, OpsStoreSurface):
        raise fail(request, 503, "misconfigured", "Ops store is not ready")
    return store


def _artifacts(request: Request) -> ArtifactStore:
    store = getattr(request.app.state, "artifacts", None)
    if store is None or not hasattr(store, "put"):
        raise fail(request, 503, "misconfigured", "Artifact store is not ready")
    return store


async def _json_object(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        raise fail(request, 400, "bad_request", "JSON body is required")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise fail(request, 400, "bad_request", "JSON body is required") from exc
    if not isinstance(data, dict):
        raise fail(request, 400, "bad_request", "JSON object is required")
    return data


def _require_project(request: Request, store: OpsStoreSurface, project_id: str) -> None:
    if store.project(project_id) is None:
        raise fail(
            request,
            404,
            "not_found",
            f"Project {project_id} is not in the ops store. Create it before storing generated images.",
        )


@router.post("/generate")
async def generate_and_store(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    body = await _json_object(request)
    prompt = str(body.get("prompt") or "").strip()
    if not prompt:
        raise fail(request, 400, "bad_request", "prompt is required")
    store_flag = body.get("store", True)
    if not isinstance(store_flag, bool):
        raise fail(request, 400, "bad_request", "store must be true or false")

    settings = get_settings()
    try:
        generated = await generate_via_gateway(settings, project_id, body)
    except ImageServiceError as exc:
        if exc.status_code == 503:
            code = "unconfigured"
        elif exc.status_code >= 500:
            code = "upstream_failed"
        else:
            code = "bad_request"
        raise fail(request, exc.status_code, code, exc.message) from exc

    result: dict[str, Any] = {
        "projectId": project_id,
        "prompt": prompt,
        "imageBase64": generated["imageBase64"],
        "mimeType": generated.get("mimeType") or "image/png",
        "images": generated.get("images") or [],
        "text": generated.get("text") or "",
        "model": generated.get("model"),
        "provider": generated.get("provider") or "gemini",
        "liveModel": bool(generated.get("liveModel")),
        "stored": False,
        "image": None,
    }
    if not store_flag:
        return result

    store = _store(request)
    artifacts = _artifacts(request)
    try:
        row = store_generated(
            store=store,
            artifacts=artifacts,
            settings=settings,
            project_id=project_id,
            generated=generated,
            label=str(body.get("label") or ""),
            filename=str(body.get("filename") or "") or None,
        )
    except ImageServiceError as exc:
        store_code = "not_found" if exc.status_code == 404 else "bad_request"
        raise fail(request, exc.status_code, store_code, exc.message) from exc
    result["stored"] = True
    result["image"] = row
    return result


@router.get("")
async def list_generated(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    store = _store(request)
    _require_project(request, store, project_id)
    return {
        "projectId": project_id,
        "kind": "generated",
        "items": store.list_images(project_id, "generated"),
    }


@router.get("/{imageId}")
async def get_generated(imageId: str, request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    store = _store(request)
    _require_project(request, store, project_id)
    row = store.get_image(imageId, project_id)
    if row is None or row.get("kind") != "generated":
        raise fail(request, 404, "not_found", "Image not found")
    return row


@router.get("/{imageId}/content")
async def generated_content(imageId: str, request: Request) -> Response:
    project_id = project_id_of(request)
    store = _store(request)
    artifacts = _artifacts(request)
    _require_project(request, store, project_id)
    row = store.get_image(imageId, project_id)
    if row is None or row.get("kind") != "generated":
        raise fail(request, 404, "not_found", "Image not found")
    blob = artifacts.get(row["sha256"])
    if blob is None:
        raise fail(request, 404, "not_found", "Image bytes are not in the artifact store")
    return Response(content=blob, media_type=row["contentType"])


@router.delete("/{imageId}")
async def delete_generated(imageId: str, request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    store = _store(request)
    _require_project(request, store, project_id)
    row = store.get_image(imageId, project_id)
    if row is None or row.get("kind") != "generated":
        raise fail(request, 404, "not_found", "Image not found")
    deleted = store.delete_image(imageId, project_id)
    if deleted is None:
        raise fail(request, 404, "not_found", "Image not found")
    return {"imageId": imageId, "projectId": project_id, "deleted": True, "bytesKept": True}
