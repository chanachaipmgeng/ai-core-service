"""Vision detect HTTP routes."""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.core.auth import error_body, require_api_key
from app.core.settings import get_settings
from app.schemas.vision import (
    VisionDetectBatchJsonRequest,
    VisionDetectBatchResponse,
    VisionDetectJsonRequest,
    VisionDetectResponse,
    VisionDetection,
    VisionModelInfo,
    VisionModelsResponse,
    VisionReloadResponse,
)
from app.services.vision.model_meta import load_model_meta
from app.services.vision.queue import run_on_vision_gpu, run_vision_detect_batched
from app.services.vision.service import decode_base64_image, get_engine, reset_engine_cache

router = APIRouter(prefix="/v1/vision", tags=["vision"], dependencies=[Depends(require_api_key)])


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


async def _read_upload(file: UploadFile, *, max_bytes: int) -> bytes:
    data = await file.read()
    if not data:
        raise ValueError("Empty image upload")
    if len(data) > max_bytes:
        raise ValueError(f"Image exceeds max size ({max_bytes} bytes)")
    return data


def _parse_classes_form(raw: str | None) -> list[str] | None:
    if raw is None or not str(raw).strip():
        return None
    return [p.strip() for p in str(raw).split(",") if p.strip()]


def _enrich_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Attach registry sidecar classList/metrics when missing from engine output."""
    settings = get_settings()
    mid = str(payload.get("modelId") or settings.vision_default_model)
    meta = load_model_meta(settings.vision_models_dir, mid) or {}
    if payload.get("classList") is None and meta.get("classList") is not None:
        payload = {**payload, "classList": meta.get("classList")}
    if payload.get("metrics") is None and meta.get("metrics") is not None:
        payload = {**payload, "metrics": meta.get("metrics")}
    return payload


def _to_response(payload: dict[str, Any]) -> VisionDetectResponse:
    payload = _enrich_payload(payload)
    dets = [
        VisionDetection(
            bbox=d["bbox"],
            confidence=float(d["confidence"]),
            label=str(d["label"]),
            classId=int(d["classId"]),
            trackId=d.get("trackId"),
        )
        for d in payload.get("detections", [])
    ]
    return VisionDetectResponse(
        width=int(payload["width"]),
        height=int(payload["height"]),
        modelId=str(payload["modelId"]),
        detections=dets,
        classList=payload.get("classList"),
        metrics=payload.get("metrics"),
    )


@router.get("/models", response_model=VisionModelsResponse)
async def vision_models() -> VisionModelsResponse:
    settings = get_settings()
    engine = get_engine()
    models = [VisionModelInfo(**m) for m in engine.list_models()]
    return VisionModelsResponse(
        defaultModelId=settings.vision_default_model,
        engine=getattr(engine, "name", settings.vision_engine),
        models=models,
    )


@router.post("/reload", response_model=VisionReloadResponse)
async def vision_reload() -> VisionReloadResponse:
    """Drop cached engine and reload default weights (after registry materialize)."""
    reset_engine_cache()
    engine = get_engine()
    return VisionReloadResponse(
        reloaded=True,
        engine=getattr(engine, "name", get_settings().vision_engine),
        modelId=getattr(engine, "model_id", None),
        modelLoaded=bool(getattr(engine, "loaded", False)),
    )


@router.post("/detect", response_model=VisionDetectResponse)
async def vision_detect(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    modelId: Annotated[str | None, Form()] = None,
    confidence: Annotated[float | None, Form()] = None,
    iou: Annotated[float | None, Form()] = None,
    imgsz: Annotated[int | None, Form()] = None,
    classes: Annotated[str | None, Form()] = None,
) -> VisionDetectResponse:
    settings = get_settings()
    rid = _request_id(request)
    try:
        class_list: list[str] | None
        if file is not None:
            image_bytes = await _read_upload(file, max_bytes=settings.vision_max_image_bytes)
            mid, conf, nms, size = modelId, confidence, iou, imgsz
            class_list = _parse_classes_form(classes)
        elif request.headers.get("content-type", "").startswith("application/json"):
            payload = VisionDetectJsonRequest.model_validate(await request.json())
            image_bytes = decode_base64_image(payload.imageBase64)
            mid, conf, nms, size = payload.modelId, payload.confidence, payload.iou, payload.imgsz
            class_list = payload.classes
        else:
            raise ValueError("Provide multipart file or JSON imageBase64")

        engine = get_engine()

        if settings.vision_max_batch > 1:
            # Same model and predict parameters -> may share one forward with other callers.
            key = (mid, conf, nms, size, tuple(class_list) if class_list is not None else None)

            def _run_many(images: list[bytes]) -> list[dict[str, Any]]:
                out = engine.detect_batch(
                    images,
                    model_id=mid,
                    confidence=conf,
                    iou=nms,
                    imgsz=size,
                    classes=class_list,
                )
                return list(out.get("results", []))

            result = await run_vision_detect_batched(image_bytes, key=key, batch_fn=_run_many)
            return _to_response(result)

        def _run() -> dict[str, Any]:
            return engine.detect(
                image_bytes,
                model_id=mid,
                confidence=conf,
                iou=nms,
                imgsz=size,
                classes=class_list,
            )

        result = await run_on_vision_gpu(_run)
        return _to_response(result)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("model_missing", str(exc), 400, rid),
        ) from exc


@router.post("/detect/batch", response_model=VisionDetectBatchResponse)
async def vision_detect_batch(
    request: Request,
    files: Annotated[list[UploadFile] | None, File()] = None,
    modelId: Annotated[str | None, Form()] = None,
    confidence: Annotated[float | None, Form()] = None,
    iou: Annotated[float | None, Form()] = None,
    imgsz: Annotated[int | None, Form()] = None,
    classes: Annotated[str | None, Form()] = None,
) -> VisionDetectBatchResponse:
    settings = get_settings()
    rid = _request_id(request)
    try:
        images: list[bytes] = []
        class_list: list[str] | None
        if files:
            for f in files:
                images.append(await _read_upload(f, max_bytes=settings.vision_max_image_bytes))
            mid, conf, nms, size = modelId, confidence, iou, imgsz
            class_list = _parse_classes_form(classes)
        elif request.headers.get("content-type", "").startswith("application/json"):
            payload = VisionDetectBatchJsonRequest.model_validate(await request.json())
            images = [decode_base64_image(x) for x in payload.imagesBase64]
            mid, conf, nms, size = payload.modelId, payload.confidence, payload.iou, payload.imgsz
            class_list = payload.classes
        else:
            raise ValueError("Provide multipart files or JSON imagesBase64")
        if not images:
            raise ValueError("At least one image is required")

        engine = get_engine()

        def _run() -> dict[str, Any]:
            return engine.detect_batch(
                images,
                model_id=mid,
                confidence=conf,
                iou=nms,
                imgsz=size,
                classes=class_list,
            )

        result = await run_on_vision_gpu(_run)
        return VisionDetectBatchResponse(
            modelId=str(result["modelId"]),
            results=[_to_response(r) for r in result.get("results", [])],
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("model_missing", str(exc), 400, rid),
        ) from exc
