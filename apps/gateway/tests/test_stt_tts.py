"""STT / TTS router tests with mocks."""

from __future__ import annotations

import httpx
import pytest


@pytest.mark.asyncio
async def test_stt_gemini(monkeypatch, client, auth_headers) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake")
    get_settings.cache_clear()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"text": "สวัสดี"}]}}]},
        )

    transport = httpx.MockTransport(handler)
    mock_client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr("app.services.stt.gemini.get_http_client", lambda: mock_client)

    from app.services.llm.cascade import reset_cooldowns

    reset_cooldowns()

    resp = client.post(
        "/v1/stt",
        headers=auth_headers,
        files={"file": ("clip.webm", b"fake-audio-bytes", "audio/webm")},
        data={"language": "th", "provider": "gemini"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["text"] == "สวัสดี"
    assert body["provider"] == "gemini"

    await mock_client.aclose()
    get_settings.cache_clear()
    reset_cooldowns()


@pytest.mark.asyncio
async def test_tts_gemini(monkeypatch, client, auth_headers) -> None:
    import base64
    import struct

    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake")
    get_settings.cache_clear()

    # Minimal PCM payload
    pcm = struct.pack("<" + "h" * 100, *([0] * 100))
    b64 = base64.b64encode(pcm).decode("ascii")

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"candidates": [{"content": {"parts": [{"inlineData": {"data": b64}}]}}]},
        )

    transport = httpx.MockTransport(handler)
    mock_client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr("app.services.tts.gemini.get_http_client", lambda: mock_client)

    from app.services.llm.cascade import reset_cooldowns

    reset_cooldowns()

    resp = client.post(
        "/v1/tts",
        headers=auth_headers,
        json={"text": "Hello there", "locale": "en", "provider": "gemini"},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("X-TTS-Provider") == "gemini"
    assert resp.content.startswith(b"RIFF")

    await mock_client.aclose()
    get_settings.cache_clear()
    reset_cooldowns()
