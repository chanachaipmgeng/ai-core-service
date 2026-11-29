"""Inference adapter health. Triton infer is refused. LLM chat forwards only when configured."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response

from app.api.v1.deps import fail, project_id_of
from app.core.settings import get_settings
from app.services.inference import InferenceError, forward_llm_chat, inference_health, refuse_triton

router = APIRouter(prefix="/v1/core/inference", tags=["inference"])


@router.get("/health")
async def health(request: Request) -> dict[str, Any]:
    project_id_of(request)
    return await inference_health(get_settings())


@router.post("/triton/{target}")
async def triton_infer(target: str, request: Request) -> None:
    project_id_of(request)
    error = refuse_triton(target)
    raise fail(request, error.status_code, error.code, error.message)


@router.post("/llm/chat")
async def llm_chat(request: Request) -> Response:
    project_id_of(request)
    raw = await request.body()
    if not raw:
        raise fail(request, 400, "bad_request", "Send an OpenAI-compatible chat body")
    if len(raw) > get_settings().job_max_body_bytes:
        raise fail(request, 413, "payload_too_large", "Chat body exceeds the size limit")
    try:
        status_code, content, media = await forward_llm_chat(
            get_settings(),
            raw,
            request.headers.get("content-type"),
        )
    except InferenceError as exc:
        raise fail(request, exc.status_code, exc.code, exc.message) from exc
    return Response(content=content, status_code=status_code, media_type=media)
