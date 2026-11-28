"""AI Core Service — Phase 2C model-registry + training stub FastAPI app."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import datasets, health, models, train
from app.core.settings import get_settings
from app.services.registry.datasets import reset_dataset_stager
from app.services.registry.store import get_store, reset_store_cache
from app.services.registry.train import reset_train_store


@asynccontextmanager
async def lifespan(_app: FastAPI):
    reset_store_cache()
    reset_train_store()
    reset_dataset_stager()
    get_store()  # eager construct
    yield
    reset_train_store()
    reset_dataset_stager()
    reset_store_cache()


app = FastAPI(
    title="AI Core Model Registry",
    version="0.6.0",
    description="Shared model-registry + train + dataset stage + vision materialize",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(health.router)
app.include_router(models.router)
app.include_router(datasets.router)
app.include_router(train.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
