"""Resolve model weight paths under VISION_MODELS_DIR."""

from __future__ import annotations

from pathlib import Path


def resolve_model_path(models_dir: str, model_id: str, *, extensions: tuple[str, ...] = (".pt", ".onnx")) -> Path:
    """Resolve ``model_id`` to a file path.

    Accepts a bare stem (``yolov8n``), a filename (``yolov8n.pt``), or an absolute path.
    """
    raw = (model_id or "").strip()
    if not raw:
        raise ValueError("modelId is empty")
    candidate = Path(raw)
    if candidate.is_file():
        return candidate
    root = Path(models_dir or "models")
    if candidate.suffix:
        p = root / candidate.name
        if p.is_file():
            return p
        return p  # may not exist yet — callers check
    for ext in extensions:
        p = root / f"{raw}{ext}"
        if p.is_file():
            return p
    # Prefer first extension as the canonical missing path
    return root / f"{raw}{extensions[0]}"
