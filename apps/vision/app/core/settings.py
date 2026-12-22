"""Environment settings for the Phase 2B vision-inference process."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    core_api_keys: str = "dev-key-change-me"
    # development (default) | production. production refuses unsafe defaults at startup.
    app_env: str = "development"
    # Comma-separated browser origins. "*" (default) never sends credentials.
    cors_allow_origins: str = "*"
    # text (default, terminal) | json (one object per line, for a log collector).
    log_format: str = "text"
    log_level: str = "INFO"
    # GET /metrics in Prometheus text format. Keep it off the public ingress.
    metrics_enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8090

    # mock | ultralytics | onnx
    vision_engine: str = "mock"
    vision_device: str = "cpu"
    vision_default_model: str = "yolov8n"
    vision_models_dir: str = "models"
    # When true, /ready returns 503 until YOLO weights are loaded.
    vision_require_model: bool = False
    # When false and VISION_DEVICE starts with cuda, refuse silent CPU fallback (prod GPU).
    vision_allow_cpu_fallback: bool = True
    vision_confidence: float = 0.5
    vision_nms_threshold: float = 0.45
    vision_imgsz: int = 640
    # Models kept loaded at once (least recently used is evicted). Each one holds GPU memory.
    vision_max_loaded_models: int = 3
    vision_gpu_workers: int = 1
    vision_gpu_queue_size: int = 64
    # Dynamic batching of single-frame POST /v1/vision/detect calls. 1 = off (one frame per
    # forward). Above 1, frames with the same model and predict parameters that are queued
    # within VISION_BATCH_WINDOW_MS share one forward of at most this many frames.
    vision_max_batch: int = 1
    vision_batch_window_ms: float = 5.0
    vision_max_image_bytes: int = 15 * 1024 * 1024
    vision_onnx_providers: str = "CUDAExecutionProvider,CPUExecutionProvider"
    # Optional Triton URL seam (stub only)
    vision_triton_url: str = ""

    def api_keys(self) -> set[str]:
        return {k.strip() for k in self.core_api_keys.split(",") if k.strip()}

    def device_list(self) -> list[str]:
        raw = (self.vision_device or "cpu").strip()
        if not raw:
            return ["cpu"]
        return [p.strip() for p in raw.split(",") if p.strip()]

    def onnx_provider_list(self) -> list[str]:
        return [p.strip() for p in self.vision_onnx_providers.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
