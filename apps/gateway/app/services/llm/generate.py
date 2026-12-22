"""Non-streaming Gemini generation with cascade."""

from __future__ import annotations

import logging
from typing import Any, Literal

import httpx

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, uses_keys
from app.schemas.api import LlmMessage
from app.services.llm.cascade import (
    COOLDOWN_RATE_LIMITED_S,
    COOLDOWN_SERVER_ERROR_S,
    gemini_light_cascade,
    gemini_model_cascade,
    gemini_text,
    generation_config,
    mark_unavailable,
    without_thinking,
)

logger = logging.getLogger(__name__)


def _to_gemini_contents(messages: list[LlmMessage]) -> list[dict[str, Any]]:
    contents: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "system":
            continue
        role = "model" if msg.role in ("assistant", "model") else "user"
        text = (msg.content or "").strip()
        if text:
            contents.append({"role": role, "parts": [{"text": text}]})
    return contents


def _system_text(messages: list[LlmMessage], system: str | None) -> str | None:
    if system and system.strip():
        return system.strip()
    parts = [m.content.strip() for m in messages if m.role == "system" and m.content.strip()]
    return "\n\n".join(parts) if parts else None


@uses_keys("google")
async def generate_text(
    *,
    messages: list[LlmMessage],
    system: str | None = None,
    mode: Literal["answer", "light"] = "answer",
    temperature: float = 0.2,
    max_output_tokens: int = 1024,
    model: str | None = None,
    timeout: float = 30.0,
) -> tuple[str, str]:
    """Return (text, model_id). Raises RuntimeError when unkeyed or every model fails."""
    settings = get_settings()
    api_key = current_key("google")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not configured")

    contents = _to_gemini_contents(messages)
    if not contents:
        raise ValueError("At least one user/assistant message is required")

    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": generation_config(
            temperature=temperature,
            maxOutputTokens=max_output_tokens,
        ),
    }
    sys_text = _system_text(messages, system)
    if sys_text:
        body["systemInstruction"] = {"parts": [{"text": sys_text}]}

    cascade = (
        gemini_light_cascade(model)
        if mode == "light"
        else gemini_model_cascade(model or settings.gemini_model)
    )
    client = get_http_client()
    last_error = "all models failed"
    for candidate in cascade:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent"
        payload = body
        for _attempt in range(2):
            try:
                response = await client.post(
                    url,
                    json=payload,
                    headers={"x-goog-api-key": api_key},
                    timeout=timeout,
                )
            except httpx.HTTPError as exc:
                last_error = str(exc)
                break
            if response.status_code == 400:
                plain = without_thinking(payload)
                if plain is None:
                    last_error = f"400 from {candidate}"
                    break
                payload = plain
                continue
            if response.status_code == 429:
                mark_unavailable(candidate, COOLDOWN_RATE_LIMITED_S, reason="429")
                last_error = "429"
                break
            if response.status_code >= 500:
                mark_unavailable(candidate, COOLDOWN_SERVER_ERROR_S, reason=str(response.status_code))
                last_error = f"{response.status_code}"
                break
            if response.status_code >= 400:
                last_error = f"{response.status_code} from {candidate}"
                break
            try:
                data = response.json()
            except ValueError:
                last_error = "invalid json"
                break
            cleaned = gemini_text(data).strip()
            if cleaned:
                return cleaned, candidate
            last_error = "empty response"
            break
    raise RuntimeError(last_error)
