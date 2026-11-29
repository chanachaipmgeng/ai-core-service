"""RAG routes. One document is synchronous. A batch returns job_id."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request

from app.api.v1.deps import fail, project_id_of
from app.api.v1.jobs import accept_job, parse_webhook
from app.core.settings import get_settings
from app.services.rag import RagError, get_rag_index, ingest_document, query_index

router = APIRouter(prefix="/v1/core/rag", tags=["rag"])

_SYNC_TEXT_CHARS = 50_000
_MAX_BATCH = 32


@router.post("/documents")
async def create_document(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    body = await _object(request)
    try:
        return await ingest_document(
            project_id=project_id,
            text=str(body.get("text") or ""),
            title=str(body.get("title") or ""),
            settings=get_settings(),
            max_chars=_SYNC_TEXT_CHARS,
        )
    except RagError as exc:
        raise fail(request, exc.status_code, _code(exc.status_code), exc.message) from exc


@router.get("/documents")
async def list_documents(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    store = get_rag_index()
    rows = store.list(project_id)
    return {
        "project_id": project_id,
        "index": store.backend,
        "documents": [
            {
                "document_id": row.document_id,
                "project_id": row.project_id,
                "title": row.title,
                "chunks": row.chunk_count,
                "engine": row.engine,
                "truncated": row.truncated,
                "created_at": row.created_at,
            }
            for row in rows
        ],
    }


@router.delete("/documents/{document_id}")
async def delete_document(document_id: str, request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    store = get_rag_index()
    if not store.delete(project_id, document_id):
        raise fail(request, 404, "not_found", "Unknown document_id")
    return {"deleted": True, "document_id": document_id, "project_id": project_id, "index": store.backend}


@router.post("/query")
async def query_documents(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    body = await _object(request)
    top_k = body.get("top_k", body.get("topK", 5))
    try:
        limit = int(top_k)
    except (TypeError, ValueError) as exc:
        raise fail(request, 400, "bad_request", "top_k must be an integer") from exc
    try:
        return await query_index(
            project_id=project_id,
            query=str(body.get("query") or ""),
            top_k=limit,
            settings=get_settings(),
        )
    except RagError as exc:
        raise fail(request, exc.status_code, _code(exc.status_code), exc.message) from exc


@router.post("/ingest")
async def ingest_batch(request: Request):
    project_id_of(request)
    body = await _object(request)
    documents = body.get("documents")
    if not isinstance(documents, list) or not documents:
        raise fail(request, 400, "bad_request", "documents must be a non-empty list")
    if len(documents) > _MAX_BATCH:
        raise fail(request, 400, "bad_request", f"documents is limited to {_MAX_BATCH}")
    payload_docs = []
    for item in documents:
        if not isinstance(item, dict) or not str(item.get("text") or "").strip():
            raise fail(request, 400, "bad_request", "Each document needs text")
        payload_docs.append({"text": str(item.get("text")), "title": str(item.get("title") or "")})
    webhook = parse_webhook(body.get("webhook_url"), request)
    return await accept_job(request, "rag", {"documents": payload_docs}, webhook)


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


def _code(status_code: int) -> str:
    if status_code == 404:
        return "not_found"
    if status_code == 413:
        return "payload_too_large"
    if status_code >= 500:
        return "upstream_unreachable"
    return "bad_request"
