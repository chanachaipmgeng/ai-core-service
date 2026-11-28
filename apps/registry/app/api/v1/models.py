"""Model registry HTTP routes."""

from __future__ import annotations

import base64
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response

from app.core.auth import error_body, require_api_key
from app.schemas.registry import (
    ModelDetailResponse,
    ModelListResponse,
    ModelRegisterJsonRequest,
    ModelVersionEntry,
)
from app.services.registry.store import get_store

router = APIRouter(prefix="/v1/models", tags=["models"], dependencies=[Depends(require_api_key)])


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


def _decode_artifact_b64(raw: str | None) -> bytes | None:
    if not raw:
        return None
    payload = raw
    if "," in raw and raw.strip().lower().startswith("data:"):
        payload = raw.split(",", 1)[1]
    return base64.b64decode(payload)


def _parse_class_list_form(raw: str | None) -> list[str] | None:
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    if text.startswith("["):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except json.JSONDecodeError:
            pass
    return [p.strip() for p in text.split(",") if p.strip()]


@router.get("", response_model=ModelListResponse)
async def list_models() -> ModelListResponse:
    return ModelListResponse(items=get_store().list_models())


@router.post("/register", response_model=ModelVersionEntry, status_code=status.HTTP_201_CREATED)
async def register_model(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    model_key: Annotated[str | None, Form(alias="modelKey")] = None,
    version: Annotated[str | None, Form()] = None,
    storage_uri: Annotated[str | None, Form(alias="storageUri")] = None,
    sha256: Annotated[str | None, Form()] = None,
    class_list: Annotated[str | None, Form(alias="classList")] = None,
    activate: Annotated[bool | None, Form()] = None,
) -> ModelVersionEntry:
    rid = _request_id(request)
    content_type = (request.headers.get("content-type") or "").lower()

    artifact: bytes | None = None
    metrics: dict[str, Any] | None = None
    classes: list[str] | None = None
    activate_flag = False

    try:
        if "application/json" in content_type:
            body = ModelRegisterJsonRequest.model_validate(await request.json())
            model_key = body.modelKey
            version = body.version
            storage_uri = body.storageUri
            sha256 = body.sha256
            classes = body.classList
            metrics = body.metrics
            activate_flag = bool(body.activate)
            artifact = _decode_artifact_b64(body.artifactBase64)
        else:
            if file is not None:
                artifact = await file.read()
            classes = _parse_class_list_form(class_list)
            activate_flag = bool(activate) if activate is not None else False

        if not model_key or not version:
            raise ValueError("modelKey and version are required")

        return get_store().register(
            model_key=model_key,
            version=version,
            artifact=artifact,
            storage_uri=storage_uri,
            sha256=sha256,
            class_list=classes,
            metrics=metrics,
            activate=activate_flag,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc


@router.get("/{model_key}", response_model=ModelDetailResponse)
async def get_model(model_key: str, request: Request) -> ModelDetailResponse:
    detail = get_store().get_model(model_key)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown modelKey: {model_key}", 404, _request_id(request)),
        )
    return detail


@router.post(
    "/{model_key}/versions/{version}/activate",
    response_model=ModelVersionEntry,
)
async def activate_version(model_key: str, version: str, request: Request) -> ModelVersionEntry:
    entry = get_store().activate(model_key, version)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body(
                "not_found",
                f"Unknown model/version: {model_key}@{version}",
                404,
                _request_id(request),
            ),
        )
    return entry


@router.get("/{model_key}/versions/{version}/artifact")
async def download_artifact(model_key: str, version: str, request: Request) -> Response:
    blob = get_store().get_artifact(model_key, version)
    if blob is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body(
                "not_found",
                f"Artifact not found: {model_key}@{version}",
                404,
                _request_id(request),
            ),
        )
    return Response(
        content=blob,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{model_key}-{version}.bin"'},
    )
