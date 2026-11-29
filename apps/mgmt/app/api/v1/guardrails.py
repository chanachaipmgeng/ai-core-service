"""PII and prompt-injection checks, and the pre-promote eval record."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Request

from app.api.v1.deps import fail, project_id_of
from app.services.guardrails import (
    builtin_cases,
    check_text,
    evaluate_cases,
    get_eval_store,
    utcnow,
)

router = APIRouter(prefix="/v1/core/guardrails", tags=["guardrails"])

_MAX_TEXT = 20_000
_MAX_CASES = 50


@router.post("/check")
async def check(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    body = await _object(request)
    text = body.get("text")
    if not isinstance(text, str) or not text.strip():
        raise fail(request, 400, "bad_request", "text is required")
    if len(text) > _MAX_TEXT:
        raise fail(request, 413, "payload_too_large", "text is too long")
    return {"project_id": project_id, **check_text(text)}


@router.post("/eval")
async def eval_model(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    body = await _object(request)
    model_key = str(body.get("model_key") or body.get("modelKey") or "").strip()
    version = str(body.get("version") or "").strip()
    if not model_key or not version or len(model_key) > 128 or len(version) > 64:
        raise fail(request, 400, "bad_request", "model_key and version are required")
    cases = body.get("cases")
    if cases is None:
        selected = builtin_cases()
    else:
        selected = _parse_cases(request, cases)
    block_promote = body.get("block_promote", body.get("blockPromote", True))
    if not isinstance(block_promote, bool):
        raise fail(request, 400, "bad_request", "block_promote must be a boolean")
    outcome = evaluate_cases(selected)
    record = {
        "project_id": project_id,
        "model_key": model_key,
        "version": version,
        "block_promote": block_promote,
        "evaluated_at": utcnow(),
        **outcome,
    }
    get_eval_store().put(project_id, model_key, version, record)
    return record


@router.get("/eval")
async def get_eval(request: Request) -> dict[str, Any]:
    project_id = project_id_of(request)
    model_key = (request.query_params.get("model_key") or request.query_params.get("modelKey") or "").strip()
    version = (request.query_params.get("version") or "").strip()
    if not model_key or not version:
        raise fail(request, 400, "bad_request", "model_key and version are required")
    row = get_eval_store().get(project_id, model_key, version)
    if row is None:
        raise fail(request, 404, "not_found", "No eval is stored for this project and model version")
    return row


def _parse_cases(request: Request, cases: object) -> list[dict[str, Any]]:
    if not isinstance(cases, list) or not cases:
        raise fail(request, 400, "bad_request", "cases must be a non-empty list")
    if len(cases) > _MAX_CASES:
        raise fail(request, 400, "bad_request", f"cases is limited to {_MAX_CASES}")
    parsed: list[dict[str, Any]] = []
    for item in cases:
        if not isinstance(item, dict):
            raise fail(request, 400, "bad_request", "Each case must be an object")
        text = item.get("text")
        expect = str(item.get("expect") or "").strip().lower()
        if not isinstance(text, str) or not text.strip():
            raise fail(request, 400, "bad_request", "Each case needs text")
        if len(text) > _MAX_TEXT:
            raise fail(request, 413, "payload_too_large", "case text is too long")
        if expect not in {"allow", "block"}:
            raise fail(request, 400, "bad_request", "expect must be allow or block")
        parsed.append({"name": str(item.get("name") or ""), "text": text, "expect": expect})
    return parsed


async def _object(request: Request) -> dict[str, Any]:
    raw = await request.body()
    if not raw:
        raise fail(request, 400, "bad_request", "Body must be a JSON object")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise fail(request, 400, "bad_request", "Body must be JSON") from exc
    if not isinstance(data, dict):
        raise fail(request, 400, "bad_request", "Body must be a JSON object")
    return data
