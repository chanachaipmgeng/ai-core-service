"""AI Core management BFF — status, proxy, async jobs, and per-project limits."""

from __future__ import annotations

import asyncio
import contextlib
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import health, jobs, mgmt, proxy
from app.core.controls import build_controls
from app.core.guard import (
    TokenCostError,
    error_response,
    is_upstream_call,
    presented_key,
    request_id_for,
    resolve_token_cost,
)
from app.core.http_client import close_http_client
from app.core.keys import KeyDirectory
from app.core.settings import get_settings
from app.jobs.executor import build_executor
from app.jobs.queue import build_queue
from app.jobs.worker import run_worker

_MEMORY_BACKENDS = {"memory", "inmemory", "in-memory", "in-process", "inprocess", "local"}


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    keys = KeyDirectory.from_settings(settings)
    app.state.keys = keys
    app.state.controls = build_controls(settings, keys)
    app.state.queue = build_queue(settings)
    app.state.executor = build_executor(settings)
    stop = asyncio.Event()
    backend = (settings.job_queue_backend or "memory").strip().lower()
    worker: asyncio.Task[None] | None = None
    # Redis mode leaves the consumer to `python -m app.jobs.worker` so the door
    # process does not also run a second worker against the same list.
    if backend in _MEMORY_BACKENDS:
        worker = asyncio.create_task(run_worker(app.state.queue, app.state.executor, stop))
    try:
        yield
    finally:
        stop.set()
        if worker is not None:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker
        await close_http_client()


app = FastAPI(
    title="AI Core Management",
    version="0.8.0",
    description="Ops Console BFF: status, reverse proxy, async jobs, per-project limits",
    lifespan=lifespan,
)


@app.middleware("http")
async def core_guard(request: Request, call_next):
    if not request.url.path.startswith("/v1/core/"):
        return await call_next(request)

    request_id = request_id_for(request)
    tenant = request.headers.get("x-tenant-id")
    request.state.tenant_id = tenant.strip() if tenant and tenant.strip() else None

    keys = getattr(request.app.state, "keys", None)
    controls = getattr(request.app.state, "controls", None)
    if not isinstance(keys, KeyDirectory) or controls is None or not keys.project_ids:
        return error_response("misconfigured", "No API keys are configured", 503, request_id)

    raw_key = presented_key(request)
    if not raw_key:
        return error_response("unauthorized", "Invalid or missing X-API-Key", 401, request_id)
    resolved = keys.resolve(raw_key)
    if resolved is None:
        return error_response("unauthorized", "Invalid or missing X-API-Key", 401, request_id)
    project_id, _policy = resolved
    request.state.project_id = project_id

    try:
        token_cost = await resolve_token_cost(request, get_settings().default_token_cost)
    except TokenCostError as exc:
        return error_response("bad_request", str(exc), 400, request_id)

    observe = is_upstream_call(request.url.path)
    decision = await controls.admit(project_id, token_cost, observe=observe)
    if not decision.allowed:
        return error_response(
            decision.code or "forbidden",
            decision.message or "Request denied",
            decision.status,
            request_id,
            retry_after=decision.retry_after,
        )

    ok = False
    try:
        response = await call_next(request)
        ok = response.status_code < 500
        response.headers["X-Project-Id"] = project_id
        if decision.remaining_quota is not None:
            response.headers["X-Quota-Remaining"] = str(decision.remaining_quota)
        if decision.remaining_rate is not None:
            response.headers["X-RateLimit-Remaining"] = str(decision.remaining_rate)
        return response
    finally:
        await controls.finish(project_id, ok=ok, observe=observe)


# Added after the guard so preflight is answered before the API-key check.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(mgmt.router)
app.include_router(jobs.router)
app.include_router(proxy.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
