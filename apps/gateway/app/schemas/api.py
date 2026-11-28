"""Pydantic request/response models for Phase 1 APIs."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class HealthOut(BaseModel):
    status: str = "ok"


class ReadyOut(BaseModel):
    status: str = "ready"
    providers: dict[str, bool]


class LlmMessage(BaseModel):
    role: Literal["user", "assistant", "model", "system"]
    content: str


class LlmGenerateRequest(BaseModel):
    messages: list[LlmMessage] = Field(min_length=1)
    system: str | None = None
    mode: Literal["answer", "light"] = "answer"
    temperature: float = 0.2
    max_output_tokens: int = Field(default=1024, alias="maxOutputTokens")
    model: str | None = None

    model_config = {"populate_by_name": True}


class LlmGenerateResponse(BaseModel):
    text: str
    model: str
    provider: str = "gemini"


class SttResponse(BaseModel):
    text: str
    provider: Literal["gemini", "whisper"]
    model: str | None = None
    language: str | None = None


class TtsRequest(BaseModel):
    text: str
    locale: str = "en"
    provider: Literal["gemini", "elevenlabs"] | None = None
    voice_id: str | None = Field(default=None, alias="voiceId")

    model_config = {"populate_by_name": True}


class EmbeddingsRequest(BaseModel):
    texts: list[str] = Field(min_length=1)
    task_type: Literal["RETRIEVAL_DOCUMENT", "RETRIEVAL_QUERY"] = Field(
        default="RETRIEVAL_DOCUMENT",
        alias="taskType",
    )

    model_config = {"populate_by_name": True}


class EmbeddingsResponse(BaseModel):
    vectors: list[list[float]]
    dims: int
    model: str
    provider: Literal["google", "local"]
