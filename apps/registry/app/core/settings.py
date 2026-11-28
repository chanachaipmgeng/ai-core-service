"""Environment settings for the Phase 2C model-registry process."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    core_api_keys: str = "dev-key-change-me"
    host: str = "0.0.0.0"
    port: int = 8091

    # mock | fs
    registry_backend: str = "mock"
    registry_data_dir: str = "./data/registry"
    # Stub training job duration before completed (CI uses ~50ms)
    train_stub_duration_ms: int = 50

    def api_keys(self) -> set[str]:
        return {k.strip() for k in self.core_api_keys.split(",") if k.strip()}


@lru_cache
def get_settings() -> Settings:
    return Settings()
