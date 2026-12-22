"""Vision engine factory."""

from __future__ import annotations

from functools import lru_cache
from typing import Any, Protocol

from app.core.settings import get_settings
from app.services.vision.mock_engine import MockVisionEngine, decode_base64_image


class VisionEngine(Protocol):
    name: str
    device: str

    @property
    def loaded(self) -> bool: ...

    @property
    def model_id(self) -> str: ...

    def load(self, model_id: str | None = None) -> None: ...

    def list_models(self) -> list[dict[str, Any]]: ...

    def detect(
        self,
        image_bytes: bytes,
        *,
        model_id: str | None = None,
        confidence: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
        classes: list[str] | None = None,
    ) -> dict[str, Any]: ...

    def detect_batch(
        self,
        images: list[bytes],
        *,
        model_id: str | None = None,
        confidence: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
        classes: list[str] | None = None,
    ) -> dict[str, Any]: ...


@lru_cache
def get_engine() -> VisionEngine:
    settings = get_settings()
    engine_name = (settings.vision_engine or "mock").strip().lower()
    device = settings.device_list()[0]
    if engine_name == "ultralytics":
        from app.services.vision.ultralytics_engine import UltralyticsVisionEngine

        eng: VisionEngine = UltralyticsVisionEngine(
            device=device,
            default_model=settings.vision_default_model,
            models_dir=settings.vision_models_dir,
            confidence=settings.vision_confidence,
            nms_threshold=settings.vision_nms_threshold,
            imgsz=settings.vision_imgsz,
            triton_url=settings.vision_triton_url,
            allow_cpu_fallback=settings.vision_allow_cpu_fallback,
            max_loaded_models=settings.vision_max_loaded_models,
        )
    elif engine_name == "onnx":
        from app.services.vision.onnx_engine import OnnxVisionEngine

        eng = OnnxVisionEngine(
            device=device,
            default_model=settings.vision_default_model,
            models_dir=settings.vision_models_dir,
            confidence=settings.vision_confidence,
            nms_threshold=settings.vision_nms_threshold,
            imgsz=settings.vision_imgsz,
            providers=settings.onnx_provider_list(),
            max_loaded_models=settings.vision_max_loaded_models,
        )
    else:
        eng = MockVisionEngine(
            device=device,
            default_model=settings.vision_default_model,
            models_dir=settings.vision_models_dir,
        )

    try:
        eng.load()
    except Exception:
        # Leave loaded=False; /ready reflects failure when VISION_REQUIRE_MODEL=true
        pass
    return eng


def reset_engine_cache() -> None:
    get_engine.cache_clear()


__all__ = [
    "VisionEngine",
    "get_engine",
    "reset_engine_cache",
    "decode_base64_image",
]
