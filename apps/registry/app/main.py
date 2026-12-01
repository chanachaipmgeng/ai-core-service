"""AI Core Service — Phase 2C model-registry + training stub FastAPI app."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import datasets, health, history, models, train
from app.core.security import cors_options, enforce_production, production_problems
from app.core.settings import get_settings
from app.services.registry.datasets import reset_dataset_stager
from app.services.registry.history import reset_history_store
from app.services.registry.store import get_store, reset_store_cache
from app.services.registry.train import reset_train_store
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
    check_production(get_settings())
    reset_store_cache()
    reset_train_store()
    reset_dataset_stager()
    reset_history_store()
    reset_worker_reports()
    get_store()  # eager construct
    yield
    reset_train_store()
    reset_dataset_stager()
    reset_history_store()
    reset_worker_reports()
    reset_store_cache()


app = FastAPI(
    title="AI Core Model Registry",
    version="0.7.0",
    description="Shared model-registry + rollback + train worker status + ops history + vision materialize",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)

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
