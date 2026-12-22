"""TTS provider router with sticky provider support."""

from __future__ import annotations

from app.core.settings import get_settings
from app.services.provider_keys import has_key
from app.services.tts.elevenlabs import elevenlabs_available, synthesize_speech_elevenlabs
from app.services.tts.gemini import synthesize_speech as synthesize_speech_gemini


async def synthesize(
    text: str,
    locale: str,
    *,
    prefer: str | None = None,
    voice_id: str | None = None,
) -> tuple[bytes | None, str, str]:
    """Return (audio, media_type, provider)."""
    settings = get_settings()
    mode = (settings.tts_provider or "auto").strip().lower()
    sticky = (prefer or "").strip().lower()

    async def _gemini() -> tuple[bytes | None, str, str]:
        wav = await synthesize_speech_gemini(text, locale)
        return wav, "audio/wav", "gemini"

    async def _elevenlabs() -> tuple[bytes | None, str, str]:
        result = await synthesize_speech_elevenlabs(text, locale, voice_id=voice_id)
        if not result:
            return None, "audio/mpeg", "elevenlabs"
        audio, mime = result
        return audio, mime, "elevenlabs"

    if mode == "gemini":
        order = ["gemini"]
    elif mode == "elevenlabs":
        order = ["elevenlabs"]
    elif sticky in ("gemini", "elevenlabs"):
        order = [sticky]
    else:
        order = ["gemini", "elevenlabs"]

    last_provider = order[-1]
    for name in order:
        last_provider = name
        if name == "gemini":
            if not has_key("google"):
                continue
            audio, mime, provider = await _gemini()
        else:
            if not elevenlabs_available() and not voice_id:
                continue
            audio, mime, provider = await _elevenlabs()
        if audio:
            return audio, mime, provider
    return None, "audio/wav", last_provider
