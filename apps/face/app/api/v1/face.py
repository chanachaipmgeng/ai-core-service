"""Face inference HTTP routes."""

from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status

from app.core.auth import error_body, require_api_key
from app.core.settings import get_settings
from app.schemas.face import (
    EMBED_DIM,
    FaceCompareRequest,
    FaceCompareResponse,
    FaceDetectResponse,
    FaceEmbedJsonRequest,
    FaceEmbedResponse,
    FaceEmbedded,
    FaceBBox,
    FaceImageJsonRequest,
    FaceLivenessJsonRequest,
    FaceLivenessResponse,
    FaceQualityJsonRequest,
    FaceQualityResponse,
)
from app.services.face.queue import run_on_face_gpu
from app.services.face.service import compare_embeddings, decode_base64_image, get_engine

router = APIRouter(prefix="/v1/vision/face", tags=["face"], dependencies=[Depends(require_api_key)])


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


async def _read_upload(file: UploadFile, *, max_bytes: int) -> bytes:
    data = await file.read()
    if not data:
        raise ValueError("Empty image upload")
    if len(data) > max_bytes:
        raise ValueError(f"Image exceeds max size ({max_bytes} bytes)")
    return data


def _parse_bbox_form(raw: str | None) -> list[float] | None:
    if raw is None or not str(raw).strip():
        return None
    parsed = json.loads(raw)
    if not isinstance(parsed, list) or len(parsed) != 4:
        raise ValueError("bbox must be JSON array [x1,y1,x2,y2]")
    return [float(v) for v in parsed]


@router.post("/detect", response_model=FaceDetectResponse)
async def face_detect(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    detSize: Annotated[int | None, Form()] = None,
) -> FaceDetectResponse:
    settings = get_settings()
    rid = _request_id(request)
    try:
        if file is not None:
            image_bytes = await _read_upload(file, max_bytes=settings.face_max_image_bytes)
            det_size = detSize
        elif request.headers.get("content-type", "").startswith("application/json"):
            payload = FaceImageJsonRequest.model_validate(await request.json())
            image_bytes = decode_base64_image(payload.imageBase64)
            det_size = payload.detSize
        else:
            raise ValueError("Provide multipart file or JSON imageBase64")

        engine = get_engine()

        def _run() -> dict[str, Any]:
            return engine.detect(image_bytes, det_size=det_size)

        result = await run_on_face_gpu(_run, kind="detect")
        return FaceDetectResponse(
            width=int(result["width"]),
            height=int(result["height"]),
            faces=[FaceBBox(**f) for f in result.get("faces", [])],
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc


@router.post("/embed", response_model=FaceEmbedResponse)
async def face_embed(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    maxFaces: Annotated[int, Form()] = 1,
    preCropped: Annotated[bool, Form()] = False,
    bbox: Annotated[str | None, Form()] = None,
) -> FaceEmbedResponse:
    settings = get_settings()
    rid = _request_id(request)
    try:
        if file is not None:
            image_bytes = await _read_upload(file, max_bytes=settings.face_max_image_bytes)
            max_faces = maxFaces
            pre_cropped = preCropped
            box = _parse_bbox_form(bbox)
        elif request.headers.get("content-type", "").startswith("application/json"):
            payload = FaceEmbedJsonRequest.model_validate(await request.json())
            image_bytes = decode_base64_image(payload.imageBase64)
            max_faces = payload.maxFaces
            pre_cropped = payload.preCropped
            box = payload.bbox
        else:
            raise ValueError("Provide multipart file or JSON imageBase64")

        engine = get_engine()

        def _run() -> dict[str, Any]:
            return engine.embed(
                image_bytes,
                max_faces=max_faces,
                pre_cropped=pre_cropped,
                bbox=box,
            )

        result = await run_on_face_gpu(_run, kind="identify")
        faces = []
        for item in result.get("faces", []):
            emb = item["embedding"]
            if len(emb) != EMBED_DIM:
                raise RuntimeError(f"embedding dim {len(emb)} != {EMBED_DIM}")
            faces.append(
                FaceEmbedded(
                    bbox=FaceBBox(**item["bbox"]),
                    embedding=emb,
                    score=item.get("score"),
                )
            )
        return FaceEmbedResponse(modelVersion=result.get("modelVersion", "buffalo_l"), faces=faces)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc


@router.post("/quality", response_model=FaceQualityResponse)
async def face_quality(
    request: Request,
    file: Annotated[UploadFile | None, File()] = None,
    angle: Annotated[str | None, Form()] = None,
) -> FaceQualityResponse:
    settings = get_settings()
    rid = _request_id(request)
    try:
        if file is not None:
            image_bytes = await _read_upload(file, max_bytes=settings.face_max_image_bytes)
            ang = angle
        elif request.headers.get("content-type", "").startswith("application/json"):
            payload = FaceQualityJsonRequest.model_validate(await request.json())
            image_bytes = decode_base64_image(payload.imageBase64)
            ang = payload.angle
        else:
            raise ValueError("Provide multipart file or JSON imageBase64")

        engine = get_engine()

        def _run() -> dict[str, Any]:
            return engine.quality(image_bytes, angle=ang)

        result = await run_on_face_gpu(_run, kind="other")
        return FaceQualityResponse(
            ok=bool(result["ok"]), reason=result.get("reason"), scores=result.get("scores") or {}
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc


@router.post("/liveness", response_model=FaceLivenessResponse)
async def face_liveness(
    request: Request,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> FaceLivenessResponse:
    settings = get_settings()
    rid = _request_id(request)
    try:
        frames: list[bytes] = []
        if files:
            for f in files:
                frames.append(await _read_upload(f, max_bytes=settings.face_max_image_bytes))
        elif request.headers.get("content-type", "").startswith("application/json"):
            payload = FaceLivenessJsonRequest.model_validate(await request.json())
            frames = [decode_base64_image(x) for x in payload.imagesBase64]
        else:
            raise ValueError("Provide multipart files or JSON imagesBase64")

        engine = get_engine()

        def _run() -> dict[str, Any]:
            return engine.liveness(frames)

        result = await run_on_face_gpu(_run, kind="checkin")
        return FaceLivenessResponse(
            passed=bool(result["passed"]),
            reason=result.get("reason"),
            scores=result.get("scores") or {},
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc


@router.post("/compare", response_model=FaceCompareResponse)
async def face_compare(request: Request, body: FaceCompareRequest) -> FaceCompareResponse:
    rid = _request_id(request)
    try:
        result = compare_embeddings(body.embeddingA, body.embeddingB, threshold=body.threshold)
        return FaceCompareResponse(**result)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, rid),
        ) from exc
