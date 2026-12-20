"""Nano Banana 3 image generation."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth import error_body, require_api_key
from app.schemas.api import ImageGenerateRequest, ImageGenerateResponse
from app.services.images.generate import ImageGenerateError, generate_image

router = APIRouter(prefix="/v1/images", tags=["images"], dependencies=[Depends(require_api_key)])


@router.post("/generate", response_model=ImageGenerateResponse)
async def images_generate(body: ImageGenerateRequest, request: Request) -> ImageGenerateResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    try:
        result = await generate_image(
            prompt=body.prompt,
            aspect_ratio=body.aspect_ratio,
            image_size=body.image_size,
            background=body.background,
            thinking_level=body.thinking_level,
            reference_images=[item.model_dump(by_alias=True) for item in body.reference_images],
            model=body.model,
        )
    except ImageGenerateError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=error_body("bad_request", str(exc), 400, request_id),
        ) from exc
    except RuntimeError as exc:
        msg = str(exc)
        code = 503 if "not configured" in msg else 502
        raise HTTPException(
            status_code=code,
            detail=error_body("upstream_failed" if code == 502 else "unconfigured", msg, code, request_id),
        ) from exc
    return ImageGenerateResponse.model_validate(result)
