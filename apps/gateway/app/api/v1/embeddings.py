"""Text embedding route."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.core.auth import error_body, require_api_key
from app.schemas.api import EmbeddingsRequest, EmbeddingsResponse
from app.services.embeddings.service import embed_texts

router = APIRouter(prefix="/v1", tags=["embeddings"], dependencies=[Depends(require_api_key)])


@router.post("/embeddings", response_model=EmbeddingsResponse)
async def create_embeddings(body: EmbeddingsRequest, request: Request) -> EmbeddingsResponse:
    request_id = getattr(request.state, "request_id", "unknown")
    try:
        vectors, provider, model, dims = await embed_texts(
            body.texts,
            task_type=body.task_type,
        )
    except RuntimeError as exc:
        msg = str(exc)
        code = 503 if "required" in msg.lower() or "refusing" in msg.lower() else 502
        raise HTTPException(
            status_code=code,
            detail=error_body("upstream_failed" if code == 502 else "unconfigured", msg, code, request_id),
        ) from exc
    return EmbeddingsResponse(vectors=vectors, dims=dims, model=model, provider=provider)  # type: ignore[arg-type]
