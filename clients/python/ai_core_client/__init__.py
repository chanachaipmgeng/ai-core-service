"""Minimal httpx client stub for ai-core-service Phase 1."""

from __future__ import annotations

from typing import Any, Literal

import httpx


class AiCoreClient:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self._client = httpx.Client(timeout=timeout, headers={"X-API-Key": api_key})

    def close(self) -> None:
        self._client.close()

    def __enter__(self) -> AiCoreClient:
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def health(self) -> dict[str, Any]:
        return self._client.get(f"{self.base_url}/health").raise_for_status().json()

    def generate(
        self,
        messages: list[dict[str, str]],
        *,
        system: str | None = None,
        mode: Literal["answer", "light"] = "answer",
        temperature: float = 0.2,
        max_output_tokens: int = 1024,
        model: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "messages": messages,
            "mode": mode,
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        if system:
            body["system"] = system
        if model:
            body["model"] = model
        return self._client.post(f"{self.base_url}/v1/llm/generate", json=body).raise_for_status().json()

    def embed(
        self,
        texts: list[str],
        *,
        task_type: Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"] = "RETRIEVAL_DOCUMENT",
    ) -> dict[str, Any]:
        return (
            self._client.post(
                f"{self.base_url}/v1/embeddings",
                json={"texts": texts, "taskType": task_type},
            )
            .raise_for_status()
            .json()
        )

    def tts(
        self,
        text: str,
        *,
        locale: str = "en",
        provider: str | None = None,
        voice_id: str | None = None,
    ) -> tuple[bytes, str]:
        body: dict[str, Any] = {"text": text, "locale": locale}
        if provider:
            body["provider"] = provider
        if voice_id:
            body["voiceId"] = voice_id
        resp = self._client.post(f"{self.base_url}/v1/tts", json=body)
        resp.raise_for_status()
        return resp.content, resp.headers.get("X-TTS-Provider", "")

    def stt(
        self,
        audio: bytes,
        *,
        filename: str = "audio.webm",
        content_type: str = "audio/webm",
        language: str | None = None,
        provider: str = "auto",
    ) -> dict[str, Any]:
        data: dict[str, str] = {"provider": provider}
        if language:
            data["language"] = language
        files = {"file": (filename, audio, content_type)}
        return (
            self._client.post(f"{self.base_url}/v1/stt", data=data, files=files)
            .raise_for_status()
            .json()
        )


class AsyncAiCoreClient:
    def __init__(self, base_url: str, api_key: str, *, timeout: float = 60.0) -> None:
        self.base_url = base_url.rstrip("/")
        self._client = httpx.AsyncClient(timeout=timeout, headers={"X-API-Key": api_key})

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> AsyncAiCoreClient:
        return self

    async def __aexit__(self, *args: object) -> None:
        await self.aclose()

    async def generate(self, messages: list[dict[str, str]], **kwargs: Any) -> dict[str, Any]:
        body: dict[str, Any] = {"messages": messages, **kwargs}
        if "max_output_tokens" in body:
            body["maxOutputTokens"] = body.pop("max_output_tokens")
        resp = await self._client.post(f"{self.base_url}/v1/llm/generate", json=body)
        resp.raise_for_status()
        return resp.json()

    async def embed(self, texts: list[str], *, task_type: str = "RETRIEVAL_DOCUMENT") -> dict[str, Any]:
        resp = await self._client.post(
            f"{self.base_url}/v1/embeddings",
            json={"texts": texts, "taskType": task_type},
        )
        resp.raise_for_status()
        return resp.json()
