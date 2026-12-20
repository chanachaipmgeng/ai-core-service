"""Nano Banana 3 generate with mocked Gemini HTTP."""

from __future__ import annotations

import base64

import httpx
import pytest

PNG = base64.b64encode(b"\x89PNG\r\n\x1a\nfake-image").decode("ascii")


@pytest.mark.asyncio
async def test_generate_image_returns_inline_png(monkeypatch, auth_headers, client) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google")
    get_settings.cache_clear()

    seen: dict[str, object] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["body"] = request.content
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"text": "icon ready", "thought": True},
                                {"text": "here is the icon"},
                                {"inlineData": {"mimeType": "image/png", "data": PNG}},
                            ]
                        }
                    }
                ]
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.services.images.generate.get_http_client", lambda: mock_client)

    resp = client.post(
        "/v1/images/generate",
        headers=auth_headers,
        json={
            "prompt": "brass compass app icon",
            "aspectRatio": "1:1",
            "imageSize": "1K",
            "background": "transparent",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["mimeType"] == "image/png"
    assert body["imageBase64"] == PNG
    assert body["model"] == "gemini-nano-banana-3"
    assert body["liveModel"] is True
    assert body["text"] == "here is the icon"
    assert "gemini-nano-banana-3:generateContent" in str(seen["url"])
    payload = seen["body"]
    assert isinstance(payload, (bytes, bytearray))
    assert b"TRANSPARENT" in payload
    assert b"responseModalities" in payload
    assert b"imageOutputOptions" not in payload

    await mock_client.aclose()
    get_settings.cache_clear()


def test_generate_image_unconfigured(auth_headers, client) -> None:
    resp = client.post(
        "/v1/images/generate",
        headers=auth_headers,
        json={"prompt": "empty state illustration"},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]["error"]
    assert detail["code"] == "unconfigured"


def test_generate_image_rejects_bad_prompt(auth_headers, client) -> None:
    resp = client.post("/v1/images/generate", headers=auth_headers, json={"prompt": "  "})
    assert resp.status_code == 400
