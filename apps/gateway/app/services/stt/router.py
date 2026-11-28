"""STT provider router: Gemini preferred, Whisper fallback."""

from __future__ import annotations

from typing import Literal

from app.services.stt.gemini import GeminiSttError, gemini_stt_available, transcribe_gemini
from app.services.stt.whisper import whisper_available, transcribe_whisper

SttLanguage = Literal["en", "th"] | None
SttProvider = Literal["auto", "gemini", "whisper"]


async def transcribe(
    *,
    audio: bytes,
    filename: str,
    content_type: str | None,
    language: SttLanguage = None,
    provider: SttProvider = "auto",
) -> tuple[str, Literal["gemini", "whisper"], str | None]:
    prefer = provider
    if prefer == "auto":
        if gemini_stt_available():
            prefer = "gemini"
        elif whisper_available():
            prefer = "whisper"
        else:
            raise RuntimeError("Speech-to-text is not configured")

    if prefer == "gemini":
        try:
            text, model = await transcribe_gemini(
                audio=audio,
                filename=filename,
                content_type=content_type,
                language=language,
            )
            return text, "gemini", model
        except GeminiSttError:
            if whisper_available():
                text, model = await transcribe_whisper(
                    audio=audio,
                    filename=filename,
                    content_type=content_type,
                    language=language,
                )
                return text, "whisper", model
            raise

    text, model = await transcribe_whisper(
        audio=audio,
        filename=filename,
        content_type=content_type,
        language=language,
    )
    return text, "whisper", model
