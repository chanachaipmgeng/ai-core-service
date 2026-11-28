"""LLM generate with mocked Gemini HTTP."""

from __future__ import annotations

import json

import httpx
import pytest


@pytest.mark.asyncio
async def test_generate_text_cascade(monkeypatch, auth_headers, client) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google")
    get_settings.cache_clear()

    calls: list[str] = []

    async def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "gemini-3.6-flash" in str(request.url):
            return httpx.Response(429, json={"error": "rate"})
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "hello from lite"}]}}]},
        )

    transport = httpx.MockTransport(handler)
    mock_client = httpx.AsyncClient(transport=transport)

    monkeypatch.setattr("app.services.llm.generate.get_http_client", lambda: mock_client)
    monkeypatch.setattr("app.core.http_client.get_http_client", lambda: mock_client)

    from app.services.llm.cascade import reset_cooldowns

    reset_cooldowns()

    resp = client.post(
        "/v1/llm/generate",
        headers=auth_headers,
        json={"messages": [{"role": "user", "content": "hi"}], "mode": "answer"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["text"] == "hello from lite"
    assert body["provider"] == "gemini"
    assert len(calls) >= 2

    await mock_client.aclose()
    get_settings.cache_clear()
    reset_cooldowns()


@pytest.mark.asyncio
async def test_stream_tokens(monkeypatch, auth_headers, client) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google")
    get_settings.cache_clear()

    sse_payload = (
        "data: "
        + json.dumps({"candidates": [{"content": {"parts": [{"text": "Hi"}]}}]})
        + "\n\n"
    )

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=sse_payload.encode("utf-8"), headers={"content-type": "text/event-stream"})

    transport = httpx.MockTransport(handler)
    mock_client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr("app.services.llm.stream.get_http_client", lambda: mock_client)

    from app.services.llm.cascade import reset_cooldowns

    reset_cooldowns()

    with client.stream(
        "POST",
        "/v1/llm/stream",
        headers=auth_headers,
        json={"messages": [{"role": "user", "content": "hi"}]},
    ) as resp:
        assert resp.status_code == 200
        text = "".join(resp.iter_text())
        assert "event: token" in text
        assert "Hi" in text
        assert "event: done" in text

    await mock_client.aclose()
    get_settings.cache_clear()
    reset_cooldowns()
