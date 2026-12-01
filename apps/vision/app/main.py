"""AI Core Service — Phase 2B vision-inference FastAPI app."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import detect, health
from app.core.security import cors_options, enforce_production, production_problems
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
    check_production(get_settings())
    settings = get_settings()
    reset_engine_cache()
    get_engine()  # eager construct (mock loads instantly)
    await start_vision_gpu_workers(
        workers=settings.vision_gpu_workers,
        queue_size=settings.vision_gpu_queue_size,
        devices=settings.device_list(),
    )
    yield
    await stop_vision_gpu_workers()


app = FastAPI(
    title="AI Core Vision Inference",
    version="0.3.0",
    description="Shared Phase 2B vision-inference: YOLO detect / batch / models",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)

app.include_router(health.router)
app.include_router(detect.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
