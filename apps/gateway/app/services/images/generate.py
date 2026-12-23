"""Generate images with Gemini Nano Banana 3.

Calls ``generateContent`` on ``gemini-nano-banana-3``. An empty GOOGLE_API_KEY
returns an error and does not invent pixels.
"""

from __future__ import annotations

import base64
import logging
import re
from typing import Any

import httpx

from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.provider_keys import current_key, uses_keys

logger = logging.getLogger(__name__)

ASPECT_RATIOS = frozenset(
    {"1:1", "1:4", "4:1", "1:8", "8:1", "2:3", "3:2", "3:4", "4:3", "4:5", "5:4", "9:16", "16:9", "21:9"}
)
IMAGE_SIZES = frozenset({"1K", "2K", "4K", "8K"})
BACKGROUNDS = frozenset({"auto", "opaque", "transparent"})
THINKING_LEVELS = frozenset({"minimal", "medium", "high"})
REFERENCE_MIME = frozenset({"image/jpeg", "image/png", "image/webp"})
MAX_REFERENCES = 4
MAX_REFERENCE_BYTES = 4_000_000
MAX_PROMPT_CHARS = 8000
_DATA_URL = re.compile(r"^data:([^;,]+);base64,(.+)$", re.IGNORECASE | re.DOTALL)
_SIZE_WH = re.compile(r"^[1-9][0-9]{1,4}x[1-9][0-9]{1,4}$")


class ImageGenerateError(ValueError):
    """Caller input that the gateway rejects before calling Gemini."""


def _strip_data_url(raw: str) -> tuple[str, str | None]:
    text = (raw or "").strip()
    match = _DATA_URL.match(text)
    if match:
        return match.group(2).strip(), match.group(1).strip().lower()
    return text, None


def decode_reference(image_base64: str, mime_type: str | None) -> tuple[str, str]:
    payload, data_mime = _strip_data_url(image_base64)
    mime = (mime_type or data_mime or "image/png").split(";")[0].strip().lower()
    if mime not in REFERENCE_MIME:
        raise ImageGenerateError("reference mimeType must be image/jpeg, image/png, or image/webp")
    try:
        data = base64.b64decode(payload, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ImageGenerateError("reference imageBase64 is not valid base64") from exc
    if not data:
        raise ImageGenerateError("reference image is empty")
    if len(data) > MAX_REFERENCE_BYTES:
        raise ImageGenerateError(f"reference image exceeds {MAX_REFERENCE_BYTES} bytes")
    return base64.b64encode(data).decode("ascii"), mime


def normalize_image_size(value: str | None) -> str:
    size = (value or "1K").strip()
    upper = size.upper()
    if upper in IMAGE_SIZES:
        return upper
    if _SIZE_WH.match(size.lower()):
        return size.lower()
    raise ImageGenerateError("imageSize must be 1K, 2K, 4K, 8K, or WIDTHxHEIGHT")


def _inline_part(part: dict[str, Any]) -> dict[str, str] | None:
    blob = part.get("inlineData") or part.get("inline_data")
    if not isinstance(blob, dict):
        return None
    data = blob.get("data")
    if not isinstance(data, str) or not data.strip():
        return None
    mime = str(blob.get("mimeType") or blob.get("mime_type") or "image/png")
    return {"imageBase64": data.strip(), "mimeType": mime}


def extract_images(payload: dict[str, Any]) -> tuple[list[dict[str, str]], str]:
    texts: list[str] = []
    images: list[dict[str, str]] = []
    candidates = payload.get("candidates")
    if not isinstance(candidates, list):
        return [], ""
    for candidate in candidates:
        if not isinstance(candidate, dict):
            continue
        content = candidate.get("content")
        parts = content.get("parts") if isinstance(content, dict) else None
        if not isinstance(parts, list):
            continue
        for part in parts:
            if not isinstance(part, dict) or part.get("thought") is True:
                continue
            text = part.get("text")
            if isinstance(text, str) and text.strip():
                texts.append(text.strip())
            image = _inline_part(part)
            if image:
                images.append(image)
    return images, "\n".join(texts)


@uses_keys("google")
async def generate_image(
    *,
    prompt: str,
    aspect_ratio: str | None = None,
    image_size: str | None = None,
    background: str | None = None,
    thinking_level: str | None = None,
    reference_images: list[dict[str, str]] | None = None,
    model: str | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    cleaned = (prompt or "").strip()
    if not cleaned:
        raise ImageGenerateError("prompt is required")
    if len(cleaned) > MAX_PROMPT_CHARS:
        raise ImageGenerateError(f"prompt must be {MAX_PROMPT_CHARS} characters or fewer")

    ratio = (aspect_ratio or "").strip()
    if ratio and ratio not in ASPECT_RATIOS:
        raise ImageGenerateError("aspectRatio is not supported")
    size = normalize_image_size(image_size)
    bg = (background or "auto").strip().lower()
    if bg not in BACKGROUNDS:
        raise ImageGenerateError("background must be auto, opaque, or transparent")
    thinking = (thinking_level or "medium").strip().lower()
    if thinking not in THINKING_LEVELS:
        raise ImageGenerateError("thinkingLevel must be minimal, medium, or high")

    refs = reference_images or []
    if len(refs) > MAX_REFERENCES:
        raise ImageGenerateError(f"at most {MAX_REFERENCES} reference images")

    parts: list[dict[str, Any]] = [{"text": cleaned}]
    for item in refs:
        encoded, mime = decode_reference(item.get("imageBase64") or "", item.get("mimeType"))
        parts.append({"inlineData": {"mimeType": mime, "data": encoded}})

    api_key = current_key("google")
    if not api_key:
        raise RuntimeError("GOOGLE_API_KEY is not configured")

    image_config: dict[str, Any] = {"imageSize": size, "background": bg.upper()}
    if ratio:
        image_config["aspectRatio"] = ratio

    body: dict[str, Any] = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["TEXT", "IMAGE"],
            "imageConfig": image_config,
            "thinkingConfig": {"thinkingLevel": thinking.upper()},
        },
    }

    model_id = (model or settings.gemini_image_model).strip() or "gemini-nano-banana-3"
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
    client = get_http_client()
    try:
        response = await client.post(
            url,
            json=body,
            headers={"x-goog-api-key": api_key},
            timeout=settings.image_gen_timeout_seconds,
        )
    except httpx.HTTPError as exc:
        raise RuntimeError(f"Nano Banana 3 request failed: {exc}") from exc

    if response.status_code >= 400:
        detail = (response.text or "")[:300]
        raise RuntimeError(f"Nano Banana 3 returned {response.status_code}: {detail}")
    try:
        payload = response.json()
    except ValueError as exc:
        raise RuntimeError("Nano Banana 3 returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("Nano Banana 3 returned an unexpected body")

    images, text = extract_images(payload)
    if not images:
        raise RuntimeError("Nano Banana 3 returned no image")
    last = images[-1]
    return {
        "imageBase64": last["imageBase64"],
        "mimeType": last["mimeType"],
        "images": images,
        "text": text,
        "model": model_id,
        "provider": "gemini",
        "liveModel": True,
    }
