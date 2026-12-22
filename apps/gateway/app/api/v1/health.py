"""Health and readiness endpoints."""

from __future__ import annotations

from fastapi import APIRouter

from app.services.provider_keys import has_key
from app.schemas.api import HealthOut, ReadyOut
from app.services.stt.gemini import gemini_stt_available
from app.services.stt.whisper import whisper_available
from app.services.tts.elevenlabs import elevenlabs_available

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthOut)
async def health() -> HealthOut:
    return HealthOut(status="ok")


@router.get("/ready", response_model=ReadyOut)
async def ready() -> ReadyOut:

    return ReadyOut(
        status="ready",
        providers={
            "gemini": has_key("google"),
            "whisper": whisper_available(),
            "elevenlabs": elevenlabs_available(),
            "stt": gemini_stt_available() or whisper_available(),
            "embeddings_google": has_key("google"),
            "gemini_image": has_key("google"),
        },
    )
