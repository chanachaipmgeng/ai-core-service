"""Ops dataset images and a face gallery, isolated by project_id.

Service X-API-Key only, same as the rest of /v1/mgmt. Bytes go to the registry
artifact path. The ops store keeps metadata and does not keep the file.
This is not enroll, 1:N search, or the product gallery source of truth.
The Face lab gallery stays in the browser.
"""

from __future__ import annotations

from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import Response

from app.core.auth import require_api_key
from app.core.errors import error_body
from app.core.guard import request_id_for
from app.core.keys import valid_project_id
from app.core.settings import get_settings
from app.ops.artifacts import ArtifactStore
from app.ops.store import MEDIA_KINDS, MEDIA_NOTE, OpsStoreSurface, clean_label

router = APIRouter(prefix="/v1/mgmt", tags=["mgmt"], dependencies=[Depends(require_api_key)])

_EXT = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}
_ALLOWED = set(_EXT.values())


def _fail(request: Request, code: str, message: str, status_code: int) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=error_body(code, message, status_code, request_id_for(request)),
    )


def _store(request: Request) -> OpsStoreSurface:
    store = getattr(request.app.state, "ops", None)
    if not isinstance(store, OpsStoreSurface):
        raise _fail(request, "misconfigured", "Ops store is not ready", 503)
    return store


def _artifacts(request: Request) -> ArtifactStore:
    store = getattr(request.app.state, "artifacts", None)
    if store is None or not hasattr(store, "put"):
        raise _fail(request, "misconfigured", "Artifact store is not ready", 503)
    return store


def _require_project(request: Request, store: OpsStoreSurface, project_id: str) -> str:
    project_id = project_id.strip()
    if not valid_project_id(project_id):
        raise _fail(request, "bad_request", "projectId must match ^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", 400)
    if store.project(project_id) is None:
        raise _fail(
            request,
            "not_found",
            f"Project {project_id} is not in the ops store. Create it before uploading images.",
            404,
        )
    return project_id


def _kind(request: Request, value: str) -> str:
    kind = (value or "").strip().lower()
    if kind not in MEDIA_KINDS:
        raise _fail(request, "bad_request", "kind must be dataset, gallery, or generated", 400)
    return kind


def _filename(upload: UploadFile, content_type: str) -> str:
    raw = Path(upload.filename or "").name
    if raw in {"", ".", ".."}:
        ext = next((suffix for suffix, mime in _EXT.items() if mime == content_type), ".img")
        return f"image{ext}"
    return raw


def _content_type(upload: UploadFile) -> str:
    header = (upload.content_type or "").split(";")[0].strip().lower()
    suffix = Path(upload.filename or "").suffix.lower()
    if header in _ALLOWED:
        return header
    if suffix in _EXT and header in {"", "application/octet-stream"}:
        return _EXT[suffix]
    raise ValueError("Upload an image (jpeg, png, webp, or gif)")


@router.get("/media")
async def list_media(
    request: Request,
    project_id: str = Query(..., min_length=1),
    kind: str | None = Query(default=None),
) -> dict[str, Any]:
    store = _store(request)
    artifacts = _artifacts(request)
    project_id = _require_project(request, store, project_id)
    selected: str | None = None
    if kind is not None and kind.strip():
        selected = _kind(request, kind)
    return {
        "items": store.list_images(project_id, selected),
        "projectId": project_id,
        "kind": selected,
        "artifactBackend": artifacts.backend,
        "note": MEDIA_NOTE,
    }


@router.post("/media", status_code=status.HTTP_201_CREATED)
async def upload_media(
    request: Request,
    projectId: Annotated[str, Form()],
    kind: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    label: Annotated[str, Form()] = "",
) -> dict[str, Any]:
    store = _store(request)
    artifacts = _artifacts(request)
    project_id = _require_project(request, store, projectId)
    selected = _kind(request, kind)
    try:
        cleaned = clean_label(label)
        content_type = _content_type(file)
        data = await file.read()
    except ValueError as exc:
        raise _fail(request, "bad_request", str(exc), 400) from exc
    if not data:
        raise _fail(request, "bad_request", "Empty image upload", 400)
    limit = get_settings().media_max_bytes
    if len(data) > limit:
        raise _fail(request, "bad_request", f"Image exceeds {limit} bytes", 400)
    try:
        digest, uri = artifacts.put(data)
        row = store.add_image(
            project_id=project_id,
            kind=selected,
            label=cleaned,
            filename=_filename(file, content_type),
            content_type=content_type,
            sha256=digest,
            storage_uri=uri,
            size=len(data),
        )
    except ValueError as exc:
        raise _fail(request, "bad_request", str(exc), 400) from exc
    return row


@router.get("/media/{imageId}")
async def get_media(imageId: str, request: Request, project_id: str = Query(..., min_length=1)) -> dict[str, Any]:
    store = _store(request)
    project_id = _require_project(request, store, project_id)
    row = store.get_image(imageId, project_id)
    if row is None:
        raise _fail(request, "not_found", "Image not found", 404)
    return row


@router.get("/media/{imageId}/content")
async def media_content(imageId: str, request: Request, project_id: str = Query(..., min_length=1)) -> Response:
    store = _store(request)
    artifacts = _artifacts(request)
    project_id = _require_project(request, store, project_id)
    row = store.get_image(imageId, project_id)
    if row is None:
        raise _fail(request, "not_found", "Image not found", 404)
    blob = artifacts.get(row["sha256"])
    if blob is None:
        raise _fail(request, "not_found", "Image bytes are not in the artifact store", 404)
    return Response(content=blob, media_type=row["contentType"])


@router.delete("/media/{imageId}")
async def delete_media(imageId: str, request: Request, project_id: str = Query(..., min_length=1)) -> dict[str, Any]:
    """Drop the ops-store row. The content-addressed blob stays (it may be a model weight)."""
    store = _store(request)
    project_id = _require_project(request, store, project_id)
    row = store.delete_image(imageId, project_id)
    if row is None:
        raise _fail(request, "not_found", "Image not found", 404)
    return {
        "imageId": row["imageId"],
        "projectId": project_id,
        "deleted": True,
        "bytesKept": True,
    }
