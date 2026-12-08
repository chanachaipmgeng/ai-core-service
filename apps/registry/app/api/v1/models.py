"""Model registry HTTP routes."""

from __future__ import annotations

import base64
import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from fastapi.responses import Response

from app.core.auth import error_body, require_api_key
from app.core.settings import get_settings
from app.schemas.registry import (
    ModelComparison,
    ModelComparisonList,
    ModelCompareRequest,
    ModelDeployRequest,
    ModelDeployResponse,
    ModelDetailResponse,
    ModelListResponse,
    ModelRegisterJsonRequest,
    ModelRollbackRequest,
    ModelVersionEntry,
)
from app.services.registry.materialize import materialize_after_activate, materialize_version
from app.services.registry.metadata import (
    normalize_class_list,
    normalize_framework,
    normalize_metrics,
    normalize_task,
)
from app.services.registry.store import get_store
from app.services.registry.compare import get_compare_store, promote_block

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


def _apply_materialize(entry: ModelVersionEntry) -> ModelVersionEntry:
    settings = get_settings()
    result = materialize_after_activate(
        get_store(),
        entry,
        dest_dir=settings.registry_materialize_dir,
        on_activate=settings.registry_materialize_on_activate,
        reload_url=settings.vision_reload_url,
        api_key=next(iter(settings.api_keys()), ""),
    )
    if result is None:
        return entry
    data = entry.model_dump()
    data["materializedPath"] = result.path
    if result.skipped:
        data["materializeDetail"] = result.detail
    elif not result.ok:
        data["materializeDetail"] = result.detail
    else:
        data["materializeDetail"] = result.detail or "materialized"
    return ModelVersionEntry(**data)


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
    framework: Annotated[str | None, Form()] = None,
    task: Annotated[str | None, Form()] = None,
    activate: Annotated[bool | None, Form()] = None,
) -> ModelVersionEntry:
    rid = _request_id(request)
    content_type = (request.headers.get("content-type") or "").lower()

    artifact: bytes | None = None
    metrics: dict[str, Any] | None = None
    classes: list[str] | None = None
    fw: str | None = None
    task_val: str | None = None
    activate_flag = False

    try:
        if "application/json" in content_type:
            body = ModelRegisterJsonRequest.model_validate(await request.json())
            model_key = body.modelKey
            version = body.version
            storage_uri = body.storageUri
            sha256 = body.sha256
            classes = normalize_class_list(body.classList)
            metrics = normalize_metrics(body.metrics)
            fw = normalize_framework(body.framework)
            task_val = normalize_task(body.task)
            activate_flag = bool(body.activate)
            artifact = _decode_artifact_b64(body.artifactBase64)
        else:
            if file is not None:
                artifact = await file.read()
            classes = normalize_class_list(_parse_class_list_form(class_list))
            fw = normalize_framework(framework)
            task_val = normalize_task(task)
            activate_flag = bool(activate) if activate is not None else False

        if not model_key or not version:
            raise ValueError("modelKey and version are required")
        if activate_flag:
            _require_promote_allowed(model_key, version, request)

        entry = get_store().register(
            model_key=model_key,
            version=version,
            artifact=artifact,
            storage_uri=storage_uri,
            sha256=sha256,
            class_list=classes,
            metrics=metrics,
            framework=fw,
            task=task_val,
            activate=activate_flag,
        )
        if activate_flag or entry.isCurrent:
            entry = _apply_materialize(entry)
        return entry
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc


def _require_promote_allowed(model_key: str, version: str, request: Request) -> None:
    """409 when REGISTRY_PROMOTE_GATE=compare and no passing comparison covers this promote."""
    message = promote_block(model_key, version)
    if message:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=error_body("promote_gated", message, 409, _request_id(request)),
        )


@router.post(
    "/{model_key}/compare",
    response_model=ModelComparison,
    status_code=status.HTTP_202_ACCEPTED,
)
async def start_compare(model_key: str, body: ModelCompareRequest, request: Request) -> ModelComparison:
    """Score candidate and baseline (default: production) on the same data. Poll the result."""
    rid = _request_id(request)
    detail = get_store().get_model(model_key)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown modelKey: {model_key}", 404, rid),
        )
    baseline = (body.baseline or detail.currentVersion or "").strip()
    candidate = body.candidate.strip()
    if not baseline:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "No baseline: the model has no production version", 400, rid),
        )
    known = {v.version for v in detail.versions}
    for name in (candidate, baseline):
        if name not in known:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=error_body("not_found", f"Unknown model/version: {model_key}@{name}", 404, rid),
            )
    if candidate == baseline:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "candidate and baseline are the same version", 400, rid),
        )
    return get_compare_store().create(model_key, baseline, body.model_copy(update={"candidate": candidate}))


@router.get("/{model_key}/compare", response_model=ModelComparisonList)
async def list_compares(model_key: str) -> ModelComparisonList:
    return ModelComparisonList(items=get_compare_store().list(model_key))


@router.get("/{model_key}/compare/{compare_id}", response_model=ModelComparison)
async def get_compare(model_key: str, compare_id: str, request: Request) -> ModelComparison:
    row = get_compare_store().get(model_key, compare_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown compareId: {compare_id}", 404, _request_id(request)),
        )
    return row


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
    _require_promote_allowed(model_key, version, request)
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
    return _apply_materialize(entry)


@router.post("/{model_key}/deploy", response_model=ModelDeployResponse)
async def deploy_model(model_key: str, request: Request) -> ModelDeployResponse:
    """Activate (optional) + materialize into vision models dir.

    Product ``modelId`` for detect must equal registry ``modelKey``.
    """
    rid = _request_id(request)
    settings = get_settings()
    body = ModelDeployRequest()
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            raw = await request.json()
            if raw:
                body = ModelDeployRequest.model_validate(raw)
        except Exception:  # noqa: BLE001
            body = ModelDeployRequest()

    store = get_store()
    detail = store.get_model(model_key)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown modelKey: {model_key}", 404, rid),
        )

    version = (body.version or detail.currentVersion or "").strip()
    if not version:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", "No version to deploy", 400, rid),
        )

    if body.activate:
        _require_promote_allowed(model_key, version, request)
        entry = store.activate(model_key, version)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=error_body(
                    "not_found",
                    f"Unknown model/version: {model_key}@{version}",
                    404,
                    rid,
                ),
            )
    else:
        entry = next((v for v in detail.versions if v.version == version), None)
        if entry is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=error_body(
                    "not_found",
                    f"Unknown model/version: {model_key}@{version}",
                    404,
                    rid,
                ),
            )

    result = materialize_version(
        store,
        model_key=model_key,
        version=version,
        dest_dir=settings.registry_materialize_dir,
        reload_url=settings.vision_reload_url,
        api_key=next(iter(settings.api_keys()), ""),
    )
    if not result.ok and not result.skipped:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("materialize_failed", result.detail or "materialize failed", 400, rid),
        )

    data = entry.model_dump()
    data["materializedPath"] = result.path
    data["materializeDetail"] = result.detail
    enriched = ModelVersionEntry(**data)

    return ModelDeployResponse(
        modelKey=model_key,
        version=version,
        isCurrent=enriched.isCurrent,
        materialized=bool(result.ok and not result.skipped and result.path),
        materializedPath=result.path,
        metaPath=result.metaPath,
        reloadNotified=result.reloadNotified,
        detail=result.detail
        or ("materialized" if result.path else "REGISTRY_MATERIALIZE_DIR unset"),
        entry=enriched,
    )


def _rollback_target(detail: ModelDetailResponse, explicit: str | None) -> str:
    chosen = (explicit or "").strip()
    if chosen:
        return chosen
    if detail.previousProductionVersion:
        return detail.previousProductionVersion
    others = [v for v in detail.versions if v.version != detail.currentVersion]
    produced = [v for v in others if v.stage == "production"]
    pool = produced or others
    pool.sort(key=lambda v: v.createdAt or "", reverse=True)
    if not pool:
        raise ValueError("No previous version to roll back to")
    return pool[0].version


@router.post("/{model_key}/rollback", response_model=ModelDeployResponse)
async def rollback_model(model_key: str, request: Request) -> ModelDeployResponse:
    """Re-activate the previous production artifact, materialize, and notify vision reload.

    A second call swaps back to the version this rollback replaced.
    """
    rid = _request_id(request)
    body = ModelRollbackRequest()
    content_type = (request.headers.get("content-type") or "").lower()
    if "application/json" in content_type:
        try:
            raw = await request.json()
            if raw:
                body = ModelRollbackRequest.model_validate(raw)
        except Exception:  # noqa: BLE001
            body = ModelRollbackRequest()

    store = get_store()
    detail = store.get_model(model_key)
    if detail is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown modelKey: {model_key}", 404, rid),
        )

    try:
        target = _rollback_target(detail, body.version)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc

    if target == detail.currentVersion:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body(
                "bad_request",
                f"{target} is already the production version",
                400,
                rid,
            ),
        )
    if not any(v.version == target for v in detail.versions):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown model/version: {model_key}@{target}", 404, rid),
        )

    replaced = detail.currentVersion
    entry = store.activate(model_key, target)
    if entry is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown model/version: {model_key}@{target}", 404, rid),
        )

    settings = get_settings()
    result = materialize_version(
        store,
        model_key=model_key,
        version=target,
        dest_dir=settings.registry_materialize_dir,
        reload_url=settings.vision_reload_url,
        api_key=next(iter(settings.api_keys()), ""),
    )
    if not result.ok and not result.skipped:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("materialize_failed", result.detail or "materialize failed", 400, rid),
        )

    data = entry.model_dump()
    data["materializedPath"] = result.path
    data["materializeDetail"] = result.detail
    enriched = ModelVersionEntry(**data)
    materialize_note = result.detail or (
        "materialized" if result.path else "REGISTRY_MATERIALIZE_DIR unset"
    )
    return ModelDeployResponse(
        modelKey=model_key,
        version=target,
        isCurrent=enriched.isCurrent,
        materialized=bool(result.ok and not result.skipped and result.path),
        materializedPath=result.path,
        metaPath=result.metaPath,
        reloadNotified=result.reloadNotified,
        detail=f"rolled back; {materialize_note}",
        entry=enriched,
        rolledBackFrom=replaced or None,
    )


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
