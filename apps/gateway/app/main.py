"""AI Core Service — Phase 1 FastAPI gateway."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import embeddings, health, llm, stt, tts
from app.core.http_client import close_http_client
from app.core.security import cors_options, enforce_production, production_problems
from app.core.settings import get_settings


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
    check_production(get_settings())
    yield
    await close_http_client()


app = FastAPI(
    title="AI Core Service",
    version="0.1.0",
    description="Shared Phase 1 AI gateway: llm-gateway, tts-stt, embedding-service",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    **cors_options(get_settings().cors_allow_origins),
)

app.include_router(health.router)
app.include_router(llm.router)
app.include_router(stt.router)
app.include_router(tts.router)
app.include_router(embeddings.router)


def run() -> None:
    import uvicorn

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
