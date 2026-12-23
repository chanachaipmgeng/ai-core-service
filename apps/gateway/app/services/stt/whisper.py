"""OpenAI Whisper STT."""

from __future__ import annotations

import logging
from typing import Literal

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, has_key, uses_keys

logger = logging.getLogger(__name__)

WhisperLanguage = Literal["en", "th"] | None

_ALLOWED_MIME = {
    "audio/webm",
    "audio/wav",
    "audio/wave",
    "audio/x-wav",
    "audio/mpeg",
    "audio/mp3",
    "audio/mp4",
    "audio/m4a",
    "audio/ogg",
    "audio/flac",
}


def whisper_available() -> bool:
    return has_key("openai")


def normalize_audio_content_type(content_type: str | None, filename: str) -> str:
    raw = (content_type or "").split(";")[0].strip().lower()
    if raw in _ALLOWED_MIME:
        return raw
    lower = filename.lower()
    if lower.endswith(".webm"):
        return "audio/webm"
    if lower.endswith(".wav"):
        return "audio/wav"
    if lower.endswith(".mp3"):
        return "audio/mpeg"
    if lower.endswith(".m4a") or lower.endswith(".mp4"):
        return "audio/mp4"
    if lower.endswith(".ogg"):
        return "audio/ogg"
    if lower.endswith(".flac"):
        return "audio/flac"
    return raw or "application/octet-stream"


@uses_keys("openai")
async def transcribe_whisper(
    *,
    audio: bytes,
    filename: str,
    content_type: str | None,
    language: WhisperLanguage = None,
) -> tuple[str, str]:
    settings = get_settings()
    api_key = current_key("openai")
    if not api_key:
        raise RuntimeError("OpenAI API key is not configured")

    mime = normalize_audio_content_type(content_type, filename)
    if mime not in _ALLOWED_MIME and not mime.startswith("audio/"):
        raise ValueError(f"Unsupported audio type: {mime or 'unknown'}")

    data: dict[str, str] = {
        "model": settings.whisper_model,
        "response_format": "json",
    }
    if language in ("en", "th"):
        data["language"] = language

    files = {
        "file": (
            filename or "audio.webm",
            audio,
            mime if mime.startswith("audio/") else "audio/webm",
        )
    }

    client = get_http_client()
    response = await client.post(
        "https://api.openai.com/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {api_key}"},
        data=data,
        files=files,
        timeout=60.0,
    )
    if response.status_code >= 400:
        logger.warning(
            "Whisper transcription failed",
            extra={"status": response.status_code, "body": response.text[:300]},
        )
        raise RuntimeError(f"Whisper API error ({response.status_code})")

    payload = response.json()
    text = str(payload.get("text") or "").strip()
    if not text:
        raise RuntimeError("Whisper returned an empty transcript")
    return text, settings.whisper_model
