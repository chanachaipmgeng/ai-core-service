"""Environment settings for the Phase 2 face-inference process."""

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
    port: int = 8089

    # mock | insightface  (CI / default scaffold = mock; prod GPU = insightface)
    face_engine: str = "mock"
    face_device: str = "cpu"
    face_model_name: str = "buffalo_l"
    face_detect_det_size: int = 320
    face_embed_det_size: int = 640
    face_match_threshold: float = 0.40
    # When true, /ready returns 503 until InsightFace buffalo weights are loaded.
    face_require_model: bool = False
    # When false and FACE_DEVICE starts with cuda, refuse silent CPU fallback (prod GPU).
    face_allow_cpu_fallback: bool = True
    # Optional InsightFace root (models under <root>/models). Empty → ~/.insightface
    face_insightface_root: str = ""
    face_gpu_workers: int = 1
    face_gpu_queue_size: int = 64
    face_detect_stale_ms: float = 400.0
    face_max_image_bytes: int = 15 * 1024 * 1024

    # Quality gates (aligned with Sentinel defaults)
    image_brightness_min: float = 40.0
    image_brightness_max: float = 220.0
    image_blur_threshold: float = 50.0
    enroll_min_face_ratio: float = 0.07
    enroll_max_yaw_deg: float = 25.0
    enroll_max_roll_deg: float = 20.0
    face_antispoof_min_chroma_std: float = 2.0
    face_antispoof_max_specular_ratio: float = 0.22
    face_pad_model_path: str = ""

    def api_keys(self) -> set[str]:
        return {k.strip() for k in self.core_api_keys.split(",") if k.strip()}

    def device_list(self) -> list[str]:
        raw = (self.face_device or "cpu").strip()
        if not raw:
            return ["cpu"]
        return [p.strip() for p in raw.split(",") if p.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
