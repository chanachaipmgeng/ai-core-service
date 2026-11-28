"""Shared Gemini model cascade + in-process cooldown (ported from AI_Portfolio)."""

from __future__ import annotations

import logging
import time
from typing import Any

from app.core.settings import get_settings

logger = logging.getLogger(__name__)

GEMINI_MODEL_FALLBACKS: tuple[str, ...] = (
    "gemini-3.6-flash",
    "gemini-3-flash-preview",
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3.5-flash",
)

GEMINI_LIGHT_FALLBACKS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
    "gemini-3-flash-preview",
    "gemini-3.6-flash",
)

GEMINI_STT_FALLBACKS: tuple[str, ...] = (
    "gemini-3.5-transcribe",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-flash-lite-latest",
)

THINKING_MINIMAL: dict[str, str] = {"thinkingLevel": "minimal"}

COOLDOWN_RATE_LIMITED_S = 60.0
COOLDOWN_STALLED_S = 60.0
COOLDOWN_SERVER_ERROR_S = 20.0

_cooling_until: dict[str, float] = {}


def mark_unavailable(model: str, seconds: float, *, reason: str = "") -> None:
    cleaned = (model or "").strip()
    if not cleaned or seconds <= 0:
        return
    _cooling_until[cleaned] = time.monotonic() + seconds
    logger.info(
        "Gemini model cooling down",
        extra={"model": cleaned, "seconds": seconds, "reason": reason},
    )


def cooling_models() -> set[str]:
    now = time.monotonic()
    expired = [name for name, until in _cooling_until.items() if until <= now]
    for name in expired:
        _cooling_until.pop(name, None)
    return set(_cooling_until)


def reset_cooldowns() -> None:
    _cooling_until.clear()


def _ordered(head: str, fallbacks: tuple[str, ...]) -> list[str]:
    ordered: list[str] = []
    for name in (head, *fallbacks):
        cleaned = (name or "").strip()
        if cleaned and cleaned not in ordered:
            ordered.append(cleaned)
    cooling = cooling_models()
    if not cooling:
        return ordered
    healthy = [name for name in ordered if name not in cooling]
    return healthy + [name for name in ordered if name in cooling]


def gemini_model_cascade(primary: str | None = None) -> list[str]:
    settings = get_settings()
    head = (primary or "").strip() or settings.gemini_model.strip()
    return _ordered(head, GEMINI_MODEL_FALLBACKS)


def gemini_light_cascade(primary: str | None = None) -> list[str]:
    settings = get_settings()
    head = (primary or "").strip() or settings.gemini_light_model.strip() or settings.gemini_model.strip()
    return _ordered(head, GEMINI_LIGHT_FALLBACKS)


def gemini_stt_cascade(primary: str | None = None) -> list[str]:
    settings = get_settings()
    head = (primary or "").strip() or settings.gemini_stt_model.strip() or settings.gemini_model.strip()
    return _ordered(head, GEMINI_STT_FALLBACKS)


def generation_config(**overrides: Any) -> dict[str, Any]:
    config: dict[str, Any] = {"thinkingConfig": dict(THINKING_MINIMAL)}
    config.update(overrides)
    return config


def without_thinking(body: dict[str, Any]) -> dict[str, Any] | None:
    config = body.get("generationConfig")
    if not isinstance(config, dict) or "thinkingConfig" not in config:
        return None
    stripped = {key: value for key, value in config.items() if key != "thinkingConfig"}
    return {**body, "generationConfig": stripped}


def gemini_text(data: dict[str, Any]) -> str:
    text = ""
    for cand in data.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            if part.get("thought"):
                continue
            if part.get("text"):
                text += part["text"]
    return text
