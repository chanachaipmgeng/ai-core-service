"""Pydantic schemas for vision-inference HTTP API."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, field_validator


class VisionHealthOut(BaseModel):
    status: str = "ok"
    service: str = "vision"
    device: str = "cpu"


class VisionReadyOut(BaseModel):
    ready: bool
    modelLoaded: bool
    device: str
    engine: str | None = None
    modelId: str | None = None


class VisionDetection(BaseModel):
    bbox: list[float]
    confidence: float
    label: str
    classId: int
    trackId: int | None = None

    @field_validator("bbox")
    @classmethod
    def _bbox_len(cls, v: list[float]) -> list[float]:
        if len(v) != 4:
            raise ValueError("bbox must be [x1,y1,x2,y2]")
        return v


class VisionDetectJsonRequest(BaseModel):
    imageBase64: str
    modelId: str | None = None
    confidence: float | None = None
    iou: float | None = None
    imgsz: int | None = None
    classes: list[str] | None = None


class VisionDetectResponse(BaseModel):
    width: int
    height: int
    modelId: str
    detections: list[VisionDetection]
    classList: list[str] | None = None
    metrics: dict[str, Any] | None = None


class VisionDetectBatchJsonRequest(BaseModel):
    imagesBase64: list[str]
    modelId: str | None = None
    confidence: float | None = None
    iou: float | None = None
    imgsz: int | None = None
    classes: list[str] | None = None


class VisionDetectBatchResponse(BaseModel):
    modelId: str
    results: list[VisionDetectResponse]


class VisionModelInfo(BaseModel):
    id: str
    engine: str
    path: str | None = None
    available: bool = False
    default: bool = False
    classList: list[str] | None = None
    version: str | None = None
    metrics: dict[str, Any] | None = None
    fromRegistry: bool = False


class VisionModelsResponse(BaseModel):
    defaultModelId: str
    engine: str
    models: list[VisionModelInfo]


class VisionReloadResponse(BaseModel):
    reloaded: bool = True
    engine: str
    modelId: str | None = None
    modelLoaded: bool = False
