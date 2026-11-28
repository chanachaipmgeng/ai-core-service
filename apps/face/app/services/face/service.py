"""Face engine factory + compare helpers."""

from __future__ import annotations

import logging
from functools import lru_cache
from typing import Any, Protocol

from app.core.settings import get_settings
from app.services.face.mock_engine import MockFaceEngine, compare_embeddings, decode_base64_image

logger = logging.getLogger(__name__)


class FaceEngine(Protocol):
    name: str
    model_version: str
    device: str

    @property
    def loaded(self) -> bool: ...

    def load(self) -> None: ...

    def detect(self, image_bytes: bytes, *, det_size: int | None = None) -> dict[str, Any]: ...

    def embed(
        self,
        image_bytes: bytes,
        *,
        max_faces: int = 1,
        pre_cropped: bool = False,
        bbox: list[float] | None = None,
    ) -> dict[str, Any]: ...

    def quality(self, image_bytes: bytes, *, angle: str | None = None) -> dict[str, Any]: ...

    def liveness(self, frames: list[bytes]) -> dict[str, Any]: ...


@lru_cache
def get_engine() -> FaceEngine:
    settings = get_settings()
    engine_name = (settings.face_engine or "mock").strip().lower()
    device = settings.device_list()[0]
    if engine_name == "insightface":
        from app.services.face.engine import InsightFaceEngine

        eng: FaceEngine = InsightFaceEngine(device=device)
    else:
        eng = MockFaceEngine(device=device)
    try:
        eng.load()
    except Exception as exc:
        # Leave loaded=False; /ready will reflect failure when FACE_REQUIRE_MODEL=true
        logger.exception(
            "Face engine load failed engine=%s device=%s: %s",
            engine_name,
            device,
            exc,
        )
    return eng


def reset_engine_cache() -> None:
    get_engine.cache_clear()


__all__ = [
    "FaceEngine",
    "get_engine",
    "reset_engine_cache",
    "compare_embeddings",
    "decode_base64_image",
]
