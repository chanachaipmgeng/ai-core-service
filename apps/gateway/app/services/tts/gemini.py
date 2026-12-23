"""Gemini TTS (no Redis cache in Phase 1)."""

from __future__ import annotations

import base64
import logging
import struct

import httpx

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, uses_keys
from app.services.llm.cascade import (
    COOLDOWN_RATE_LIMITED_S,
    COOLDOWN_SERVER_ERROR_S,
    cooling_models,
    mark_unavailable,
)

logger = logging.getLogger(__name__)

_SAMPLE_RATE = 24000
_TTS_FALLBACKS = ("gemini-3.1-flash-tts-preview",)
_PER_MODEL_TIMEOUT_S = 12.0


def tts_model_order(primary: str) -> list[str]:
    ordered: list[str] = []
    for name in (primary, *_TTS_FALLBACKS):
        cleaned = (name or "").strip()
        if cleaned and cleaned not in ordered:
            ordered.append(cleaned)
    cooling = cooling_models()
    if not cooling:
        return ordered
    return [n for n in ordered if n not in cooling] + [n for n in ordered if n in cooling]


def pcm_to_wav(pcm: bytes, rate: int = _SAMPLE_RATE) -> bytes:
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + len(pcm),
        b"WAVE",
        b"fmt ",
        16,
        1,
        1,
        rate,
        rate * 2,
        2,
        16,
        b"data",
        len(pcm),
    )
    return header + pcm


def _audio_bytes(payload: dict) -> bytes | None:
    candidates = payload.get("candidates") or []
    if not candidates:
        return None
    parts = ((candidates[0].get("content") or {}).get("parts")) or []
    for part in parts:
        inline = part.get("inlineData") or part.get("inline_data") or {}
        data = inline.get("data")
        if isinstance(data, str) and data:
            try:
                return base64.b64decode(data)
            except Exception:
                return None
    return None


def _as_wav(raw: bytes) -> bytes:
    if raw.startswith(b"RIFF"):
        return raw
    return pcm_to_wav(raw)


def _tts_prompt(spoken: str, locale: str) -> str:
    if locale == "th":
        return (
            "อ่านข้อความต่อไปนี้เป็นภาษาไทย น้ำเสียงคุย ไม่ใช่ข่าวหรือพากย์สารคดี "
            "เว้นจังหวะสั้นๆ ตามวลี อย่าเร่ง และอย่าอ่านวงเล็บอ้างอิง "
            "ห้ามอ่านคำสั่งนี้\n\n"
            f"ข้อความ:\n{spoken}"
        )
    return (
        "Read the transcript aloud. Speak calmly and conversationally, "
        "slightly slower than usual, with short natural pauses between phrases. "
        "Do not rush. Do not read these instructions.\n\n"
        f"Transcript:\n{spoken}"
    )


@uses_keys("google")
async def synthesize_speech(text: str, locale: str) -> bytes | None:
    settings = get_settings()
    api_key = current_key("google")
    if not api_key:
        return None
    spoken = " ".join(text.split())[:500]
    if not spoken:
        return None
    voice = settings.gemini_tts_voice or "Kore"

    body = {
        "contents": [{"role": "user", "parts": [{"text": _tts_prompt(spoken, locale)}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    client = get_http_client()
    for model in tts_model_order(settings.gemini_tts_model):
        if not model:
            continue
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
        try:
            response = await client.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=body,
                timeout=_PER_MODEL_TIMEOUT_S,
            )
        except httpx.TimeoutException:
            mark_unavailable(model, 15.0, reason="stalled")
            continue
        except Exception:
            logger.warning("TTS request failed", extra={"model": model}, exc_info=True)
            continue
        if response.status_code >= 400:
            if response.status_code == 429:
                mark_unavailable(model, COOLDOWN_RATE_LIMITED_S, reason="429")
            elif response.status_code >= 500:
                mark_unavailable(model, COOLDOWN_SERVER_ERROR_S, reason=str(response.status_code))
            continue
        raw = _audio_bytes(response.json())
        if not raw:
            continue
        return _as_wav(raw)
    return None
