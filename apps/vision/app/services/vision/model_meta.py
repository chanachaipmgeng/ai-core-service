"""Read registry materialize sidecars (``{modelId}.meta.json``) under VISION_MODELS_DIR."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


def meta_path_for(models_dir: str, model_id: str) -> Path:
    stem = Path(model_id).stem if model_id else ""
    return Path(models_dir or "models") / f"{stem}.meta.json"


def load_model_meta(models_dir: str, model_id: str) -> dict[str, Any] | None:
    path = meta_path_for(models_dir, model_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def class_list_for(models_dir: str, model_id: str) -> list[str] | None:
    meta = load_model_meta(models_dir, model_id)
    if not meta:
        return None
    raw = meta.get("classList")
    if raw is None:
        return None
    if isinstance(raw, list):
        return [str(x) for x in raw]
    return None
