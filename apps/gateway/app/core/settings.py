"""Environment settings for the Phase 1 gateway."""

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
    google_api_key: str = ""
    openai_api_key: str = ""
    elevenlabs_api_key: str = ""
    elevenlabs_voice_id: str = ""
    # Managed provider keys (ADR-026): mgmt BFF base URL. Empty → env keys only.
    provider_keys_url: str = ""
    provider_keys_ttl_seconds: float = 30.0
    # Key sent to the BFF resolve route: its PROXY_API_KEY. Empty → first CORE_API_KEYS entry.
    provider_keys_api_key: str = ""

    gemini_model: str = "gemini-3.6-flash"
    gemini_light_model: str = "gemini-3.5-flash-lite"
    gemini_stt_model: str = "gemini-3.5-transcribe"
    gemini_tts_model: str = "gemini-3.1-flash-tts-preview"
    gemini_tts_voice: str = "Kore"
    whisper_model: str = "whisper-1"
    embedding_model: str = "gemini-embedding-001"
    embedding_provider: str = "auto"  # auto | google | local
    tts_provider: str = "auto"  # auto | gemini | elevenlabs
    gemini_image_model: str = "gemini-nano-banana-3"
    image_gen_timeout_seconds: float = 90.0

    stt_max_bytes: int = 10 * 1024 * 1024
    host: str = "0.0.0.0"
    port: int = 8088

    def api_keys(self) -> set[str]:
        return {k.strip() for k in self.core_api_keys.split(",") if k.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
