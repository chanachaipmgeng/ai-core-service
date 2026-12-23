"""AI Core Service — Phase 1 FastAPI gateway."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import embeddings, health, images, llm, openai_chat, stt, tts
from app.core.http_client import close_http_client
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
from app.services import provider_keys


def check_production(settings) -> None:
    enforce_production(
        production_problems(
            app_env=settings.app_env,
            api_keys=settings.api_keys(),
            cors_allow_origins=settings.cors_allow_origins,
        ),
        "gateway",
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging("gateway", get_settings().log_format, get_settings().log_level)
    check_production(get_settings())
    await provider_keys.refresh(force=True)
    yield
    await close_http_client()


app = FastAPI(
    title="AI Core Service",
    version="0.1.0",
    description="Shared Phase 1 AI gateway: llm-gateway, tts-stt, embedding-service, Nano Banana 3 images",
    lifespan=lifespan,
    **fastapi_kwargs(),
)
setup_tracing(app, "gateway")

app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)
# Added last, so it is outermost: request id and metrics cover CORS, guards, and errors.
install_error_envelope(app)
app.add_middleware(RequestContextMiddleware, service="gateway")


@app.middleware("http")
async def refresh_provider_keys(request, call_next):
    # Cheap within PROVIDER_KEYS_TTL_SECONDS; keeps has_key() current for /ready and routing.
    await provider_keys.refresh()
    return await call_next(request)


@app.get("/metrics", include_in_schema=False)
def metrics() -> PlainTextResponse:
    if not get_settings().metrics_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    return PlainTextResponse(metrics_response("gateway"), media_type=METRICS_CONTENT_TYPE)

app.include_router(health.router)
app.include_router(llm.router)
app.include_router(openai_chat.router)
app.include_router(stt.router)
app.include_router(tts.router)
app.include_router(embeddings.router)
app.include_router(images.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
