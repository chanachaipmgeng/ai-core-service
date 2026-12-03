"""Environment settings for the Phase 2C model-registry process."""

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
    port: int = 8091

    # mock | fs | s3
    registry_backend: str = "mock"
    registry_data_dir: str = "./data/registry"
    # When true, /ready returns 503 if fs/s3 store is not usable.
    registry_require_store: bool = False
    # S3 / MinIO (REGISTRY_BACKEND=s3)
    registry_s3_endpoint: str = ""
    registry_s3_bucket: str = "ai-core-registry"
    registry_s3_access_key: str = ""
    registry_s3_secret_key: str = ""
    registry_s3_region: str = "us-east-1"
    # stub | ultralytics
    train_backend: str = "stub"
    # Ultralytics device: "cpu", "0", "cuda:0", etc.
    train_device: str = "cpu"
    # When true and TRAIN_BACKEND=ultralytics, /ready 503 until ultralytics imports.
    train_require_engine: bool = False
    # Stub training job duration before completed (CI uses ~50ms)
    train_stub_duration_ms: int = 50
    train_work_dir: str = "./data/registry/train_work"
    train_auto_register: bool = True
    train_auto_activate: bool = False
    # Failure handling. A run that raises is retried up to TRAIN_MAX_ATTEMPTS in total, after
    # TRAIN_RETRY_BACKOFF_SECONDS doubled per retry (capped at 300 s). Config errors (missing
    # dataset, bad yaml, ultralytics not installed) are not retried. A retry continues from the
    # job's last.pt when Ultralytics wrote one. TRAIN_AUTO_RESUME re-queues jobs that were
    # queued or running when the process stopped; false marks them failed instead.
    # off (default) | compare. compare: activating a version other than the current production
    # one (activate, deploy with activate, register with activate, train auto-activate) needs a
    # passing POST /v1/models/{key}/compare of that version against the current production.
    # Rollback is not gated (ADR-024).
    registry_promote_gate: str = "off"
    train_max_attempts: int = 3
    train_retry_backoff_seconds: float = 30.0
    train_auto_resume: bool = True

    # Materialize activated weights into a dir shared with vision (VISION_MODELS_DIR).
    # Empty = activate updates pointer only (CI default).
    registry_materialize_dir: str = ""
    registry_materialize_on_activate: bool = True
    # Optional POST target after materialize (e.g. http://vision:8090/v1/vision/reload)
    vision_reload_url: str = ""

    # Thin dataset stage root (default: {REGISTRY_DATA_DIR}/datasets)
    dataset_stage_dir: str = ""
    # Refuse a zip (stage or annotate import) whose files unpack to more than this.
    dataset_max_extract_bytes: int = 2 * 1024 * 1024 * 1024
    # External annotate editor (CVAT, Label Studio). Only shown as a link; core never calls it.
    annotate_editor_url: str = ""

    def api_keys(self) -> set[str]:
        return {k.strip() for k in self.core_api_keys.split(",") if k.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
