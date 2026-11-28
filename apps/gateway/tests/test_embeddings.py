"""Embedding service tests."""

from __future__ import annotations

import httpx
import pytest


def test_local_embeddings(client, auth_headers) -> None:
    resp = client.post(
        "/v1/embeddings",
        headers=auth_headers,
        json={"texts": ["hello world", "ai core"], "taskType": "RETRIEVAL_QUERY"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["provider"] == "local"
    assert body["dims"] == 64
    assert len(body["vectors"]) == 2
    assert len(body["vectors"][0]) == 64


@pytest.mark.asyncio
async def test_google_refuse_silent_fallback(monkeypatch, client, auth_headers) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "google")
    get_settings.cache_clear()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, json={"error": "boom"})

    transport = httpx.MockTransport(handler)
    mock_client = httpx.AsyncClient(transport=transport)
    monkeypatch.setattr("app.services.embeddings.service.get_http_client", lambda: mock_client)

    resp = client.post(
        "/v1/embeddings",
        headers=auth_headers,
        json={"texts": ["hello"]},
    )
    assert resp.status_code in (502, 503)
    detail = resp.json()["detail"]
    assert "refusing" in detail["error"]["message"].lower() or "failed" in detail["error"]["message"].lower()

    await mock_client.aclose()
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    get_settings.cache_clear()
