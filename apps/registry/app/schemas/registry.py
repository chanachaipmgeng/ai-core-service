"""Pydantic schemas for model-registry + training stub HTTP API."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


class RegistryHealthOut(BaseModel):
    status: str = "ok"
    service: str = "registry"
    backend: str | None = None
    trainBackend: str | None = None


class RegistryReadyOut(BaseModel):
    ready: bool
    backend: str
    dataDir: str | None = None
    trainBackend: str | None = None
    storeOk: bool | None = None
    trainOk: bool | None = None
    detail: str | None = None


class ModelVersionEntry(BaseModel):
    modelKey: str
    version: str
    sha256: str | None = None
    storageUri: str | None = None
    fileSizeBytes: int | None = None
    classList: list[str] | None = None
    metrics: dict[str, Any] | None = None
    framework: str | None = None
    task: str | None = None
    isCurrent: bool = False
    createdAt: str | None = None
    # Populated when REGISTRY_MATERIALIZE_DIR is set and activate/deploy ran
    materializedPath: str | None = None
    materializeDetail: str | None = None


class ModelSummary(BaseModel):
    modelKey: str
    currentVersion: str
    versionCount: int


class ModelListResponse(BaseModel):
    items: list[ModelSummary]


class ModelDetailResponse(BaseModel):
    modelKey: str
    currentVersion: str
    versions: list[ModelVersionEntry]


class ModelRegisterJsonRequest(BaseModel):
    modelKey: str
    version: str
    storageUri: str | None = None
    sha256: str | None = None
    classList: list[str] | None = None
    metrics: dict[str, Any] | None = None
    framework: str | None = None
    task: str | None = None
    activate: bool = False
    artifactBase64: str | None = None


class ModelDeployRequest(BaseModel):
    version: str | None = None
    activate: bool = True


class ModelDeployResponse(BaseModel):
    modelKey: str
    version: str
    isCurrent: bool = False
    materialized: bool = False
    materializedPath: str | None = None
    metaPath: str | None = None
    reloadNotified: bool = False
    detail: str | None = None
    entry: ModelVersionEntry | None = None


class DatasetStageResponse(BaseModel):
    datasetId: str
    datasetUri: str
    bytes: int
    path: str | None = None
    createdAt: str | None = None


class TrainJobCreateRequest(BaseModel):
    modelKey: str | None = None
    baseVersion: str | None = None
    datasetUri: str | None = None
    epochs: int = 1
    imgsz: int = 640
    notes: str | None = None


TrainJobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class TrainJob(BaseModel):
    jobId: str
    status: TrainJobStatus
    modelKey: str | None = None
    baseVersion: str | None = None
    datasetUri: str | None = None
    epochs: int | None = None
    imgsz: int | None = None
    notes: str | None = None
    metrics: dict[str, Any] | None = None
    error: str | None = None
    createdAt: str | None = None
    updatedAt: str | None = None


class TrainJobListResponse(BaseModel):
    items: list[TrainJob] = Field(default_factory=list)
