"""Stream registration. The status job does not open the source."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request

from app.api.v1.deps import fail, project_id_of
from app.api.v1.jobs import accept_job, parse_webhook
from app.services.stream import StreamError, get_stream_store, register_source

router = APIRouter(prefix="/v1/core/stream", tags=["stream"])


@router.post("/sources")
async def create_source(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    body = await _object(request)
    try:
        source = register_source(
            project_id=project_id,
            name=str(body.get("name") or ""),
            kind=str(body.get("kind") or ""),
            url=str(body.get("url") or ""),
        )
    except StreamError as exc:
        raise fail(request, exc.status_code, "bad_request", exc.message) from exc
    return source.public()


@router.get("/sources")
async def list_sources(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    rows = get_stream_store().list(project_id)
    return {"project_id": project_id, "ingest": False, "sources": [row.public() for row in rows]}


@router.get("/sources/{source_id}")
async def get_source(source_id: str, request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    source = get_stream_store().get(project_id, source_id)
    if source is None:
        raise fail(request, 404, "not_found", "Unknown source_id")
    return source.public()


@router.post("/sources/{source_id}/jobs")
async def record_source(source_id: str, request: Request):
    project_id = project_id_of(request)
    if get_stream_store().get(project_id, source_id) is None:
        raise fail(request, 404, "not_found", "Unknown source_id")
    webhook = None
    raw = await request.body()
    if raw:
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise fail(request, 400, "bad_request", "Body must be JSON") from exc
        if not isinstance(data, dict):
            raise fail(request, 400, "bad_request", "Body must be a JSON object")
        webhook = parse_webhook(data.get("webhook_url"), request)
    return await accept_job(request, "stream", {"source_id": source_id}, webhook)


async def _object(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        raise fail(request, 400, "bad_request", "Body must be a JSON object")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise fail(request, 400, "bad_request", "Body must be JSON") from exc
    if not isinstance(data, dict):
        raise fail(request, 400, "bad_request", "Body must be a JSON object")
    return data
