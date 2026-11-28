"""AI Core Service — Phase 2 face-inference FastAPI app."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import face, health
from app.core.settings import get_settings
from app.services.face.queue import start_face_gpu_workers, stop_face_gpu_workers
from app.services.face.service import get_engine, reset_engine_cache


@asynccontextmanager
async def lifespan(_app: FastAPI):
    settings = get_settings()
    reset_engine_cache()
    get_engine()  # eager construct (mock loads instantly)
    await start_face_gpu_workers(
        workers=settings.face_gpu_workers,
        queue_size=settings.face_gpu_queue_size,
        devices=settings.device_list(),
        stale_ms=settings.face_detect_stale_ms,
    )
    yield
    await stop_face_gpu_workers()


app = FastAPI(
    title="AI Core Face Inference",
    version="0.2.0",
    description="Shared Phase 2 face-inference: detect / embed / quality / liveness / compare",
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
app.include_router(face.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
