"""AI Core Service — Phase 2C model-registry + training stub FastAPI app."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import datasets, health, history, models, train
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
from app.services.registry.compare import promote_gate, reset_compare_store
from app.services.registry.datasets import reset_dataset_stager
from app.services.registry.history import reset_history_store
from app.services.registry.store import get_store, reset_store_cache
from app.services.registry.train import get_train_store, reset_train_store
from app.services.registry.workers import reset_worker_reports


def check_production(settings) -> None:
    enforce_production(
        production_problems(
            app_env=settings.app_env,
            api_keys=settings.api_keys(),
            cors_allow_origins=settings.cors_allow_origins,
        ),
        "registry",
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    configure_logging("registry", get_settings().log_format, get_settings().log_level)
    check_production(get_settings())
    promote_gate(get_settings())  # refuse an unknown REGISTRY_PROMOTE_GATE at startup
    reset_store_cache()
    reset_compare_store()
    reset_train_store()
    reset_dataset_stager()
    reset_history_store()
    reset_worker_reports()
    get_store()  # eager construct
    # Jobs a stopped process left queued or running are re-queued or marked failed.
    get_train_store().recover()
    yield
    reset_train_store()
    reset_dataset_stager()
    reset_history_store()
    reset_worker_reports()
    reset_compare_store()
    reset_store_cache()


app = FastAPI(
    title="AI Core Model Registry",
    version="0.7.0",
    description="Shared model-registry + rollback + train worker status + ops history + vision materialize",
    lifespan=lifespan,
    **fastapi_kwargs(),
)
setup_tracing(app, "registry")

app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)
# Added last, so it is outermost: request id and metrics cover CORS, guards, and errors.
install_error_envelope(app)
app.add_middleware(RequestContextMiddleware, service="registry")


@app.get("/metrics", include_in_schema=False)
def metrics() -> PlainTextResponse:
    if not get_settings().metrics_enabled:
        raise HTTPException(status_code=404, detail="Not Found")
    return PlainTextResponse(metrics_response("registry"), media_type=METRICS_CONTENT_TYPE)

app.include_router(health.router)
app.include_router(models.router)
app.include_router(datasets.router)
app.include_router(train.router)
app.include_router(history.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
