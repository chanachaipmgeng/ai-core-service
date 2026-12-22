"""Managed provider keys: ordering, env fallback, and failover on key errors (ADR-026)."""

from __future__ import annotations

import httpx
import pytest


@pytest.fixture(autouse=True)
def _fresh_keys():
    from app.services import provider_keys
    from app.services.llm.cascade import reset_cooldowns

    provider_keys.reset_provider_keys()
    reset_cooldowns()
    yield
    provider_keys.reset_provider_keys()
    reset_cooldowns()


def _hooked(handler) -> httpx.AsyncClient:
    from app.services.provider_keys import record_response_status

    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        event_hooks={"response": [record_response_status]},
    )


def test_managed_keys_come_before_env(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.services import provider_keys

    monkeypatch.setenv("GOOGLE_API_KEY", "env-key")
    get_settings.cache_clear()
    provider_keys.set_managed_keys({"google": ["managed-1", "managed-2", "env-key"]})

    assert provider_keys._ordered("google") == ["managed-1", "managed-2", "env-key"]
    assert provider_keys.has_key("google")
    assert not provider_keys.has_key("openai") or get_settings().openai_api_key
    get_settings.cache_clear()


def test_cooling_key_moves_last(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.services import provider_keys

    monkeypatch.setenv("GOOGLE_API_KEY", "")
    get_settings.cache_clear()
    provider_keys.set_managed_keys({"google": ["a", "b"]})
    provider_keys.cooldown("a", 60)
    assert provider_keys._ordered("google") == ["b", "a"]
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_generate_fails_over_on_402(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.schemas.api import LlmMessage
    from app.services import provider_keys
    from app.services.llm.generate import generate_text

    monkeypatch.setenv("GOOGLE_API_KEY", "")
    get_settings.cache_clear()
    provider_keys.set_managed_keys({"google": ["unpaid-key", "good-key"]})
    seen: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        key = request.headers.get("x-goog-api-key", "")
        seen.append(key)
        if key == "unpaid-key":
            return httpx.Response(402, json={"error": "payment required"})
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    mock = _hooked(handler)
    monkeypatch.setattr("app.services.llm.generate.get_http_client", lambda: mock)

    text, _model = await generate_text(messages=[LlmMessage(role="user", content="hi")])
    assert text == "ok"
    assert "unpaid-key" in seen and seen[-1] == "good-key"
    # The rejected key now sorts last for the next call.
    assert provider_keys._ordered("google")[0] == "good-key"
    await mock.aclose()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_other_errors_do_not_fail_over(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.schemas.api import LlmMessage
    from app.services import provider_keys
    from app.services.llm.generate import generate_text

    monkeypatch.setenv("GOOGLE_API_KEY", "")
    get_settings.cache_clear()
    provider_keys.set_managed_keys({"google": ["k1", "k2"]})
    seen: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request.headers.get("x-goog-api-key", ""))
        return httpx.Response(404, json={"error": "no model"})

    mock = _hooked(handler)
    monkeypatch.setattr("app.services.llm.generate.get_http_client", lambda: mock)
    with pytest.raises(RuntimeError):
        await generate_text(messages=[LlmMessage(role="user", content="hi")])
    assert set(seen) == {"k1"}
    await mock.aclose()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_stream_fails_over_before_first_token(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.schemas.api import LlmMessage
    from app.services import provider_keys
    from app.services.llm.stream import stream_text

    monkeypatch.setenv("GOOGLE_API_KEY", "")
    get_settings.cache_clear()
    provider_keys.set_managed_keys({"google": ["limited", "fresh"]})

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-goog-api-key") == "limited":
            return httpx.Response(429, json={"error": "rate"})
        body = 'data: {"candidates":[{"content":{"parts":[{"text":"hi"}]}}]}\n\n'
        return httpx.Response(200, text=body, headers={"content-type": "text/event-stream"})

    mock = _hooked(handler)
    monkeypatch.setattr("app.services.llm.stream.get_http_client", lambda: mock)
    chunks = [c async for c in stream_text(messages=[LlmMessage(role="user", content="q")])]
    assert chunks[0].startswith("event: token")
    assert any(c.startswith("event: done") for c in chunks)
    await mock.aclose()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_refresh_pulls_from_bff(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.services import provider_keys

    monkeypatch.setenv("PROVIDER_KEYS_URL", "http://mgmt.test")
    monkeypatch.setenv("CORE_API_KEYS", "svc-key")
    get_settings.cache_clear()
    auth: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/mgmt/provider-keys/resolve"
        auth.append(request.headers.get("x-api-key", ""))
        return httpx.Response(200, json={"keys": {"google": ["from-bff"], "openai": []}})

    mock = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.services.provider_keys.get_http_client", lambda: mock)
    await provider_keys.refresh(force=True)
    assert provider_keys._managed == {"google": ["from-bff"]}
    assert auth == ["svc-key"]
    await mock.aclose()
    get_settings.cache_clear()


@pytest.mark.asyncio
async def test_refresh_failure_keeps_cached_keys(monkeypatch) -> None:
    from app.core.settings import get_settings
    from app.services import provider_keys

    monkeypatch.setenv("PROVIDER_KEYS_URL", "http://mgmt.test")
    get_settings.cache_clear()
    provider_keys.set_managed_keys({"google": ["cached"]})

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)

    mock = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.services.provider_keys.get_http_client", lambda: mock)
    await provider_keys.refresh(force=True)
    assert provider_keys._managed == {"google": ["cached"]}
    await mock.aclose()
    get_settings.cache_clear()
