"""Aggregate status + catalog (AI_CORE_*_URL style)."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, Depends, Request

from app.core.auth import require_api_key
from app.core.http_client import get_http_client
from app.core.settings import get_settings

router = APIRouter(prefix="/v1/mgmt", tags=["mgmt"])

PROCESSES = ("gateway", "face", "vision", "registry")


def _json_or_raw(res: Any) -> Any:
    ctype = res.headers.get("content-type", "")
    if "application/json" in ctype:
        try:
            return res.json()
        except Exception:  # noqa: BLE001
            return {"raw": res.text}
    return {"raw": res.text}


@router.get("/catalog")
async def catalog(_key: str = Depends(require_api_key)) -> dict[str, Any]:
    """Return process base URLs — same knobs products set via AI_CORE_*_URL."""
    settings = get_settings()
    urls = settings.process_urls()
    return {
        "apiKeyHeader": "X-API-Key",
        "processes": [
            {
                "id": pid,
                "baseUrl": urls[pid],
                "envHint": f"AI_CORE_{pid.upper()}_URL",
                "proxyPath": f"/v1/core/{pid}",
            }
            for pid in PROCESSES
        ],
        "mgmt": {"baseUrl": f"http://127.0.0.1:{settings.port}", "statusPath": "/v1/mgmt/status"},
    }


@router.get("/status")
async def status(request: Request, _key: str = Depends(require_api_key)) -> dict[str, Any]:
    """Parallel /health + /ready for every upstream process."""
    settings = get_settings()
    client = get_http_client()

    async def ping(pid: str, base: str) -> dict[str, Any]:
        started = time.perf_counter()
        health_body: Any = None
        ready_body: Any = None
        ok = False
        error: str | None = None
        try:
            h_res, r_res = await asyncio.gather(
                client.get(f"{base}/health"),
                client.get(f"{base}/ready"),
            )
            health_body = _json_or_raw(h_res)
            ready_body = _json_or_raw(r_res)
            ok = h_res.is_success and r_res.is_success
            if not ok:
                error = f"health={h_res.status_code} ready={r_res.status_code}"
        except Exception as exc:  # noqa: BLE001
            error = str(exc)
        ms = int((time.perf_counter() - started) * 1000)
        return {
            "id": pid,
            "baseUrl": base,
            "ok": ok,
            "latencyMs": ms,
            "health": health_body,
            "ready": ready_body,
            "error": error,
        }

    results = await asyncio.gather(
        *[ping(pid, base) for pid, base in settings.process_urls().items()]
    )

    return {
        "ok": all(r["ok"] for r in results),
        "processes": list(results),
        "requestId": getattr(request.state, "request_id", None),
    }
