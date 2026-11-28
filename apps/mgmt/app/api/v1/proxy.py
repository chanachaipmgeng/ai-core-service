"""Reverse-proxy AI-core processes so the console uses one origin + X-API-Key."""

from __future__ import annotations

from typing import Annotated

import httpx
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status

from app.core.auth import require_api_key
from app.core.http_client import get_http_client
from app.core.settings import get_settings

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
    _key: str = Depends(require_api_key),
    x_tenant_id: Annotated[str | None, Header()] = None,
) -> Response:
    settings = get_settings()
    urls = settings.process_urls()
    if process not in urls:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"error": {"code": "unknown_process", "message": f"Unknown process '{process}'"}},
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
        if lk in HOP_BY_HOP or lk == "x-api-key":
            continue
        headers[k] = v
    headers["X-API-Key"] = settings.outbound_key() or _key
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
