"""Environment for the management / BFF process."""

from __future__ import annotations

import json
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
    # JSON object {"/v1/core/<path prefix>": cost}. Longest prefix wins, else DEFAULT_TOKEN_COST.
    # A caller's X-Token-Cost header or job "tokens" can raise the cost, never lower it.
    token_cost_rules: str = ""
    # Largest request body the /v1/core/* door reads (413 above it). Face/vision images are <= 15 MB.
    core_max_body_bytes: int = 16 * 1024 * 1024
    breaker_failure_threshold: int = 5
    breaker_recovery_seconds: float = 30.0
    breaker_max_inflight: int = 8
    # CONTROLS_BACKEND=redis: an in-flight slot whose finish never arrives (crash, cancelled request)
    # is released after this long. Keep it above the longest request (proxy timeout is 120s).
    controls_inflight_lease_seconds: float = 150.0
    # memory (default; Redis is not in compose) or redis. Not both, and not a second broker.
    job_queue_backend: str = "memory"
    controls_backend: str = "memory"
    redis_url: str = ""
    # registry hands train to :8091. stub records status without calling registry.
    job_train_executor: str = "registry"
    job_train_poll_seconds: float = 2.0
    job_webhook_timeout_seconds: float = 3.0
    # Webhooks never reach private, loopback, link-local, or metadata addresses unless this is true (dev only).
    job_webhook_allow_private: bool = False
    # Optional comma-separated hosts. When set, webhook_url must be one of them or a subdomain.
    job_webhook_allowed_hosts: str = ""
    # When set, each delivery carries X-AI-Core-Timestamp and X-AI-Core-Signature (HMAC-SHA256).
    job_webhook_secret: str = ""
    # Encrypts provider keys stored from the Ops Console (ADR-026). Required in production.
    provider_keys_secret: str = ""
    job_max_body_bytes: int = 5_000_000
    job_max_active_per_project: int = 4
    # A run that raises (crash, upstream outage) is re-queued with backoff until this many runs.
    # A failure the executor reports (bad payload, unknown source, upstream 4xx) is final.
    job_max_attempts: int = 3
    job_retry_base_seconds: float = 2.0
    job_retry_max_seconds: float = 300.0
    # JOB_QUEUE_BACKEND=redis: a running job holds a lease the worker renews every third of this.
    # If the worker dies, another worker re-queues the job once the lease expires.
    job_run_lease_seconds: float = 60.0
    # `python -m app.jobs.worker` serves GET /metrics here (it has no other HTTP server).
    job_worker_metrics_port: int = 9100
    # memory (default, pytest) | fs | postgres. Postgres is this store, not a second directory.
    # The RAG index uses this same backend (process, OPS_STORE_DIR/rag.json, or rag_* tables).
    ops_store_backend: str = "memory"
    ops_store_dir: str = "./data/ops"
    ops_database_url: str = ""
    # Connections per BFF process, shared by the ops store, job queue, and RAG index. Keep
    # replicas x (max + 1 for the Redis worker) under the database's max_connections.
    ops_db_pool_min: int = 1
    ops_db_pool_max: int = 10
    # How long a call waits for a free connection before it fails.
    ops_db_pool_timeout_seconds: float = 10.0
    # uvicorn worker processes in this container (uvicorn reads WEB_CONCURRENCY itself). More than
    # one needs every shared backend out of process: postgres ops store, redis queue and controls.
    web_concurrency: int = 1
    # true: apply pending app/ops/migrations at startup. false: refuse to start while any are pending.
    ops_auto_migrate: bool = True
    # hash (default, pytest) or gateway (HTTP call to the existing embeddings route).
    rag_embed_backend: str = "hash"
    # json (default): embeddings are JSON and cosine runs in the BFF over the project's chunks.
    # pgvector: OPS_STORE_BACKEND=postgres with the vector extension; Postgres returns the nearest
    # candidates and the BFF reranks only those (ADR-022).
    rag_vector_backend: str = "json"
    rag_max_chunks_per_project: int = 2000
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

    def token_cost_table(self) -> dict[str, int]:
        """Parsed TOKEN_COST_RULES. Raises ValueError on a bad rule so startup fails loudly."""
        raw = (self.token_cost_rules or "").strip()
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("TOKEN_COST_RULES must be a JSON object") from exc
        if not isinstance(data, dict):
            raise ValueError("TOKEN_COST_RULES must be a JSON object")
        table: dict[str, int] = {}
        for prefix, cost in data.items():
            if not isinstance(prefix, str) or not prefix.startswith("/v1/core/"):
                raise ValueError("TOKEN_COST_RULES keys must start with /v1/core/")
            if isinstance(cost, bool) or not isinstance(cost, int) or cost < 1:
                raise ValueError(f"TOKEN_COST_RULES cost for {prefix} must be an integer >= 1")
            table[prefix.rstrip("/") or prefix] = cost
        return table

    def webhook_hosts(self) -> list[str]:
        return [h.strip().lower().rstrip(".") for h in self.job_webhook_allowed_hosts.split(",") if h.strip()]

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
