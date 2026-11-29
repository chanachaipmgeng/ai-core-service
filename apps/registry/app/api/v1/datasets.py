"""Thin dataset stage HTTP routes."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.core.auth import error_body, require_api_key
from app.schemas.registry import DatasetStageResponse
from app.services.registry.datasets import get_dataset_stager

router = APIRouter(prefix="/v1/datasets", tags=["datasets"], dependencies=[Depends(require_api_key)])


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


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
    rid = _request_id(request)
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
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc
