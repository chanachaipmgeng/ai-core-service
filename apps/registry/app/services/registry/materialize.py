"""Materialize activated registry artifacts into VISION_MODELS_DIR (shared volume).

Closes register → activate → infer: vision loads by ``modelId`` == ``modelKey``.
Optional HTTP notify to vision ``POST /v1/vision/reload``.
"""

from __future__ import annotations

import json
import logging
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.schemas.registry import ModelVersionEntry
from app.services.registry.store import RegistryStore

logger = logging.getLogger(__name__)


@dataclass
class MaterializeResult:
    ok: bool
    modelKey: str
    version: str
    path: str | None = None
    metaPath: str | None = None
    skipped: bool = False
    detail: str | None = None
    reloadNotified: bool = False


def guess_weight_extension(blob: bytes, *, model_key: str = "") -> str:
    """Best-effort extension for YOLO-ish weights."""
    key = (model_key or "").lower()
    if key.endswith(".onnx") or blob[:4] == b"\x08\x00\x00\x00":
        return ".onnx"
    if key.endswith(".engine"):
        return ".engine"
    # Ultralytics .pt is typically a zip (PK)
    if len(blob) >= 2 and blob[:2] == b"PK":
        return ".pt"
    if key.endswith(".pt"):
        return ".pt"
    return ".pt"


def _safe_stem(model_key: str) -> str:
    stem = Path(model_key).name.strip()
    for suffix in (".pt", ".onnx", ".engine"):
        if stem.lower().endswith(suffix):
            stem = stem[: -len(suffix)]
            break
    if not stem or stem in {".", ".."} or "/" in stem or "\\" in stem:
        raise ValueError(f"Invalid modelKey for materialize: {model_key!r}")
    return stem


def write_materialized_weight(
    *,
    dest_dir: str | Path,
    model_key: str,
    version: str,
    blob: bytes,
    entry: ModelVersionEntry,
) -> MaterializeResult:
    root = Path(dest_dir)
    root.mkdir(parents=True, exist_ok=True)
    stem = _safe_stem(model_key)
    ext = guess_weight_extension(blob, model_key=model_key)
    weight_path = root / f"{stem}{ext}"
    meta_path = root / f"{stem}.meta.json"
    weight_path.write_bytes(blob)
    meta: dict[str, Any] = {
        "modelKey": model_key,
        "modelId": stem,
        "version": version,
        "sha256": entry.sha256,
        "storageUri": entry.storageUri,
        "classList": entry.classList,
        "metrics": entry.metrics,
        "framework": entry.framework,
        "task": entry.task,
        "fileSizeBytes": entry.fileSizeBytes,
    }
    meta_path.write_text(json.dumps(meta, indent=2, sort_keys=True), encoding="utf-8")
    return MaterializeResult(
        ok=True,
        modelKey=model_key,
        version=version,
        path=str(weight_path),
        metaPath=str(meta_path),
    )


def notify_vision_reload(url: str, *, api_key: str = "", timeout_s: float = 5.0) -> bool:
    target = (url or "").strip()
    if not target:
        return False
    req = urllib.request.Request(target, data=b"{}", method="POST")
    req.add_header("Content-Type", "application/json")
    if api_key:
        req.add_header("X-API-Key", api_key)
    try:
        with urllib.request.urlopen(req, timeout=timeout_s) as resp:  # noqa: S310 — operator URL
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        logger.warning("Vision reload notify failed (%s): %s", target, exc)
        return False


def materialize_version(
    store: RegistryStore,
    *,
    model_key: str,
    version: str,
    dest_dir: str | None,
    reload_url: str = "",
    api_key: str = "",
) -> MaterializeResult:
    """Copy artifact bytes into ``dest_dir`` as ``{modelKey}.pt`` (+ sidecar meta)."""
    if not (dest_dir or "").strip():
        return MaterializeResult(
            ok=True,
            modelKey=model_key,
            version=version,
            skipped=True,
            detail="REGISTRY_MATERIALIZE_DIR unset — activate only updates pointer",
        )

    detail = store.get_model(model_key)
    if detail is None:
        return MaterializeResult(
            ok=False,
            modelKey=model_key,
            version=version,
            detail=f"Unknown modelKey: {model_key}",
        )
    entry = next((v for v in detail.versions if v.version == version), None)
    if entry is None:
        return MaterializeResult(
            ok=False,
            modelKey=model_key,
            version=version,
            detail=f"Unknown version: {model_key}@{version}",
        )

    blob = store.get_artifact(model_key, version)
    if blob is None:
        return MaterializeResult(
            ok=False,
            modelKey=model_key,
            version=version,
            detail="Artifact bytes not available",
        )

    result = write_materialized_weight(
        dest_dir=dest_dir.strip(),
        model_key=model_key,
        version=version,
        blob=blob,
        entry=entry,
    )
    if reload_url.strip():
        result.reloadNotified = notify_vision_reload(reload_url, api_key=api_key)
    return result


def materialize_after_activate(
    store: RegistryStore,
    entry: ModelVersionEntry,
    *,
    dest_dir: str | None,
    on_activate: bool,
    reload_url: str = "",
    api_key: str = "",
) -> MaterializeResult | None:
    """Hook for activate / register(activate=true). Returns None when disabled."""
    if not on_activate:
        return None
    return materialize_version(
        store,
        model_key=entry.modelKey,
        version=entry.version,
        dest_dir=dest_dir,
        reload_url=reload_url,
        api_key=api_key,
    )
