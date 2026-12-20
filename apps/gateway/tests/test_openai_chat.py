"""OpenAI-compatible chat completions, including tool calls."""

from __future__ import annotations

import httpx
import pytest


def test_openai_messages_and_tools_map() -> None:
    from app.services.llm.openai_compat import openai_messages_to_gemini, openai_tools_to_gemini

    contents, system = openai_messages_to_gemini(
        [
            {"role": "system", "content": "You are a coder."},
            {"role": "user", "content": "Read the file"},
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call_1",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": '{"path":"a.py"}'},
                    }
                ],
            },
            {"role": "tool", "tool_call_id": "call_1", "content": '{"ok": true}'},
        ]
    )
    assert system == "You are a coder."
    assert contents[0]["role"] == "user"
    assert contents[1]["parts"][0]["functionCall"]["name"] == "read_file"
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "read_file"

    tools = openai_tools_to_gemini(
        [{"type": "function", "function": {"name": "read_file", "parameters": {"type": "object"}}}]
    )
    assert tools is not None
    assert tools[0]["functionDeclarations"][0]["name"] == "read_file"


@pytest.mark.asyncio
async def test_chat_completions_returns_tool_calls(monkeypatch, auth_headers, client) -> None:
    from app.core.settings import get_settings

    monkeypatch.setenv("GOOGLE_API_KEY", "fake-google")
    get_settings.cache_clear()

    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "candidates": [
                    {
                        "content": {
                            "parts": [
                                {"functionCall": {"name": "read_file", "args": {"path": "a.py"}}}
                            ]
                        }
                    }
                ]
            },
        )

    mock_client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("app.services.llm.openai_compat.get_http_client", lambda: mock_client)

    from app.services.llm.cascade import reset_cooldowns

    reset_cooldowns()
    resp = client.post(
        "/v1/chat/completions",
        headers=auth_headers,
        json={
            "model": "gemini-3.6-flash",
            "messages": [{"role": "user", "content": "open a.py"}],
            "tools": [
                {
                    "type": "function",
                    "function": {"name": "read_file", "parameters": {"type": "object"}},
                }
            ],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    choice = body["choices"][0]
    assert choice["finish_reason"] == "tool_calls"
    assert choice["message"]["tool_calls"][0]["function"]["name"] == "read_file"
    await mock_client.aclose()


def test_chat_completions_unconfigured(auth_headers, client) -> None:
    resp = client.post(
        "/v1/chat/completions",
        headers=auth_headers,
        json={"messages": [{"role": "user", "content": "hi"}]},
    )
    assert resp.status_code == 503
