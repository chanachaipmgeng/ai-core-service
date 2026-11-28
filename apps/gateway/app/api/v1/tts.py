"""Text-to-speech route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.core.auth import error_body, require_api_key
from app.schemas.api import TtsRequest
from app.services.tts.router import synthesize

router = APIRouter(prefix="/v1", tags=["tts"], dependencies=[Depends(require_api_key)])


@router.post("/tts")
async def tts_synthesize(body: TtsRequest, request: Request) -> Response:
    request_id = getattr(request.state, "request_id", "unknown")
    text = (body.text or "").strip()
    if not text:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "text is required", 400, request_id),
        )

    audio, mime, provider = await synthesize(
        text,
        body.locale or "en",
        prefer=body.provider,
        voice_id=body.voice_id,
    )
    if not audio:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=error_body(
                "unconfigured",
                "No TTS provider succeeded (configure GOOGLE_API_KEY and/or ELEVENLABS_*)",
                503,
                request_id,
            ),
        )
    return Response(
        content=audio,
        media_type=mime,
        headers={"X-TTS-Provider": provider, "X-Request-ID": request_id},
    )
