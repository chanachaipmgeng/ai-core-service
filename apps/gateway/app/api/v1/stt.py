"""Speech-to-text route."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.core.auth import error_body, require_api_key
from app.core.settings import get_settings
from app.schemas.api import SttResponse
from app.services.stt.gemini import GeminiSttError
from app.services.stt.router import transcribe

router = APIRouter(prefix="/v1", tags=["stt"], dependencies=[Depends(require_api_key)])


@router.post("/stt", response_model=SttResponse)
async def stt_transcribe(
    request: Request,
    file: UploadFile = File(...),
    language: Literal["en", "th"] | None = Form(default=None),
    provider: Literal["auto", "gemini", "whisper"] = Form(default="auto"),
) -> SttResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    settings = get_settings()
    audio = await file.read()
    if not audio:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "Empty audio upload", 400, request_id),
        )
    if len(audio) > settings.stt_max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=error_body(
                "payload_too_large",
                f"Audio exceeds {settings.stt_max_bytes} bytes",
                413,
                request_id,
            ),
        )

    filename = file.filename or "audio.webm"
    try:
        text, used_provider, model = await transcribe(
            audio=audio,
            filename=filename,
            content_type=file.content_type,
            language=language,
            provider=provider,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, request_id),
        ) from exc
    except GeminiSttError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=error_body("upstream_failed", f"STT failed ({exc.status})", 502, request_id),
        ) from exc
    except RuntimeError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_body("unconfigured", str(exc), 503, request_id),
        ) from exc

    return SttResponse(text=text, provider=used_provider, model=model, language=language)
