"""Cascade / cooldown unit tests."""

from __future__ import annotations

from app.services.llm.cascade import (
    gemini_model_cascade,
    mark_unavailable,
    reset_cooldowns,
)


def test_cascade_moves_cooling_model_to_back(monkeypatch) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.6-flash")
    get_settings.cache_clear()
    reset_cooldowns()
    mark_unavailable("gemini-3.6-flash", 60.0, reason="test")
    ordered = gemini_model_cascade()
    assert ordered[-1] == "gemini-3.6-flash"
    assert ordered[0] != "gemini-3.6-flash"
    reset_cooldowns()
    get_settings.cache_clear()
