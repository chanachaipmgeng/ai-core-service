"""AI Core management BFF — status, proxy, async jobs, per-project limits, ops store."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    cross_project,
    provider_keys,
    guardrails,
    health,
    images,
    inference,
    jobs,
    media,
    mgmt,
    ocr,
    ops,
    proxy,
    rag,
    stream,
)
from app.core.controls import build_controls
from app.core.guard import (
    BodyTooLargeError,
    TokenCostError,
    error_response,
    is_upstream_call,
    presented_key,
    read_body_limited,
    request_id_for,
    resolve_token_cost,
)
from app.core.http_client import close_http_client
from app.core.keys import KeyDirectory
from ai_core_common.observability import (
    METRICS_CONTENT_TYPE,
    Sample,
    RequestContextMiddleware,
    configure_logging,
    metrics_response,
)
from ai_core_common.errors import install_error_envelope
from ai_core_common.tracing import fastapi_kwargs, setup_tracing
from ai_core_common.security import cors_options, enforce_production, is_production, production_problems
from app.core.settings import Settings, get_settings
from app.jobs.executor import build_executor
from app.jobs.queue import build_queue
from app.jobs.worker import run_worker
from app.ops.identity import required_scope, resolve_caller, submitted_job_type
from app.ops.artifacts import build_artifact_store
from app.ops.binding import bind_ops_store
from app.ops.preview import clip_bytes, error_text, input_preview, materialize
from app.ops.store import OpsStoreSurface, build_ops_store
from app.services.ocr_engine import require_image_ocr
from app.services.rag_store import bind_rag_store, build_rag_store, reset_rag_store

logger = logging.getLogger(__name__)

_MEMORY_BACKENDS = {"memory", "inmemory", "in-memory", "in-process", "inprocess", "local"}


DEFAULT_DB_PASSWORDS = ("ai_core", "postgres", "password", "changeme")


def mgmt_production_problems(settings: Settings, keys: KeyDirectory) -> list[str]:
    """Base checks plus the BFF's own: upstream key and URLs, database password, webhook egress."""
    if not is_production(settings.app_env):
        return []
    problems = production_problems(
        app_env=settings.app_env,
        api_keys=settings.api_keys(),
        cors_allow_origins=settings.cors_allow_origins,
    )
    proxy_key = settings.proxy_api_key.strip()
    if not proxy_key:
        problems.append(
            "PROXY_API_KEY must be set so client keys are not also accepted by the upstream processes"
        )
    elif proxy_key in settings.api_keys() or keys.resolve(proxy_key) is not None:
        problems.append("PROXY_API_KEY must differ from every CORE_API_KEYS and PROJECT_API_KEYS key")
    backend = (settings.ops_store_backend or "").strip().lower()
    url = settings.ops_database_url or ""
    if backend == "postgres" and any(f":{pw}@" in url for pw in DEFAULT_DB_PASSWORDS):
        problems.append("OPS_DATABASE_URL uses a default Postgres password")
    if not settings.provider_keys_secret.strip():
        problems.append("PROVIDER_KEYS_SECRET must be set so stored provider keys use a dedicated secret")
    elif len(settings.provider_keys_secret.strip()) < 32:
        problems.append("PROVIDER_KEYS_SECRET must be at least 32 characters")
    if settings.job_webhook_allow_private:
        problems.append("JOB_WEBHOOK_ALLOW_PRIVATE must be false in production")
    for process, upstream_url in settings.process_urls().items():
        if urlsplit(upstream_url).hostname == "host.docker.internal":
            problems.append(
                f"{process.upper()}_URL must reach the upstream by a private name (for example the compose "
                "service), not host.docker.internal, which needs the upstream port published beyond loopback"
            )
    return problems


def worker_process_problems(settings: Settings) -> list[str]:
    """Backends that keep state inside one process, which several uvicorn workers would split."""
    if int(settings.web_concurrency or 1) <= 1:
        return []
    problems = []
    if (settings.ops_store_backend or "memory").strip().lower() != "postgres":
        problems.append("OPS_STORE_BACKEND must be postgres")
    if (settings.job_queue_backend or "memory").strip().lower() != "redis":
        problems.append("JOB_QUEUE_BACKEND must be redis")
    if (settings.controls_backend or "memory").strip().lower() != "redis":
        problems.append("CONTROLS_BACKEND must be redis")
    return problems


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    configure_logging("mgmt", settings.log_format, settings.log_level)
    settings.token_cost_table()  # a bad TOKEN_COST_RULES fails startup, not the first request
    split = worker_process_problems(settings)
    if split:
        raise RuntimeError(
            f"WEB_CONCURRENCY={settings.web_concurrency} runs several processes, so state kept in one "
            "process would split between them: " + "; ".join(split)
        )
    keys = KeyDirectory.from_settings(settings)
    enforce_production(mgmt_production_problems(settings, keys), "mgmt")
    store = build_ops_store(settings)
    queue = None
    worker: asyncio.Task[None] | None = None
    stop = asyncio.Event()
    try:
        require_image_ocr()
        store.apply_policies(keys)
        app.state.keys = keys
        app.state.ops = store
        bind_ops_store(store)
        bind_rag_store(build_rag_store(settings))
        app.state.artifacts = build_artifact_store(settings)
        app.state.controls = build_controls(settings, keys, store)
        queue = build_queue(settings)
        app.state.queue = queue
        app.state.executor = build_executor(settings)
        backend = (settings.job_queue_backend or "memory").strip().lower()
        # Redis mode leaves the consumer to `python -m app.jobs.worker` so the door
        # process does not also run a second worker against the same list.
        # Postgres job rows still use this in-process worker when the queue backend is memory.
        if backend in _MEMORY_BACKENDS:
            worker = asyncio.create_task(run_worker(queue, app.state.executor, stop))
        yield
    finally:
        stop.set()
        if worker is not None:
            worker.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await worker
        for resource in (queue, store):
            close = getattr(resource, "close", None)
            if callable(close):
                close()
        reset_rag_store()
        bind_ops_store(None)
        await close_http_client()


app = FastAPI(
    title="AI Core Management",
    version="0.17.0",
    description=(
        "Ops Console BFF: status, reverse proxy, async jobs, per-project limits, "
        "projects, audit, and project-scoped dataset and gallery images, plus OCR "
        "(text, PDF text layer, scanned PDF pages, PNG/JPEG), a per-project RAG index, "
        "stream status, guardrails, inference adapters, and Nano Banana 3 generated images"
    ),
    lifespan=lifespan,
    **fastapi_kwargs(),
)
setup_tracing(app, "mgmt")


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
    ops_store = getattr(request.app.state, "ops", None)
    if not isinstance(ops_store, OpsStoreSurface):
        return error_response("misconfigured", "Ops store is not ready", 503, request_id)
    # Store calls block (psycopg is synchronous). Run them off the event loop, or one replica
    # stalls every in-flight request, /health included, while it waits on Postgres.
    caller = await asyncio.to_thread(resolve_caller, raw_key, keys, ops_store)
    if caller is None:
        return error_response("unauthorized", "Invalid or missing X-API-Key", 401, request_id)
    project_id = caller.project_id
    request.state.project_id = project_id
    request.state.key_id = caller.key_id
    started = time.perf_counter()
    settings = get_settings()
    try:
        raw_body = await read_body_limited(request, settings.core_max_body_bytes)
    except BodyTooLargeError:
        response = error_response(
            "payload_too_large",
            f"Request body exceeds {settings.core_max_body_bytes} bytes",
            413,
            request_id,
        )
        await _audit(request, ops_store, response, started, tokens=0)
        return response
    request.state.audit_input = input_preview(request, raw_body)

    try:
        token_cost = await resolve_token_cost(
            request, settings.default_token_cost, settings.token_cost_table()
        )
    except TokenCostError as exc:
        response = error_response("bad_request", str(exc), 400, request_id)
        await _audit(request, ops_store, response, started, tokens=0)
        return response

    job_type = await submitted_job_type(request)
    scope = required_scope(request.url.path, request.method, job_type)
    if scope is not None and scope not in caller.scopes:
        response = error_response(
            "forbidden",
            f"Key is not scoped to {scope}",
            403,
            request_id,
        )
        await _audit(request, ops_store, response, started, tokens=0)
        return response

    observe = is_upstream_call(request.url.path)
    decision = await controls.admit(project_id, token_cost, observe=observe)
    if not decision.allowed:
        response = error_response(
            decision.code or "forbidden",
            decision.message or "Request denied",
            decision.status,
            request_id,
            retry_after=decision.retry_after,
        )
        await _audit(request, ops_store, response, started, tokens=0)
        return response

    ok = False
    try:
        response = await call_next(request)
        ok = response.status_code < 500
        response.headers["X-Project-Id"] = project_id
        if decision.remaining_quota is not None:
            response.headers["X-Quota-Remaining"] = str(decision.remaining_quota)
        if decision.remaining_rate is not None:
            response.headers["X-RateLimit-Remaining"] = str(decision.remaining_rate)
        _raw, response = await materialize(response)
        await _audit(request, ops_store, response, started, tokens=token_cost)
        return response
    finally:
        await controls.finish(project_id, ok=ok, observe=observe)


# Added after the guard so preflight is answered before the API-key check.
app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)
# Added last, so it is outermost: request id and metrics cover CORS, guards, and errors.
app.add_middleware(RequestContextMiddleware, service="mgmt")


@app.get("/metrics", include_in_schema=False)
async def metrics(request: Request) -> PlainTextResponse:
    if not get_settings().metrics_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    extra = await _queue_samples(request) + await _gpu_samples(request)
    return PlainTextResponse(metrics_response("mgmt", extra), media_type=METRICS_CONTENT_TYPE)


async def _queue_samples(request: Request) -> list[Sample]:
    queue = getattr(request.app.state, "queue", None)
    stats = getattr(queue, "stats", None)
    if stats is None:
        return []
    try:
        counts = await stats()
    except Exception:  # a scrape must not fail because the queue backend blinked
        logger.exception("queue stats failed")
        return [Sample("ai_core_jobs_stats_up", "gauge", "1 when queue stats could be read.", {}, 0)]
    help_text = "Jobs by state: queued (ready), delayed (waiting to retry), running, dead_letter."
    return [Sample("ai_core_jobs_stats_up", "gauge", "1 when queue stats could be read.", {}, 1)] + [
        Sample("ai_core_jobs", "gauge", help_text, {"state": state}, value) for state, value in counts.items()
    ]


async def _gpu_samples(request: Request) -> list[Sample]:
    """Gauges from the last report of each GPU worker (POST /v1/mgmt/gpu/report). Nothing is invented."""
    store = getattr(request.app.state, "ops", None)
    if store is None:
        return []
    try:
        snapshot = await asyncio.to_thread(store.gpu_snapshot)
    except Exception:
        logger.exception("gpu snapshot failed")
        return []
    samples: list[Sample] = []
    for row in snapshot.get("workers") or []:
        gpu = row.get("gpu") if isinstance(row.get("gpu"), dict) else None
        if not gpu:
            continue
        labels = {"worker": str(row.get("workerId")), "gpu": str(gpu.get("name") or "")}
        for key, name, help_text, scale in (
            ("utilization", "ai_core_gpu_utilization_ratio", "GPU utilization 0-1 as last reported.", 1.0),
            ("memoryUsedMb", "ai_core_gpu_memory_used_bytes", "GPU memory in use as last reported.", 1024 * 1024),
            ("memoryTotalMb", "ai_core_gpu_memory_total_bytes", "GPU memory size as last reported.", 1024 * 1024),
        ):
            value = gpu.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                if key == "utilization" and value > 1:
                    value = value / 100.0  # reporters send percent or a ratio
                samples.append(Sample(name, "gauge", help_text, labels, float(value) * scale))
    return samples

async def _audit(request: Request, store: OpsStoreSurface, response, started: float, *, tokens: int) -> None:
    project_id = getattr(request.state, "project_id", None)
    if not project_id:
        return
    raw = getattr(response, "body", b"") or b""
    if not isinstance(raw, (bytes, bytearray)):
        raw = bytes(raw)
    output = clip_bytes(bytes(raw))
    await asyncio.to_thread(
        store.record_call,
        {
            "projectId": project_id,
            "keyId": getattr(request.state, "key_id", None),
            "method": request.method,
            "path": request.url.path,
            "status": response.status_code,
            "latencyMs": max(0, int((time.perf_counter() - started) * 1000)),
            "tokens": tokens,
            "input": getattr(request.state, "audit_input", "") or "",
            "output": output,
            "error": error_text(response.status_code, output),
        }
    )


app.include_router(health.router)
app.include_router(mgmt.router)
app.include_router(ops.router)
app.include_router(media.router)
app.include_router(cross_project.router)
app.include_router(provider_keys.router)
app.include_router(jobs.router)
app.include_router(jobs.mgmt_router)
app.include_router(ocr.router)
app.include_router(images.router)
app.include_router(rag.router)
app.include_router(stream.router)
app.include_router(guardrails.router)
app.include_router(inference.router)
app.include_router(proxy.router)


install_error_envelope(app)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
