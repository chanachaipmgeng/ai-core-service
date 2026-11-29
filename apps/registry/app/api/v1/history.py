"""Ops playground history HTTP routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.core.auth import error_body, require_api_key
from app.schemas.registry import PlaygroundEvent, PlaygroundEventCreate, PlaygroundEventListResponse
from app.services.registry.history import get_history_store

router = APIRouter(prefix="/v1/ops/history", tags=["ops"], dependencies=[Depends(require_api_key)])


def _request_id(request: Request) -> str:
    return getattr(request.state, "request_id", None) or "unknown"


@router.get("", response_model=PlaygroundEventListResponse)
async def list_history(
    lab: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> PlaygroundEventListResponse:
    if lab is not None and lab not in ("gateway", "face", "vision"):
        return PlaygroundEventListResponse(items=[])
    return PlaygroundEventListResponse(items=get_history_store().list_events(lab=lab, limit=limit))


@router.post("", response_model=PlaygroundEvent, status_code=status.HTTP_201_CREATED)
async def record_history(body: PlaygroundEventCreate) -> PlaygroundEvent:
    if not body.summary.strip():
        body = body.model_copy(update={"summary": body.action})
    return get_history_store().add(body)


@router.delete("/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_history(event_id: str, request: Request) -> None:
    if not get_history_store().delete(event_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=error_body("not_found", f"Unknown history id: {event_id}", 404, _request_id(request)),
        )
