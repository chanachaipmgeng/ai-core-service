"""OpenAI-compatible chat completions mapped onto Gemini generate.

Hermes and other OpenAI clients POST ``/v1/chat/completions`` with optional
``tools``. This module translates that contract to Gemini ``generateContent``
and returns an OpenAI-shaped body, including ``tool_calls``.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.http_client import get_http_client
from app.services.provider_keys import current_key, uses_keys
from app.services.llm.cascade import (
    COOLDOWN_RATE_LIMITED_S,
    COOLDOWN_SERVER_ERROR_S,
    gemini_model_cascade,
    gemini_text,
    generation_config,
    mark_unavailable,
    without_thinking,
)

logger = logging.getLogger(__name__)


def _as_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and item.get("type") in (None, "text"):
                parts.append(str(item.get("text") or ""))
        return "".join(parts)
    return str(content)


def openai_tools_to_gemini(tools: list[Any] | None) -> list[dict[str, Any]] | None:
    if not tools:
        return None
    decls: list[dict[str, Any]] = []
    for tool in tools:
        if not isinstance(tool, dict):
            continue
        fn = tool.get("function") if tool.get("type") in (None, "function") else None
        if not isinstance(fn, dict):
            fn = tool if tool.get("name") else None
        if not isinstance(fn, dict) or not fn.get("name"):
            continue
        decl: dict[str, Any] = {"name": str(fn["name"])}
        if fn.get("description"):
            decl["description"] = str(fn["description"])
        params = fn.get("parameters")
        if isinstance(params, dict):
            decl["parameters"] = params
        decls.append(decl)
    if not decls:
        return None
    return [{"functionDeclarations": decls}]


def openai_messages_to_gemini(
    messages: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], str | None]:
    """Return (contents, system). Tool results become Gemini functionResponse parts."""
    contents: list[dict[str, Any]] = []
    system_parts: list[str] = []
    id_to_name: dict[str, str] = {}

    for raw in messages:
        if not isinstance(raw, dict):
            continue
        role = str(raw.get("role") or "user")
        if role == "system":
            text = _as_text(raw.get("content")).strip()
            if text:
                system_parts.append(text)
            continue
        if role == "tool":
            call_id = str(raw.get("tool_call_id") or "")
            name = id_to_name.get(call_id) or str(raw.get("name") or "tool")
            payload_text = _as_text(raw.get("content"))
            try:
                parsed = json.loads(payload_text) if payload_text else {}
            except json.JSONDecodeError:
                parsed = {"result": payload_text}
            if not isinstance(parsed, dict):
                parsed = {"result": parsed}
            contents.append(
                {
                    "role": "user",
                    "parts": [{"functionResponse": {"name": name, "response": parsed}}],
                }
            )
            continue

        gemini_role = "model" if role in ("assistant", "model") else "user"
        parts: list[dict[str, Any]] = []
        text = _as_text(raw.get("content")).strip()
        if text:
            parts.append({"text": text})
        for call in raw.get("tool_calls") or []:
            if not isinstance(call, dict):
                continue
            fn = call.get("function") if isinstance(call.get("function"), dict) else {}
            name = str(fn.get("name") or call.get("name") or "")
            if not name:
                continue
            call_id = str(call.get("id") or f"call_{uuid.uuid4().hex[:12]}")
            id_to_name[call_id] = name
            args_raw = fn.get("arguments") if fn else call.get("arguments")
            if isinstance(args_raw, str):
                try:
                    args = json.loads(args_raw) if args_raw.strip() else {}
                except json.JSONDecodeError:
                    args = {"raw": args_raw}
            elif isinstance(args_raw, dict):
                args = args_raw
            else:
                args = {}
            parts.append({"functionCall": {"name": name, "args": args}})
        if parts:
            contents.append({"role": gemini_role, "parts": parts})

    system = "\n\n".join(system_parts) if system_parts else None
    return contents, system


def gemini_to_openai_message(data: dict[str, Any]) -> dict[str, Any]:
    text = gemini_text(data).strip()
    tool_calls: list[dict[str, Any]] = []
    for cand in data.get("candidates") or []:
        for part in (cand.get("content") or {}).get("parts") or []:
            fc = part.get("functionCall")
            if not isinstance(fc, dict) or not fc.get("name"):
                continue
            args = fc.get("args") if isinstance(fc.get("args"), dict) else {}
            tool_calls.append(
                {
                    "id": f"call_{uuid.uuid4().hex[:12]}",
                    "type": "function",
                    "function": {
                        "name": str(fc["name"]),
                        "arguments": json.dumps(args, ensure_ascii=False),
                    },
                }
            )
    message: dict[str, Any] = {"role": "assistant", "content": text or None}
    finish = "stop"
    if tool_calls:
        message["tool_calls"] = tool_calls
        finish = "tool_calls"
        if not text:
            message["content"] = None
    return {"message": message, "finish_reason": finish}


@uses_keys("google")
async def complete_chat(body: dict[str, Any]) -> dict[str, Any]:

    api_key = current_key("google")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not configured")

    messages = body.get("messages") or []
    if not isinstance(messages, list) or not messages:
        raise ValueError("messages must be a non-empty array")

    contents, system = openai_messages_to_gemini(messages)
    if not contents:
        raise ValueError("At least one user/assistant/tool message is required")

    temperature = float(body.get("temperature") if body.get("temperature") is not None else 0.2)
    max_tokens = int(body.get("max_tokens") or body.get("max_completion_tokens") or 4096)
    model = str(body.get("model") or "").strip() or None
    gemini_tools = openai_tools_to_gemini(body.get("tools") if isinstance(body.get("tools"), list) else None)

    payload: dict[str, Any] = {
        "contents": contents,
        "generationConfig": generation_config(
            temperature=temperature,
            maxOutputTokens=max(1, max_tokens),
        ),
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    if gemini_tools:
        payload["tools"] = gemini_tools

    cascade = gemini_model_cascade(model)
    client = get_http_client()
    last_error = "all models failed"
    for candidate in cascade:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{candidate}:generateContent"
        attempt_payload = payload
        for _attempt in range(2):
            try:
                response = await client.post(
                    url,
                    json=attempt_payload,
                    headers={"x-goog-api-key": api_key},
                    timeout=120.0,
                )
            except httpx.HTTPError as exc:
                last_error = str(exc)
                break
            if response.status_code == 400:
                plain = without_thinking(attempt_payload)
                if plain is None:
                    last_error = f"400 from {candidate}"
                    break
                attempt_payload = plain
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
                last_error = f"{response.status_code} from {candidate}: {response.text[:200]}"
                break
            try:
                data = response.json()
            except ValueError:
                last_error = "invalid json"
                break
            mapped = gemini_to_openai_message(data)
            if mapped["message"].get("content") or mapped["message"].get("tool_calls"):
                created = int(time.time())
                return {
                    "id": f"chatcmpl_{uuid.uuid4().hex[:24]}",
                    "object": "chat.completion",
                    "created": created,
                    "model": candidate,
                    "choices": [
                        {
                            "index": 0,
                            "message": mapped["message"],
                            "finish_reason": mapped["finish_reason"],
                        }
                    ],
                    "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
                }
            last_error = "empty response"
            break
    raise RuntimeError(last_error)


async def stream_chat(body: dict[str, Any]) -> AsyncIterator[str]:
    """Emit OpenAI SSE chunks. Tool-call turns are sent as one delta then [DONE]."""
    result = await complete_chat(body)
    choice = (result.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    chunk_id = result["id"]
    created = result["created"]
    model = result["model"]

    def pack(delta: dict[str, Any], finish: str | None) -> str:
        payload = {
            "id": chunk_id,
            "object": "chat.completion.chunk",
            "created": created,
            "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"

    yield pack({"role": "assistant"}, None)
    if message.get("tool_calls"):
        yield pack({"tool_calls": message["tool_calls"]}, None)
        yield pack({}, "tool_calls")
    else:
        text = message.get("content") or ""
        if text:
            yield pack({"content": text}, None)
        yield pack({}, "stop")
    yield "data: [DONE]\n\n"
