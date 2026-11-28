"""Environment for the management / BFF process."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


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


@lru_cache
def get_settings() -> Settings:
    return Settings()
