"""Pydantic schemas for face-inference HTTP API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator


EMBED_DIM = 512


class FaceHealthOut(BaseModel):
    status: str = "ok"
    service: str = "face"
    device: str = "cpu"


class FaceReadyOut(BaseModel):
    ready: bool
    modelLoaded: bool
    device: str
    engine: str | None = None
    modelVersion: str | None = None


class FaceBBox(BaseModel):
    x: float
    y: float
    width: float
    height: float
    score: float = 0.0


class FaceImageJsonRequest(BaseModel):
    imageBase64: str
    detSize: int | None = None


class FaceDetectResponse(BaseModel):
    width: int
    height: int
    faces: list[FaceBBox]


class FaceEmbedJsonRequest(BaseModel):
    imageBase64: str
    maxFaces: int = 1
    preCropped: bool = False
    bbox: list[float] | None = None

    @field_validator("bbox")
    @classmethod
    def _bbox_len(cls, v: list[float] | None) -> list[float] | None:
        if v is not None and len(v) != 4:
            raise ValueError("bbox must be [x1,y1,x2,y2]")
        return v


class FaceEmbedded(BaseModel):
    bbox: FaceBBox
    embedding: list[float]
    score: float | None = None

    @field_validator("embedding")
    @classmethod
    def _dim(cls, v: list[float]) -> list[float]:
        if len(v) != EMBED_DIM:
            raise ValueError(f"embedding must be length {EMBED_DIM}")
        return v


class FaceEmbedResponse(BaseModel):
    modelVersion: str
    faces: list[FaceEmbedded]


class FaceQualityJsonRequest(BaseModel):
    imageBase64: str
    angle: str | None = None


class FaceQualityResponse(BaseModel):
    ok: bool
    reason: str | None = None
    scores: dict[str, Any] = Field(default_factory=dict)


class FaceLivenessJsonRequest(BaseModel):
    imagesBase64: list[str] = Field(min_length=1)


class FaceLivenessResponse(BaseModel):
    passed: bool
    reason: str | None = None
    scores: dict[str, Any] = Field(default_factory=dict)


class FaceCompareRequest(BaseModel):
    embeddingA: list[float]
    embeddingB: list[float]
    threshold: float = 0.4

    @field_validator("embeddingA", "embeddingB")
    @classmethod
    def _dim(cls, v: list[float]) -> list[float]:
        if len(v) != EMBED_DIM:
            raise ValueError(f"embedding must be length {EMBED_DIM}")
        return v


class FaceCompareResponse(BaseModel):
    match: bool
    distance: float
    similarity: float
    threshold: float
