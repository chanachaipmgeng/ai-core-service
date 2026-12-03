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


ModelStage = Literal["staging", "production"]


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
    # staging until promoted; production once activated (kept after a newer promote)
    stage: ModelStage = "staging"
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
    # Version that was production immediately before the current pointer
    previousProductionVersion: str | None = None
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
    # Set on rollback: the production version that was replaced
    rolledBackFrom: str | None = None


class ModelRollbackRequest(BaseModel):
    # Omit to re-activate previousProductionVersion
    version: str | None = None


class DatasetStageResponse(BaseModel):
    datasetId: str
    datasetUri: str
    bytes: int
    path: str | None = None
    createdAt: str | None = None


class DatasetInfo(DatasetStageResponse):
    """Staged dataset with its annotate round-trip state (ADR-019)."""

    revision: int = 1
    updatedAt: str | None = None
    source: str = "stage"
    files: int | None = None
    editorUrl: str | None = None


class TrainJobCreateRequest(BaseModel):
    modelKey: str | None = None
    baseVersion: str | None = None
    datasetUri: str | None = None
    epochs: int = 1
    imgsz: int = 640
    notes: str | None = None


TrainJobStatus = Literal["queued", "running", "completed", "failed", "cancelled"]


class TrainEpochPoint(BaseModel):
    epoch: int
    loss: float | None = None
    accuracy: float | None = None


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
    logs: list[str] = Field(default_factory=list)
    history: list[TrainEpochPoint] = Field(default_factory=list)
    # 1 for the first run. Each automatic retry, restart recovery, or manual resume adds one.
    attempts: int = 1
    maxAttempts: int | None = None
    # last.pt the latest attempt continued from, when one existed.
    resumedFrom: str | None = None
    createdAt: str | None = None
    updatedAt: str | None = None


class TrainJobListResponse(BaseModel):
    items: list[TrainJob] = Field(default_factory=list)


class GpuStatus(BaseModel):
    name: str | None = None
    utilization: float | None = None
    memoryUsedMb: int | None = None
    memoryTotalMb: int | None = None


TrainWorkerStatus = Literal["idle", "busy", "unavailable", "offline"]


class TrainWorker(BaseModel):
    workerId: str
    status: TrainWorkerStatus = "idle"
    backend: str | None = None
    currentJobId: str | None = None
    gpu: GpuStatus | None = None
    reportedAt: str | None = None
    detail: str | None = None


class TrainWorkerReport(BaseModel):
    workerId: str
    status: TrainWorkerStatus = "idle"
    backend: str | None = None
    currentJobId: str | None = None
    gpu: GpuStatus | None = None
    detail: str | None = None


class TrainWorkersResponse(BaseModel):
    # True only when a worker report included GPU fields. Stub/CI stays false.
    available: bool = False
    detail: str
    queuedJobs: int = 0
    runningJobs: int = 0
    workers: list[TrainWorker] = Field(default_factory=list)


PlaygroundLab = Literal["gateway", "face", "vision"]


class PlaygroundEventCreate(BaseModel):
    lab: PlaygroundLab
    action: str
    ok: bool = True
    summary: str
    requestPreview: str | None = None
    responsePreview: str | None = None


class PlaygroundEvent(BaseModel):
    id: str
    lab: PlaygroundLab
    action: str
    ok: bool = True
    summary: str
    requestPreview: str | None = None
    responsePreview: str | None = None
    createdAt: str


class PlaygroundEventListResponse(BaseModel):
    items: list[PlaygroundEvent] = Field(default_factory=list)
