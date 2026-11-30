"""Triton and vLLM/TGI adapters.

Health stays unavailable until that adapter's endpoint is configured. A
configured Triton URL can be probed. ``live`` stays false, and infer is
refused, so core does not pretend GPU serving is on. vLLM or TGI chat is a
real forward only after that URL answers a health probe. No completion is
invented here.
"""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.core.http_client import get_http_client
from app.core.settings import SERVING_NOTE, Settings

_TRITON_PATHS = ("/v2/health/ready", "/v2/health/live")
_LLM_PATHS = {
    "vllm": ("/health", "/v1/models"),
    "tgi": ("/health", "/info"),
}


class InferenceError(Exception):
    def __init__(self, message: str, status_code: int = 503, code: str = "unavailable") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


async def inference_health(settings: Settings) -> dict[str, Any]:
    vision = await triton_health(settings, "vision")
    face = await triton_health(settings, "face")
    llm = await llm_health(settings)
    return {
        "triton": {
            "live": False,
            "serving": False,
            "engine": "stub",
            "vision": vision,
            "face": face,
            "message": "Triton is not the live serving path. Vision and face stay in-process.",
        },
        "llm": llm,
        "settings": settings.serving_settings(),
        "note": SERVING_NOTE,
    }


async def triton_health(settings: Settings, target: str) -> dict[str, Any]:
    url = _triton_url(settings, target)
    body = {
        "target": target,
        "configured": bool(url),
        "available": False,
        "reachable": False,
        "live": False,
        "serving": False,
        "engine": "stub",
    }
    if not url:
        body["message"] = f"No Triton {target} endpoint is configured."
        return body
    reachable = await probe(url, _TRITON_PATHS, settings.inference_probe_timeout_seconds)
    body["reachable"] = reachable
    body["available"] = reachable
    if reachable:
        body["message"] = "Endpoint answered. Triton inference is not live in core."
    else:
        body["message"] = "Configured Triton endpoint did not answer. Inference is not live."
    return body


def refuse_triton(target: str) -> InferenceError:
    if target not in {"vision", "face"}:
        return InferenceError("Triton target must be vision or face", 400, "bad_request")
    return InferenceError(
        "Triton inference is not live in core. Vision and face stay on their in-process engines.",
        503,
        "triton_not_live",
    )


async def llm_health(settings: Settings) -> dict[str, Any]:
    backend, url, problem = _llm_target(settings)
    body: dict[str, Any] = {
        "backend": backend,
        "configured": bool(backend and url),
        "available": False,
        "reachable": False,
        "engine": "stub",
        "live_model": False,
    }
    if problem:
        body["message"] = problem
        return body
    if not backend or not url:
        body["message"] = "No vLLM or TGI endpoint is configured."
        return body
    reachable = await probe(url, _LLM_PATHS[backend], settings.inference_probe_timeout_seconds)
    body["reachable"] = reachable
    body["available"] = reachable
    body["engine"] = backend if reachable else "stub"
    if reachable:
        body["message"] = f"{backend} health answered. Chat forwards to that endpoint."
    else:
        body["message"] = f"Configured {backend} endpoint did not answer."
    return body


async def forward_llm_chat(settings: Settings, body: bytes, content_type: str | None) -> tuple[int, bytes, str | None]:
    backend, url, problem = _llm_target(settings)
    if problem or not backend or not url:
        raise InferenceError(problem or "No vLLM or TGI endpoint is configured.", 503, "llm_unavailable")
    reachable = await probe(url, _LLM_PATHS[backend], settings.inference_probe_timeout_seconds)
    if not reachable:
        raise InferenceError(
            f"Configured {backend} endpoint did not answer. Chat stays off.",
            503,
            "llm_unavailable",
        )
    client = get_http_client()
    headers = {"Content-Type": content_type or "application/json"}
    payload = _with_configured_model(settings, body, content_type)
    try:
        response = await client.post(
            url.rstrip("/") + "/v1/chat/completions",
            content=payload,
            headers=headers,
            timeout=max(2.0, settings.inference_probe_timeout_seconds),
        )
    except httpx.HTTPError as exc:
        raise InferenceError(f"Could not reach {backend}: {exc}", 502, "upstream_unreachable") from exc
    media = response.headers.get("content-type")
    return response.status_code, response.content, media


async def probe(url: str, paths: tuple[str, ...], timeout: float) -> bool:
    client = get_http_client()
    root = url.rstrip("/")
    for path in paths:
        try:
            response = await client.get(root + path, timeout=timeout)
        except httpx.HTTPError:
            continue
        if response.status_code < 500:
            return True
    return False


def _triton_url(settings: Settings, target: str) -> str:
    shared = (settings.triton_url or "").strip()
    if target == "vision":
        specific = (settings.triton_vision_url or "").strip()
    elif target == "face":
        specific = (settings.triton_face_url or "").strip()
    else:
        return ""
    return specific or shared


def _llm_target(settings: Settings) -> tuple[str | None, str, str | None]:
    backend = (settings.llm_serving_backend or "").strip().lower()
    vllm = (settings.vllm_url or "").strip()
    tgi = (settings.tgi_url or "").strip()
    if backend in {"", "none", "stub"}:
        if vllm and tgi:
            return None, "", "VLLM_URL and TGI_URL are both set. Set LLM_SERVING_BACKEND to vllm or tgi."
        if vllm:
            return "vllm", vllm, None
        if tgi:
            return "tgi", tgi, None
        return None, "", None
    if backend not in _LLM_PATHS:
        return None, "", "LLM_SERVING_BACKEND must be vllm or tgi."
    url = vllm if backend == "vllm" else tgi
    if not url:
        env = "VLLM_URL" if backend == "vllm" else "TGI_URL"
        return backend, "", f"LLM_SERVING_BACKEND={backend} but {env} is empty."
    return backend, url, None


def _with_configured_model(settings: Settings, body: bytes, content_type: str | None) -> bytes:
    """Fill a missing model from LLM_MODEL_ID. Do not invent a completion."""
    model_id = (settings.llm_model_id or "").strip()
    if not model_id:
        return body
    media = (content_type or "").split(";", 1)[0].strip().lower()
    if media and media != "application/json":
        return body
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        return body
    if not isinstance(payload, dict):
        return body
    if str(payload.get("model") or "").strip():
        return body
    payload["model"] = model_id
    return json.dumps(payload).encode()
