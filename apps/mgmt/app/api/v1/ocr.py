"""Document AI. A single document is read on this request. A batch returns job_id."""

from __future__ import annotations

import base64
import json
from typing import Any

from fastapi import APIRouter, Request

from app.api.v1.deps import fail, project_id_of
from app.api.v1.jobs import accept_job, parse_webhook
from app.core.settings import get_settings
from app.services.documents import DocumentError, load_document
from app.services.ocr_engine import OcrEngineUnavailable, extract_bytes

router = APIRouter(prefix="/v1/core/ocr", tags=["ocr"])

_MAX_BATCH = 32


@router.post("")
async def read_document(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    spec = await _one_spec(request)
    return await _read(request, project_id, spec)


@router.post("/batch")
async def read_batch(request: Request):
    project_id_of(request)
    specs, webhook = await _batch_specs(request)
    return await accept_job(request, "ocr", {"documents": specs, "batch": True}, webhook)


async def _read(request: Request, project_id: str, spec: dict[str, Any]) -> dict[str, Any]:
    settings = get_settings()
    try:
        loaded = await load_document(spec, max_bytes=settings.job_max_body_bytes)
    except DocumentError as exc:
        raise fail(request, exc.status_code, _code(exc.status_code), exc.message) from exc
    try:
        extracted = extract_bytes(loaded.data, loaded.media_type, loaded.filename)
    except OcrEngineUnavailable as exc:
        raise fail(request, 503, "upstream_unreachable", exc.message) from exc
    return {
        "project_id": project_id,
        "source": loaded.source,
        "filename": loaded.filename,
        **extracted,
    }


async def _one_spec(request: Request) -> dict[str, Any]:
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        spec, _webhook = await _multipart_spec(request)
        return spec
    data = await _json_object(request)
    if "documents" in data:
        raise fail(request, 400, "bad_request", "Use POST /v1/core/ocr/batch for more than one document")
    return data


async def _batch_specs(request: Request) -> tuple[list[dict[str, Any]], str | None]:
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        spec, webhook = await _multipart_spec(request)
        return [spec], webhook
    data = await _json_object(request)
    documents = data.get("documents")
    if not isinstance(documents, list) or not documents:
        raise fail(request, 400, "bad_request", "documents must be a non-empty list")
    if len(documents) > _MAX_BATCH:
        raise fail(request, 400, "bad_request", f"documents is limited to {_MAX_BATCH}")
    specs = []
    for item in documents:
        if not isinstance(item, dict):
            raise fail(request, 400, "bad_request", "Each document must be an object")
        specs.append(item)
    return specs, parse_webhook(data.get("webhook_url"), request)


async def _multipart_spec(request: Request) -> tuple[dict[str, Any], str | None]:
    settings = get_settings()
    form = await request.form()
    spec: dict[str, Any] = {}
    url = form.get("url")
    if url is not None and str(url).strip():
        spec["url"] = str(url).strip()
    text = form.get("text")
    if text is not None and str(text).strip():
        spec["text"] = str(text)
    upload = form.get("file")
    if upload is not None and hasattr(upload, "read"):
        blob = await upload.read(settings.job_max_body_bytes + 1)
        if len(blob) > settings.job_max_body_bytes:
            raise fail(request, 413, "payload_too_large", "Upload exceeds the size limit")
        if blob:
            spec["base64"] = base64.b64encode(blob).decode("ascii")
            spec["filename"] = getattr(upload, "filename", None)
            spec["media_type"] = getattr(upload, "content_type", None)
    if not spec:
        raise fail(request, 400, "bad_request", "Send text, base64, url, or a file")
    return spec, parse_webhook(form.get("webhook_url"), request)


async def _json_object(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        raise fail(request, 400, "bad_request", "Send text, base64, url, or a file")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise fail(request, 400, "bad_request", "Body must be JSON") from exc
    if not isinstance(data, dict):
        raise fail(request, 400, "bad_request", "Body must be a JSON object")
    return data


def _code(status_code: int) -> str:
    if status_code == 413:
        return "payload_too_large"
    if status_code == 502:
        return "upstream_unreachable"
    return "bad_request"
