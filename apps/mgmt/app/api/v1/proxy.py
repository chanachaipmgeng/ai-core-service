"""Reverse-proxy AI-core processes so the console uses one origin + X-API-Key."""

from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, Header, HTTPException, Request, Response, status

from app.core.errors import error_body
from app.core.guard import request_id_for
from app.core.http_client import get_http_client
from app.core.settings import get_settings
from app.services.guardrails import promote_block_message

router = APIRouter(tags=["proxy"])

HOP_BY_HOP = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


@router.api_route(
    "/v1/core/{process}/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"],
)
async def proxy_core(
    process: str,
    path: str,
    request: Request,
    x_tenant_id: Annotated[str | None, Header()] = None,
) -> Response:
    settings = get_settings()
    urls = settings.process_urls()
    if process not in urls:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "unknown_process", "message": f"Unknown process '{process}'"}},
        )

    blocked = await promote_block_message(process, path, request)
    if blocked:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=error_body("promote_blocked", blocked, 409, request_id_for(request)),
        )

    base = urls[process]
    qs = request.url.query
    target = f"{base}/{path.lstrip('/')}"
    if qs:
        target = f"{target}?{qs}"

    body = await request.body()
    headers: dict[str, str] = {}
    for k, v in request.headers.items():
        lk = k.lower()
        if lk in HOP_BY_HOP or lk in {"x-api-key", "authorization"}:
            continue
        headers[k] = v
    outbound = settings.outbound_key()
    if outbound:
        headers["X-API-Key"] = outbound
    project_id = getattr(request.state, "project_id", None)
    if project_id:
        headers["X-Project-Id"] = str(project_id)
    if x_tenant_id:
        headers["X-Tenant-Id"] = x_tenant_id

    client = get_http_client()
    try:
        upstream = await client.request(
            request.method,
            target,
            content=body if body else None,
            headers=headers,
        )
    except httpx.RequestError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail={"error": {"code": "upstream_unreachable", "message": str(exc)}},
        ) from exc

    out_headers = {
        k: v
        for k, v in upstream.headers.items()
        if k.lower() not in HOP_BY_HOP and k.lower() != "content-encoding"
    }
    return Response(
        content=upstream.content,
        status_code=upstream.status_code,
        headers=out_headers,
        media_type=upstream.headers.get("content-type"),
    )
