"""Load one document from text, base64, or an http(s) URL.

Callers pass bytes into OCR. This module does not interpret images.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from urllib.parse import urlparse

import httpx

from app.core.http_client import get_http_client


class DocumentError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class LoadedDocument:
    data: bytes
    media_type: str | None
    filename: str | None
    source: str


def media_type_of(spec: dict) -> str | None:
    for key in ("media_type", "mediaType", "content_type"):
        value = spec.get(key)
        if isinstance(value, str) and value.strip():
            return value.split(";", 1)[0].strip().lower()
    file = spec.get("file")
    if isinstance(file, dict):
        nested = file.get("content_type") or file.get("media_type")
        if isinstance(nested, str) and nested.strip():
            return nested.split(";", 1)[0].strip().lower()
    return None


def filename_of(spec: dict) -> str | None:
    for key in ("filename", "file_name"):
        value = spec.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()[:200]
    file = spec.get("file")
    if isinstance(file, dict):
        nested = file.get("filename")
        if isinstance(nested, str) and nested.strip():
            return nested.strip()[:200]
    return None


def has_document_source(spec: dict) -> bool:
    if isinstance(spec.get("text"), str) and spec["text"].strip():
        return True
    if isinstance(spec.get("base64"), str) and spec["base64"].strip():
        return True
    if isinstance(spec.get("url"), str) and spec["url"].strip():
        return True
    file = spec.get("file")
    return isinstance(file, dict) and isinstance(file.get("base64"), str) and bool(file["base64"].strip())


async def load_document(spec: dict, *, max_bytes: int) -> LoadedDocument:
    """Resolve one spec. A URL is a real HTTP GET. Text and base64 stay local."""
    if not isinstance(spec, dict):
        raise DocumentError("Each document must be an object")
    filename = filename_of(spec)
    media_type = media_type_of(spec)
    text = spec.get("text")
    if isinstance(text, str) and text.strip():
        data = text.encode("utf-8")
        _check_size(data, max_bytes)
        return LoadedDocument(data, media_type or "text/plain", filename, "text")
    encoded = _base64_field(spec)
    if encoded is not None:
        data = _decode_base64(encoded, max_bytes)
        return LoadedDocument(data, media_type, filename, "base64")
    url = spec.get("url")
    if isinstance(url, str) and url.strip():
        data, fetched_type = await fetch_url(url.strip(), max_bytes=max_bytes)
        return LoadedDocument(data, media_type or fetched_type, filename, "url")
    raise DocumentError("Send text, base64, or an http(s) url")


async def fetch_url(url: str, *, max_bytes: int, timeout: float = 10.0) -> tuple[bytes, str | None]:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or len(url) > 2000:
        raise DocumentError("url must be an http(s) URL", 400)
    client = get_http_client()
    try:
        response = await client.get(url, timeout=timeout, follow_redirects=True)
    except httpx.HTTPError as exc:
        raise DocumentError(f"Could not fetch url: {exc}", 502) from exc
    if response.status_code >= 400:
        raise DocumentError(f"url returned {response.status_code}", 502)
    data = response.content
    _check_size(data, max_bytes)
    header = response.headers.get("content-type")
    fetched = header.split(";", 1)[0].strip().lower() if header else None
    return data, fetched


def _base64_field(spec: dict) -> str | None:
    value = spec.get("base64")
    if isinstance(value, str) and value.strip():
        return value.strip()
    file = spec.get("file")
    if isinstance(file, dict):
        nested = file.get("base64")
        if isinstance(nested, str) and nested.strip():
            return nested.strip()
    return None


def _decode_base64(value: str, max_bytes: int) -> bytes:
    compact = "".join(value.split())
    try:
        data = base64.b64decode(compact, validate=True)
    except Exception as exc:
        raise DocumentError("base64 is not valid", 400) from exc
    _check_size(data, max_bytes)
    return data


def _check_size(data: bytes, max_bytes: int) -> None:
    if len(data) > max_bytes:
        raise DocumentError("Document exceeds the size limit", 413)
