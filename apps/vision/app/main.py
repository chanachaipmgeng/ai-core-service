"""AI Core Service — Phase 2B vision-inference FastAPI app."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import detect, health
from ai_core_common.observability import (
    METRICS_CONTENT_TYPE,
    RequestContextMiddleware,
    configure_logging,
    metrics_response,
)
from ai_core_common.errors import install_error_envelope
from ai_core_common.tracing import fastapi_kwargs, setup_tracing
from ai_core_common.security import cors_options, enforce_production, production_problems
from app.core.settings import get_settings
from app.services.vision.queue import start_vision_gpu_workers, stop_vision_gpu_workers
from app.services.vision.service import get_engine, reset_engine_cache


def check_production(settings) -> None:
    enforce_production(
        production_problems(
            app_env=settings.app_env,
            api_keys=settings.api_keys(),
            cors_allow_origins=settings.cors_allow_origins,
        ),
        "vision",
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging("vision", get_settings().log_format, get_settings().log_level)
    check_production(get_settings())
    settings = get_settings()
    reset_engine_cache()
    get_engine()  # eager construct (mock loads instantly)
    await start_vision_gpu_workers(
        workers=settings.vision_gpu_workers,
        queue_size=settings.vision_gpu_queue_size,
        devices=settings.device_list(),
        max_batch=settings.vision_max_batch,
        batch_window_ms=settings.vision_batch_window_ms,
    )
    yield
    await stop_vision_gpu_workers()


app = FastAPI(
    title="AI Core Vision Inference",
    version="0.3.0",
    description="Shared Phase 2B vision-inference: YOLO detect / batch / models",
    lifespan=lifespan,
    **fastapi_kwargs(),
)
setup_tracing(app, "vision")

app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)
# Added last, so it is outermost: request id and metrics cover CORS, guards, and errors.
install_error_envelope(app)
app.add_middleware(RequestContextMiddleware, service="vision")


@app.get("/metrics", include_in_schema=False)
def metrics() -> PlainTextResponse:
    if not get_settings().metrics_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    return PlainTextResponse(metrics_response("vision"), media_type=METRICS_CONTENT_TYPE)

app.include_router(health.router)
app.include_router(detect.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
