"""Generate with the gateway, then store bytes on the registry artifact path."""

from __future__ import annotations

import base64
from typing import Any

import httpx

from app.core.http_client import get_http_client
from app.core.settings import Settings
from app.ops.artifacts import ArtifactStore
from app.ops.store import OpsStoreSurface, clean_label


class ImageServiceError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _filename(name: str | None, mime: str) -> str:
    raw = (name or "").strip()
    if raw:
        return raw
    return f"generated{_EXT.get(mime, '.png')}"


async def generate_via_gateway(settings: Settings, project_id: str, body: dict[str, Any]) -> dict[str, Any]:
    client = get_http_client()
    url = settings.gateway_url.rstrip("/") + "/v1/images/generate"
    headers = {"X-API-Key": settings.outbound_key(), "X-Project-Id": project_id}
    payload = {
        key: body[key]
        for key in (
            "prompt",
            "aspectRatio",
            "imageSize",
            "background",
            "thinkingLevel",
            "referenceImages",
            "model",
        )
        if key in body and body[key] is not None
    }
    try:
        response = await client.post(url, json=payload, headers=headers, timeout=120.0)
    except httpx.HTTPError as exc:
        raise ImageServiceError(f"Gateway image generate failed: {exc}", 502) from exc
    if response.status_code >= 400:
        detail = (response.text or "")[:400]
        status = 503 if response.status_code == 503 else 502 if response.status_code >= 500 else response.status_code
        raise ImageServiceError(f"Gateway image generate returned {response.status_code}: {detail}", status)
    try:
        data = response.json()
    except Exception as exc:  # noqa: BLE001
        raise ImageServiceError("Gateway image generate returned a non-JSON body", 502) from exc
    if not isinstance(data, dict) or not data.get("imageBase64"):
        raise ImageServiceError("Gateway image generate returned no image", 502)
    return data


def store_generated(
    *,
    store: OpsStoreSurface,
    artifacts: ArtifactStore,
    settings: Settings,
    project_id: str,
    generated: dict[str, Any],
    label: str,
    filename: str | None,
) -> dict[str, Any]:
    if store.project(project_id) is None:
        raise ImageServiceError(
            f"Project {project_id} is not in the ops store. Create it before storing generated images.",
            404,
        )
    mime = str(generated.get("mimeType") or "image/png").split(";")[0].strip().lower()
    if mime not in _EXT:
        raise ImageServiceError("Generated image type is not jpeg, png, webp, or gif", 502)
    try:
        data = base64.b64decode(str(generated["imageBase64"]), validate=True)
    except Exception as exc:  # noqa: BLE001
        raise ImageServiceError("Gateway image generate returned invalid base64", 502) from exc
    if not data:
        raise ImageServiceError("Gateway image generate returned an empty image", 502)
    if len(data) > settings.media_max_bytes:
        raise ImageServiceError(
            f"Image exceeds {settings.media_max_bytes} bytes. Retry with a smaller imageSize or store=false.",
            400,
        )
    digest, uri = artifacts.put(data)
    try:
        cleaned = clean_label(label)
        row = store.add_image(
            project_id=project_id,
            kind="generated",
            label=cleaned,
            filename=_filename(filename, mime),
            content_type=mime,
            sha256=digest,
            storage_uri=uri,
            size=len(data),
        )
    except ValueError as exc:
        raise ImageServiceError(str(exc), 400) from exc
    return row
