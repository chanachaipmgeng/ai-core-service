"""Thin dataset stage HTTP routes, plus the annotate round trip (ADR-019)."""

from __future__ import annotations

from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.core.auth import error_body, require_api_key
from app.schemas.registry import DatasetInfo, DatasetStageResponse
from app.services.registry.datasets import (
    DatasetConflict,
    DatasetNotFound,
    DatasetStager,
    StageResult,
    get_dataset_stager,
)

router = APIRouter(prefix="/v1/datasets", tags=["datasets"], dependencies=[Depends(require_api_key)])


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


def _fail(request: Request, status_code: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=error_body(code, message, status_code, _request_id(request)))


def _info(result: StageResult, stager: DatasetStager) -> DatasetInfo:
    return DatasetInfo(
        datasetId=result.datasetId,
        datasetUri=result.datasetUri,
        bytes=result.bytes,
        path=result.path,
        createdAt=result.createdAt,
        revision=result.revision,
        updatedAt=result.updatedAt,
        source=result.source,
        files=result.files,
        editorUrl=stager.editor_url or None,
    )


@router.post("/stage", response_model=DatasetStageResponse, status_code=status.HTTP_201_CREATED)
async def stage_dataset(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    files: Annotated[list[UploadFile] | None, File()] = None,
    relative_paths: Annotated[str | None, Form(alias="relativePaths")] = None,
) -> DatasetStageResponse:
    """Upload a zip (or YOLO file tree) and receive a ``datasetUri`` for ``/v1/train/jobs``.

    - Single ``file``: zip extracted, or raw bytes kept as one blob under the stage dir.
    - Multiple ``files``: written as a directory tree (optional ``relativePaths`` CSV aligned by index).
    """
    stager = get_dataset_stager()
    try:
        if files:
            blobs: list[tuple[str, bytes]] = []
            path_list: list[str] = []
            if relative_paths:
                path_list = [p.strip() for p in relative_paths.split(",") if p.strip()]
            for i, upload in enumerate(files):
                data = await upload.read()
                name = path_list[i] if i < len(path_list) else (upload.filename or f"file-{i}")
                blobs.append((name, data))
            result = stager.stage_files(blobs)
        elif file is not None:
            data = await file.read()
            result = stager.stage_bytes(data, filename=file.filename)
        else:
            raise ValueError("Provide multipart file or files")
        return DatasetStageResponse(
            datasetId=result.datasetId,
            datasetUri=result.datasetUri,
            bytes=result.bytes,
            path=result.path,
            createdAt=result.createdAt,
        )
    except ValueError as exc:
        raise _fail(request, status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc


@router.get("/{dataset_id}", response_model=DatasetInfo)
async def get_dataset(request: Request, dataset_id: str) -> DatasetInfo:
    """Metadata for a staged dataset: ``datasetUri``, ``revision``, and the editor link."""
    stager = get_dataset_stager()
    try:
        return _info(stager.get(dataset_id), stager)
    except DatasetNotFound as exc:
        raise _fail(request, status.HTTP_404_NOT_FOUND, "not_found", "Dataset not found") from exc


@router.get("/{dataset_id}/export")
async def export_dataset(request: Request, dataset_id: str) -> FileResponse:
    """The staged ``data/`` tree as a zip, to import into CVAT or Label Studio."""
    stager = get_dataset_stager()
    try:
        meta, path = stager.export_zip(dataset_id)
    except DatasetNotFound as exc:
        raise _fail(request, status.HTTP_404_NOT_FOUND, "not_found", "Dataset not found") from exc
    except DatasetConflict as exc:
        raise _fail(request, status.HTTP_409_CONFLICT, "conflict", str(exc)) from exc
    return FileResponse(
        path,
        media_type="application/zip",
        filename=f"dataset-{meta.datasetId}-r{meta.revision}.zip",
        headers={"X-Dataset-Revision": str(meta.revision)},
        background=BackgroundTask(Path(path).unlink, missing_ok=True),
    )


@router.post("/{dataset_id}/import", response_model=DatasetInfo)
async def import_dataset(
    request: Request,
    dataset_id: str,
    file: Annotated[UploadFile, File()],
    expected_revision: Annotated[int | None, Form(alias="expectedRevision")] = None,
) -> DatasetInfo:
    """Replace ``data/`` with the labeled zip from the editor. ``datasetUri`` does not change.

    Pass ``expectedRevision`` (from the export) to get 409 instead of overwriting a newer import.
    """
    stager = get_dataset_stager()
    data = await file.read()
    try:
        result = stager.import_zip(dataset_id, data, expected_revision=expected_revision)
    except DatasetNotFound as exc:
        raise _fail(request, status.HTTP_404_NOT_FOUND, "not_found", "Dataset not found") from exc
    except DatasetConflict as exc:
        raise _fail(request, status.HTTP_409_CONFLICT, "conflict", str(exc)) from exc
    except ValueError as exc:
        raise _fail(request, status.HTTP_400_BAD_REQUEST, "bad_request", str(exc)) from exc
    return _info(result, stager)
