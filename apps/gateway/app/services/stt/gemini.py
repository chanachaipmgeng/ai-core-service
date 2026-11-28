"""Gemini STT with cascade."""

from __future__ import annotations

import base64
import logging
from typing import Literal

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.llm.cascade import (
    COOLDOWN_RATE_LIMITED_S,
    COOLDOWN_SERVER_ERROR_S,
    gemini_stt_cascade,
    mark_unavailable,
)
from app.services.stt.whisper import normalize_audio_content_type

logger = logging.getLogger(__name__)

SttLanguage = Literal["en", "th"] | None
_TRY_NEXT = frozenset({404, 429, 500, 502, 503, 504})
_PER_MODEL_TIMEOUT_S = 20.0


class GeminiSttError(RuntimeError):
    def __init__(self, status: int) -> None:
        self.status = status
        super().__init__(f"Gemini STT error ({status})")


def gemini_stt_available() -> bool:
    return bool(get_settings().google_api_key.strip())


def _is_dedicated_transcriber(model: str) -> bool:
    return "transcribe" in model.lower()


def _normalize_audio_mime(content_type: str | None, filename: str) -> str:
    mime = normalize_audio_content_type(content_type, filename)
    if mime == "video/webm" or mime.endswith("/webm"):
        return "audio/webm"
    if not mime.startswith("audio/"):
        lower = (filename or "").lower()
        if lower.endswith(".webm"):
            return "audio/webm"
        if lower.endswith(".wav"):
            return "audio/wav"
        if lower.endswith(".ogg"):
            return "audio/ogg"
        return "audio/webm"
    return mime


def _transcribe_prompt(language: SttLanguage) -> str:
    if language == "th":
        return (
            "You are an expert transcriber. Transcribe the following spoken audio to text. "
            "The speaker is using Thai, possibly mixed with English technical terms. "
            "Please listen carefully and write down exactly what was said in Thai. "
            "Return ONLY the transcript. Do not include any quotes, labels, or commentary."
        )
    if language == "en":
        return (
            "You are an expert transcriber. Transcribe the following spoken audio to text. "
            "The speaker is using English. "
            "Return ONLY the transcript. Do not include any quotes, labels, or commentary."
        )
    return (
        "You are an expert transcriber. Transcribe the spoken audio to text exactly. "
        "Return ONLY the transcript. Do not include any quotes, labels, or commentary."
    )


async def transcribe_gemini(
    *,
    audio: bytes,
    filename: str,
    content_type: str | None,
    language: SttLanguage = None,
) -> tuple[str, str]:
    settings = get_settings()
    api_key = settings.google_api_key.strip()
    if not api_key:
        raise GeminiSttError(503)

    mime = _normalize_audio_mime(content_type, filename)
    body = {
        "contents": [
            {
                "role": "user",
                "parts": [
                    {"text": _transcribe_prompt(language)},
                    {
                        "inline_data": {
                            "mime_type": mime,
                            "data": base64.b64encode(audio).decode("ascii"),
                        }
                    },
                ],
            }
        ],
        "generationConfig": {"temperature": 0.0, "maxOutputTokens": 1024},
    }

    last_status = 502
    client = get_http_client()
    for model in gemini_stt_cascade():
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        response = await client.post(
            url,
            json=body,
            headers={"x-goog-api-key": api_key},
            timeout=_PER_MODEL_TIMEOUT_S,
        )
        if response.status_code in _TRY_NEXT:
            last_status = response.status_code
            if response.status_code == 429:
                mark_unavailable(model, COOLDOWN_RATE_LIMITED_S, reason="429")
            elif response.status_code >= 500:
                mark_unavailable(model, COOLDOWN_SERVER_ERROR_S, reason=str(response.status_code))
            continue
        if response.status_code >= 400:
            raise GeminiSttError(response.status_code)

        payload = response.json()
        parts: list[str] = []
        for cand in payload.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                text = part.get("text")
                if text:
                    parts.append(str(text))
        text = "".join(parts).strip()
        if not text:
            if _is_dedicated_transcriber(model):
                return "", model
            last_status = 502
            continue
        if len(text) >= 2 and text[0] == text[-1] and text[0] in "\"'“”":
            text = text[1:-1].strip()
        return text, model

    raise GeminiSttError(last_status)
