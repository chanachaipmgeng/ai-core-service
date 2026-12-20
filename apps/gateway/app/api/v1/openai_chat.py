"""OpenAI-compatible chat completions for agent clients (Hermes)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.core.auth import error_body, require_api_key
from app.services.llm.openai_compat import complete_chat, stream_chat

router = APIRouter(tags=["llm"], dependencies=[Depends(require_api_key)])


@router.post("/v1/chat/completions")
async def chat_completions(request: Request) -> Any:
    request_id = getattr(request.state, "request_id", "unknown")
    try:
        body = await request.json()
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "JSON body required", 400, request_id),
        ) from exc
    if not isinstance(body, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "JSON object required", 400, request_id),
        )

    stream = bool(body.get("stream"))
    try:
        if stream:
            async def event_generator():
                async for chunk in stream_chat(body):
                    yield chunk

            return StreamingResponse(
                event_generator(),
                media_type="text/event-stream",
                headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
            )
        return await complete_chat(body)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, request_id),
        ) from exc
    except RuntimeError as exc:
        msg = str(exc)
        code = 503 if "not configured" in msg else 502
        raise HTTPException(
            status_code=code,
            detail=error_body("upstream_failed" if code == 502 else "unconfigured", msg, code, request_id),
        ) from exc
