"""Provider key management for operators (ADR-026).

CRUD and test need a service X-API-Key, like the rest of /v1/mgmt. Responses carry the last four
characters only. ``GET /v1/mgmt/provider-keys/resolve`` returns raw keys and accepts only the key
this BFF sends upstream (PROXY_API_KEY, else the first CORE_API_KEYS entry): the gateway holds it,
client keys do not.
"""

from __future__ import annotations

import json
import time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response, status

from ai_core_common.security import key_matches
from app.core.auth import require_api_key
from app.core.errors import error_body
from app.core.guard import request_id_for
from app.core.http_client import get_http_client
from app.core.settings import Settings, get_settings
from app.ops.store import OpsStoreSurface
from app.services import provider_keys as pk

router = APIRouter(prefix="/v1/mgmt/provider-keys", tags=["mgmt"])


def _fail(request: Request, status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail=error_body(code, message, status_code, request_id_for(request)),
    )


def _store(request: Request) -> OpsStoreSurface:
    store = getattr(request.app.state, "ops", None)
    if not isinstance(store, OpsStoreSurface):
        raise _fail(request, 503, "misconfigured", "Ops store is not ready")
    return store


async def _body(request: Request) -> dict:
    try:
        body = json.loads(await request.body() or b"null")
    except json.JSONDecodeError as exc:
        raise _fail(request, 400, "bad_request", "Body must be JSON") from exc
    if not isinstance(body, dict):
        raise _fail(request, 400, "bad_request", "Body must be a JSON object")
    return body


def _audit(request: Request, store: OpsStoreSurface, settings: Settings, method: str, path: str,
           code: int, started: float, detail: dict) -> None:
    # Never the key: provider, label, id, and the outcome only.
    store.record_call(
        {
            "projectId": settings.service_project_id,
            "keyId": None,
            "method": method,
            "path": path,
            "status": code,
            "latencyMs": max(0, int((time.perf_counter() - started) * 1000)),
            "tokens": 0,
            "input": json.dumps(detail)[:1500],
            "output": "",
            "error": None,
        }
    )


def _list(store: OpsStoreSurface) -> dict[str, Any]:
    rows = store.list_provider_keys()
    return {"providers": pk.catalog(rows), "keys": [pk.public_row(r) for r in rows]}


@router.get("", dependencies=[Depends(require_api_key)])
async def list_provider_keys(request: Request) -> dict[str, Any]:
    return _list(_store(request))


@router.post("", status_code=status.HTTP_201_CREATED, dependencies=[Depends(require_api_key)])
async def add_provider_key(request: Request, settings: Settings = Depends(get_settings)) -> dict[str, Any]:
    started = time.perf_counter()
    store = _store(request)
    body = await _body(request)
    try:
        row = pk.new_row(settings, body, store.list_provider_keys())
    except pk.ProviderKeyError as exc:
        raise _fail(request, exc.status_code, exc.code, exc.message) from exc
    saved = store.add_provider_key(row)
    _audit(request, store, settings, "POST", "/v1/mgmt/provider-keys", 201, started,
           {"keyId": saved["keyId"], "provider": saved["provider"], "label": saved["label"]})
    return pk.public_row(saved)


@router.patch("/{key_id}", dependencies=[Depends(require_api_key)])
async def update_provider_key(
    key_id: str, request: Request, settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    started = time.perf_counter()
    store = _store(request)
    body = await _body(request)
    try:
        changes = pk.changes_from(settings, body)
    except pk.ProviderKeyError as exc:
        raise _fail(request, exc.status_code, exc.code, exc.message) from exc
    saved = store.update_provider_key(key_id, changes)
    if saved is None:
        raise _fail(request, 404, "not_found", f"Provider key {key_id} not found")
    _audit(request, store, settings, "PATCH", f"/v1/mgmt/provider-keys/{key_id}", 200, started,
           {"keyId": key_id, "fields": sorted(k for k in body if k in {"label", "priority", "enabled", "apiKey"})})
    return pk.public_row(saved)


@router.delete("/{key_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_api_key)])
async def delete_provider_key(key_id: str, request: Request, settings: Settings = Depends(get_settings)) -> Response:
    started = time.perf_counter()
    store = _store(request)
    removed = store.delete_provider_key(key_id)
    if removed is None:
        raise _fail(request, 404, "not_found", f"Provider key {key_id} not found")
    _audit(request, store, settings, "DELETE", f"/v1/mgmt/provider-keys/{key_id}", 204, started,
           {"keyId": key_id, "provider": removed["provider"], "label": removed["label"]})
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{key_id}/test", dependencies=[Depends(require_api_key)])
async def test_provider_key(
    key_id: str, request: Request, settings: Settings = Depends(get_settings)
) -> dict[str, Any]:
    store = _store(request)
    row = next((r for r in store.list_provider_keys() if r["keyId"] == key_id), None)
    if row is None:
        raise _fail(request, 404, "not_found", f"Provider key {key_id} not found")
    try:
        result = await pk.test_key(get_http_client(), settings, row)
    except pk.ProviderKeyError as exc:
        raise _fail(request, exc.status_code, exc.code, exc.message) from exc
    saved = store.update_provider_key(key_id, result) or row
    return pk.public_row(saved)


@router.get("/resolve")
async def resolve_provider_keys(
    request: Request,
    x_api_key: Annotated[str | None, Header()] = None,
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    outbound = settings.outbound_key()
    if not outbound or not key_matches(x_api_key, {outbound}):
        raise _fail(request, 401, "unauthorized", "Only the gateway's upstream key may resolve provider keys")
    keys = pk.resolved_keys(settings, _store(request).list_provider_keys())
    return {"keys": keys}
