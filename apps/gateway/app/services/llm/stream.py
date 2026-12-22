"""SSE streaming generation with Gemini cascade."""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any, Literal

import httpx

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, streams_keys
from app.schemas.api import LlmMessage
from app.services.llm.cascade import (
    COOLDOWN_RATE_LIMITED_S,
    COOLDOWN_SERVER_ERROR_S,
    gemini_light_cascade,
    gemini_model_cascade,
    generation_config,
    mark_unavailable,
    without_thinking,
)
from app.services.llm.generate import _system_text, _to_gemini_contents

logger = logging.getLogger(__name__)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


@streams_keys("google", is_error_chunk=lambda chunk: chunk.startswith("event: error"))
async def stream_text(
    *,
    messages: list[LlmMessage],
    system: str | None = None,
    mode: Literal["answer", "light"] = "answer",
    temperature: float = 0.2,
    max_output_tokens: int = 1024,
    model: str | None = None,
) -> AsyncIterator[str]:
    settings = get_settings()
    api_key = current_key("google")
    if not api_key:
        yield _sse("error", {"code": "unconfigured", "message": "GOOGLE_API_KEY is not configured"})
        return

    contents = _to_gemini_contents(messages)
    if not contents:
        yield _sse("error", {"code": "bad_request", "message": "At least one user/assistant message is required"})
        return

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

    for candidate in cascade:
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{candidate}:streamGenerateContent?alt=sse"
        )
        payload = body
        for _attempt in range(2):
            try:
                async with client.stream(
                    "POST",
                    url,
                    json=payload,
                    headers={"x-goog-api-key": api_key},
                    timeout=60.0,
                ) as resp:
                    if resp.status_code == 400:
                        plain = without_thinking(payload)
                        if plain is None:
                            break
                        payload = plain
                        continue
                    if resp.status_code == 429:
                        mark_unavailable(candidate, COOLDOWN_RATE_LIMITED_S, reason="429")
                        break
                    if resp.status_code >= 500:
                        mark_unavailable(candidate, COOLDOWN_SERVER_ERROR_S, reason=str(resp.status_code))
                        break
                    if resp.status_code >= 400:
                        break

                    emitted = False
                    async for line in resp.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        raw = line[6:].strip()
                        if not raw or raw == "[DONE]":
                            continue
                        try:
                            data = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        parts = (
                            data.get("candidates", [{}])[0]
                            .get("content", {})
                            .get("parts", [])
                        )
                        for part in parts:
                            if part.get("thought"):
                                continue
                            txt = part.get("text")
                            if txt:
                                emitted = True
                                yield _sse("token", {"text": txt})
                    if emitted:
                        yield _sse("done", {"model": candidate, "provider": "gemini"})
                        return
                    break
            except httpx.HTTPError:
                logger.warning("LLM stream HTTP error", extra={"model": candidate}, exc_info=True)
                break
        # try next cascade model

    yield _sse("error", {"code": "upstream_failed", "message": "All Gemini models failed"})
