"""AI Core management BFF — aggregate status + proxy to gateway/face/vision/registry."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import health, mgmt, proxy
from app.core.http_client import close_http_client


@asynccontextmanager
async def lifespan(_app: FastAPI):
    yield
    await close_http_client()


app = FastAPI(
    title="AI Core Management",
    version="0.5.0",
    description="Ops Console BFF: aggregate health + reverse proxy to AI-core processes",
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
app.include_router(mgmt.router)
app.include_router(proxy.router)


def run() -> None:
    import uvicorn

    from app.core.settings import get_settings

    settings = get_settings()
    uvicorn.run("app.main:app", host=settings.host, port=settings.port, reload=False)


if __name__ == "__main__":
    run()
