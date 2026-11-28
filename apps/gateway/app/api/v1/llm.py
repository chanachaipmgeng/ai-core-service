"""LLM generate + stream routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse

from app.core.auth import error_body, require_api_key
from app.schemas.api import LlmGenerateRequest, LlmGenerateResponse
from app.services.llm.generate import generate_text
from app.services.llm.stream import stream_text

router = APIRouter(prefix="/v1/llm", tags=["llm"], dependencies=[Depends(require_api_key)])


@router.post("/generate", response_model=LlmGenerateResponse)
async def llm_generate(body: LlmGenerateRequest, request: Request) -> LlmGenerateResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    try:
        text, model = await generate_text(
            messages=body.messages,
            system=body.system,
            mode=body.mode,
            temperature=body.temperature,
            max_output_tokens=body.max_output_tokens,
            model=body.model,
        )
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
    return LlmGenerateResponse(text=text, model=model, provider="gemini")


@router.post("/stream")
async def llm_stream(body: LlmGenerateRequest) -> StreamingResponse:
    async def event_generator():
        async for chunk in stream_text(
            messages=body.messages,
            system=body.system,
            mode=body.mode,
            temperature=body.temperature,
            max_output_tokens=body.max_output_tokens,
            model=body.model,
        ):
            yield chunk

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
