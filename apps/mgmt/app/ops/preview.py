"""Short, secret-free previews for the audit log."""

from __future__ import annotations

import json

from fastapi import Request
from fastapi.responses import Response

_PREVIEW = 1500


def input_preview(request: Request, raw: bytes) -> str:
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        return f"multipart/form-data ({len(raw)} bytes)"
    return clip_bytes(raw)


def clip_bytes(raw: bytes, limit: int = _PREVIEW) -> str:
    if not raw:
        return ""
    text = raw[:limit].decode("utf-8", errors="replace")
    if "\x00" in text:
        return f"<{len(raw)} bytes>"
    if len(raw) > limit:
        return text + "…"
    return text


def error_text(status: int, output: str) -> str | None:
    if status < 400:
        return None
    message = _message_from_body(output)
    if message:
        return message[:500]
    if output:
        return output[:500]
    return f"HTTP {status}"


def _message_from_body(output: str) -> str | None:
    if not output or output.startswith("<"):
        return None
    try:
        data = json.loads(output)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None
    detail = data.get("detail", data)
    if isinstance(detail, dict):
        err = detail.get("error", detail)
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])
        if isinstance(detail.get("message"), str):
            return detail["message"]
    return None


async def materialize(response: Response) -> tuple[bytes, Response]:
    """Read a middleware response so the audit preview and the client share one body."""
    body = getattr(response, "body", b"") or b""
    if body:
        return body, response
    iterator = getattr(response, "body_iterator", None)
    if iterator is None:
        return b"", response
    chunks: list[bytes] = []
    async for chunk in iterator:
        if isinstance(chunk, str):
            chunk = chunk.encode("utf-8")
        chunks.append(chunk)
    raw = b"".join(chunks)
    headers: dict[str, str] = {}
    for key, value in response.headers.items():
        if key.lower() in {"content-length", "content-type"}:
            continue
        headers[key] = value
    media = response.media_type or response.headers.get("content-type")
    rebuilt = Response(content=raw, status_code=response.status_code, headers=headers, media_type=media)
    rebuilt.background = response.background
    return raw, rebuilt
