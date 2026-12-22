"""ElevenLabs TTS (no Redis cache in Phase 1)."""

from __future__ import annotations

import logging

import httpx

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, has_key, uses_keys

logger = logging.getLogger(__name__)

_TIMEOUT_S = 15.0
_DEFAULT_MODEL = "eleven_multilingual_v2"


def elevenlabs_available() -> bool:
    settings = get_settings()
    return bool(has_key("elevenlabs") and settings.elevenlabs_voice_id.strip())


@uses_keys("elevenlabs")
async def synthesize_speech_elevenlabs(
    text: str,
    locale: str,
    *,
    voice_id: str | None = None,
) -> tuple[bytes, str] | None:
    settings = get_settings()
    api_key = current_key("elevenlabs")
    resolved_voice = (voice_id or settings.elevenlabs_voice_id or "").strip()
    if not api_key or not resolved_voice:
        return None

    spoken = " ".join(text.split())[:500]
    if not spoken:
        return None

    url = (
        f"https://api.elevenlabs.io/v1/text-to-speech/{resolved_voice}/stream"
        f"?optimize_streaming_latency=3&output_format=mp3_44100_128"
    )
    headers = {
        "xi-api-key": api_key,
        "Content-Type": "application/json",
        "Accept": "audio/mpeg",
    }
    body = {
        "text": spoken,
        "model_id": _DEFAULT_MODEL,
        "language_code": "th" if (locale or "").lower().startswith("th") else "en",
    }
    client = get_http_client()
    try:
        async with client.stream("POST", url, headers=headers, json=body, timeout=_TIMEOUT_S) as response:
            if response.status_code >= 400:
                return None
            chunks: list[bytes] = []
            async for chunk in response.aiter_bytes():
                if chunk:
                    chunks.append(chunk)
            raw = b"".join(chunks)
    except httpx.TimeoutException:
        logger.warning("ElevenLabs TTS timed out")
        return None
    except Exception:
        logger.warning("ElevenLabs TTS request failed", exc_info=True)
        return None

    if not raw:
        return None
    return raw, "audio/mpeg"
