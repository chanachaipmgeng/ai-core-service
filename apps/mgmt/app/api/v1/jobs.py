"""POST /v1/core/jobs returns job_id immediately. GET polls status for that project."""

from __future__ import annotations

import base64
import hashlib
import json
import uuid
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import JSONResponse

from app.core.errors import error_body
from app.core.guard import request_id_for
from app.core.settings import get_settings
from app.jobs.models import ACTIVE_STATUSES, Job, normalize_job_type, utcnow
from app.jobs.worker import settle

router = APIRouter(prefix="/v1/core/jobs", tags=["jobs"])


def _project_id(request: Request) -> str:
    project_id = getattr(request.state, "project_id", None)
    if not project_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=error_body("unauthorized", "Invalid or missing API key", 401, request_id_for(request)),
        )
    return str(project_id)


def _queue_and_executor(request: Request):
    queue = getattr(request.app.state, "queue", None)
    executor = getattr(request.app.state, "executor", None)
    if queue is None or executor is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_body("misconfigured", "Job queue is not ready", 503, request_id_for(request)),
        )
    return queue, executor


@router.post("")
async def create_job(request: Request) -> JSONResponse:
    project_id = _project_id(request)
    settings = get_settings()
    job_type, payload, webhook = await _read_submission(request, project_id, settings.job_max_body_bytes)
    return await accept_job(request, job_type, payload, webhook)


async def accept_job(
    request: Request, job_type: str, payload: dict[str, Any], webhook: str | None
) -> JSONResponse:
    project_id = _project_id(request)
    queue, _executor = _queue_and_executor(request)
    settings = get_settings()
    now = utcnow()
    job = Job(
        job_id=str(uuid.uuid4()),
        project_id=project_id,
        type=job_type,
        status="queued",
        payload=payload,
        webhook_url=webhook,
        result=None,
        error=None,
        created_at=now,
        updated_at=now,
    )
    # Snapshot before enqueue so a fast worker cannot change this response body.
    body = job.to_public()
    accepted = await queue.enqueue(job, max_active=settings.job_max_active_per_project)
    if not accepted:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_body(
                "circuit_open",
                "This project already has the maximum number of active jobs",
                503,
                request_id_for(request),
            ),
        )
    return JSONResponse(content=body, status_code=status.HTTP_202_ACCEPTED)


@router.get("/{job_id}")
async def get_job(job_id: str, request: Request) -> dict[str, Any]:
    project_id = _project_id(request)
    queue, executor = _queue_and_executor(request)
    job = await queue.get(job_id)
    if job is None or job.project_id != project_id:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", "Unknown job_id", 404, request_id_for(request)),
        )
    if job.status in ACTIVE_STATUSES and not job.worker_active:
        outcome = await executor.refresh(job)
        if outcome is not None and outcome.status != job.status:
            await settle(queue, job, outcome)
            job = await queue.get(job_id) or job
    return job.to_public()


async def _read_submission(
    request: Request, project_id: str, max_bytes: int
) -> tuple[str, dict[str, Any], str | None]:
    raw = await request.body()
    if len(raw) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=error_body(
                "payload_too_large",
                "Job body exceeds the size limit",
                413,
                request_id_for(request),
            ),
        )
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        return await _read_multipart(request, project_id, max_bytes)
    if raw and "application/json" not in content_type and content_type:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=error_body(
                "unsupported_media_type",
                "Send JSON or multipart/form-data",
                415,
                request_id_for(request),
            ),
        )
    if not raw:
        data: dict[str, Any] = {}
    else:
        try:
            parsed = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_body("bad_request", "Job body must be JSON", 400, request_id_for(request)),
            ) from exc
        if not isinstance(parsed, dict):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=error_body(
                    "bad_request",
                    "Job body must be a JSON object",
                    400,
                    request_id_for(request),
                ),
            )
        data = parsed
    _reject_foreign_project(data.get("project_id"), project_id, request)
    payload = data.get("payload") or {}
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "payload must be an object", 400, request_id_for(request)),
        )
    return _normalize_or_400(str(data.get("type") or ""), request), payload, parse_webhook(
        data.get("webhook_url"), request
    )


async def _read_multipart(
    request: Request, project_id: str, max_bytes: int
) -> tuple[str, dict[str, Any], str | None]:
    form = await request.form()
    _reject_foreign_project(form.get("project_id"), project_id, request)
    payload: dict[str, Any] = {}
    url = form.get("url")
    if url is not None and str(url).strip():
        payload["url"] = str(url).strip()
    upload = form.get("file")
    if upload is not None and hasattr(upload, "read"):
        blob = await upload.read(max_bytes + 1)
        if len(blob) > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail=error_body(
                    "payload_too_large", "Upload exceeds the size limit", 413, request_id_for(request)
                ),
            )
        payload["file"] = {
            "filename": getattr(upload, "filename", None),
            "content_type": getattr(upload, "content_type", None),
            "size": len(blob),
            "sha256": hashlib.sha256(blob).hexdigest(),
        }
        if blob:
            payload["base64"] = base64.b64encode(blob).decode("ascii")
            payload["filename"] = payload["file"]["filename"]
            payload["media_type"] = payload["file"]["content_type"]
    webhook = form.get("webhook_url")
    return (
        _normalize_or_400(str(form.get("type") or ""), request),
        payload,
        parse_webhook(None if webhook is None else str(webhook), request),
    )


def _reject_foreign_project(claimed: object, project_id: str, request: Request) -> None:
    if claimed is None:
        return
    text = str(claimed).strip()
    if not text or text == project_id:
        return
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail=error_body(
            "project_mismatch",
            "project_id does not match the API key",
            403,
            request_id_for(request),
        ),
    )


def _normalize_or_400(raw: str, request: Request) -> str:
    try:
        return normalize_job_type(raw)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body(
                "bad_request",
                "type must be train, video, ocr, stream, or rag",
                400,
                request_id_for(request),
            ),
        ) from exc


def parse_webhook(value: object, request: Request) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    parsed = urlparse(text)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or len(text) > 500:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body(
                "bad_request",
                "webhook_url must be an http(s) URL",
                400,
                request_id_for(request),
            ),
        )
    return text
