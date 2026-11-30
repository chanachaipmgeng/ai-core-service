"""Environment for the management / BFF process."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# One GPU-cutover surface. The same names are in .env.example, deploy compose, and the Ops Console.
SERVING_ENV_NAMES: tuple[str, ...] = (
    "TRITON_URL",
    "VLLM_URL",
    "TGI_URL",
    "LLM_MODEL_ID",
)

SERVING_NOTE = (
    "Health is a probe. Chat and infer stay off until that URL answers. "
    "A Triton probe does not set live, and Triton infer stays 503."
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    core_api_keys: str = "dev-key-change-me"
    host: str = "0.0.0.0"
    port: int = 8093

    # Same AI_CORE_*_URL pattern products use (compose defaults to sibling services).
    gateway_url: str = "http://gateway:8088"
    face_url: str = "http://face:8089"
    vision_url: str = "http://vision:8090"
    registry_url: str = "http://registry:8091"

    # Outbound key when proxying (defaults to first CORE_API_KEYS entry).
    proxy_api_key: str = ""

    # Shared CORE_API_KEYS map to this project. Project keys override on secret collision.
    service_project_id: str = "service"
    # JSON list: {"project_id","key","rate_limit_per_min","token_quota"}. Raw key is hashed at load.
    project_api_keys: str = ""
    default_rate_limit_per_min: int = 600
    default_token_quota: int = 1_000_000
    default_token_cost: int = 1
    breaker_failure_threshold: int = 5
    breaker_recovery_seconds: float = 30.0
    breaker_max_inflight: int = 8
    # memory (default; Redis is not in compose) or redis. Not both, and not a second broker.
    job_queue_backend: str = "memory"
    controls_backend: str = "memory"
    redis_url: str = ""
    # registry hands train to :8091. stub records status without calling registry.
    job_train_executor: str = "registry"
    job_train_poll_seconds: float = 2.0
    job_webhook_timeout_seconds: float = 3.0
    job_max_body_bytes: int = 5_000_000
    job_max_active_per_project: int = 4
    # memory (default, pytest) | fs | postgres. Postgres is this store, not a second directory.
    # The RAG index uses this same backend (process, OPS_STORE_DIR/rag.json, or rag_* tables).
    ops_store_backend: str = "memory"
    ops_store_dir: str = "./data/ops"
    ops_database_url: str = ""
    # hash (default, pytest) or gateway (HTTP call to the existing embeddings route).
    rag_embed_backend: str = "hash"
    rag_chunk_size: int = 480
    rag_chunk_overlap: int = 80
    # Empty means the adapter is not configured. Triton is never marked live.
    # TRITON_URL is the cutover knob. The per-target URLs apply only when it is empty.
    triton_url: str = ""
    triton_vision_url: str = ""
    triton_face_url: str = ""
    llm_serving_backend: str = ""
    vllm_url: str = ""
    tgi_url: str = ""
    llm_model_id: str = ""
    inference_probe_timeout_seconds: float = 2.0
    # Image bytes use the registry artifact path (blobs/{sha256}). mock is the pytest default.
    # This is not a second object store.
    registry_backend: str = "mock"
    registry_data_dir: str = "./data/registry"
    registry_s3_endpoint: str = ""
    registry_s3_bucket: str = "ai-core-registry"
    registry_s3_access_key: str = ""
    registry_s3_secret_key: str = ""
    registry_s3_region: str = "us-east-1"
    media_max_bytes: int = 8_000_000

    def api_keys(self) -> set[str]:
        return {k.strip() for k in self.core_api_keys.split(",") if k.strip()}

    def outbound_key(self) -> str:
        if self.proxy_api_key.strip():
            return self.proxy_api_key.strip()
        keys = sorted(self.api_keys())
        return keys[0] if keys else ""

    def process_urls(self) -> dict[str, str]:
        return {
            "gateway": self.gateway_url.rstrip("/"),
            "face": self.face_url.rstrip("/"),
            "vision": self.vision_url.rstrip("/"),
            "registry": self.registry_url.rstrip("/"),
        }

    def serving_settings(self) -> list[dict[str, bool | str]]:
        values = {
            "TRITON_URL": self.triton_url,
            "VLLM_URL": self.vllm_url,
            "TGI_URL": self.tgi_url,
            "LLM_MODEL_ID": self.llm_model_id,
        }
        return [
            {"name": name, "configured": bool((values[name] or "").strip())}
            for name in SERVING_ENV_NAMES
        ]


@lru_cache
def get_settings() -> Settings:
    return Settings()
