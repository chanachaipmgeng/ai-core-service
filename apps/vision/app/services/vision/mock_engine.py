"""Deterministic vision engine for CI — no Ultralytics / ONNX / CUDA / weights."""

from __future__ import annotations

import base64
import hashlib
from pathlib import Path
from typing import Any

from app.services.vision.model_meta import load_model_meta


# COCO-80 subset used for synthetic labels
_COCO_LABELS = (
    "person",
    "bicycle",
    "car",
    "motorcycle",
    "bus",
    "truck",
    "dog",
    "cat",
    "chair",
    "bottle",
)


def decode_base64_image(raw: str) -> bytes:
    s = (raw or "").strip()
    if "," in s and s.lower().startswith("data:"):
        s = s.split(",", 1)[1]
    try:
        return base64.b64decode(s, validate=False)
    except Exception as exc:  # noqa: BLE001
        raise ValueError("Invalid imageBase64") from exc


def _pseudo_size(image_bytes: bytes) -> tuple[int, int]:
    h = int(hashlib.sha256(image_bytes[:64] or b"x").hexdigest()[:4], 16)
    width = 320 + (h % 320)
    height = 240 + ((h >> 4) % 240)
    return width, height


def _parse_class_filters(classes: list[str] | None) -> set[str] | None:
    if not classes:
        return None
    return {c.strip().lower() for c in classes if str(c).strip()}


def _filter_dets(dets: list[dict[str, Any]], classes: list[str] | None) -> list[dict[str, Any]]:
    wanted = _parse_class_filters(classes)
    if not wanted:
        return dets
    out: list[dict[str, Any]] = []
    for d in dets:
        label = str(d.get("label", "")).lower()
        cid = str(d.get("classId", ""))
        if label in wanted or cid in wanted:
            out.append(d)
    return out


class MockVisionEngine:
    name = "mock"

    def __init__(
        self,
        *,
        device: str = "cpu",
        default_model: str = "yolov8n",
        models_dir: str = "models",
    ) -> None:
        self.device = device or "cpu"
        self.default_model = default_model or "yolov8n"
        self.models_dir = models_dir
        self._loaded = True

    @property
    def loaded(self) -> bool:
        return self._loaded

    @property
    def model_id(self) -> str:
        return self.default_model

    def load(self, model_id: str | None = None) -> None:
        _ = model_id
        self._loaded = True

    def list_models(self) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        root = Path(self.models_dir)
        if root.is_dir():
            for p in sorted(root.glob("*")):
                if p.suffix.lower() not in {".pt", ".onnx", ".engine"}:
                    continue
                seen.add(p.stem)
                meta = load_model_meta(self.models_dir, p.stem) or {}
                found.append(
                    {
                        "id": p.stem,
                        "engine": self.name,
                        "path": str(p),
                        "available": True,
                        "default": p.stem == self.default_model,
                        "classList": meta.get("classList"),
                        "version": meta.get("version"),
                        "metrics": meta.get("metrics"),
                        "fromRegistry": bool(meta),
                    }
                )
        if self.default_model not in seen:
            meta = load_model_meta(self.models_dir, self.default_model) or {}
            found.insert(
                0,
                {
                    "id": self.default_model,
                    "engine": self.name,
                    "path": None,
                    "available": True,
                    "default": True,
                    "classList": meta.get("classList"),
                    "version": meta.get("version"),
                    "metrics": meta.get("metrics"),
                    "fromRegistry": bool(meta),
                },
            )
        return found

    def detect(
        self,
        image_bytes: bytes,
        *,
        model_id: str | None = None,
        confidence: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
        classes: list[str] | None = None,
    ) -> dict[str, Any]:
        _ = iou, imgsz
        mid = (model_id or self.default_model).strip() or self.default_model
        width, height = _pseudo_size(image_bytes)
        seed = hashlib.sha256(image_bytes[:128] or b"x").digest()
        n = 1 + (seed[0] % 3)  # 1..3 boxes
        conf_floor = float(confidence if confidence is not None else 0.5)
        dets: list[dict[str, Any]] = []
        for i in range(n):
            label_idx = seed[i + 1] % len(_COCO_LABELS)
            label = _COCO_LABELS[label_idx]
            # Spread boxes across the frame
            cx = width * (0.25 + 0.25 * i)
            cy = height * (0.35 + 0.15 * (i % 2))
            bw = width * 0.18
            bh = height * 0.28
            x1 = max(0.0, cx - bw / 2)
            y1 = max(0.0, cy - bh / 2)
            x2 = min(float(width - 1), cx + bw / 2)
            y2 = min(float(height - 1), cy + bh / 2)
            conf = 0.55 + (seed[i + 4] % 40) / 100.0  # 0.55..0.94
            if conf < conf_floor:
                continue
            dets.append(
                {
                    "bbox": [float(x1), float(y1), float(x2), float(y2)],
                    "confidence": float(conf),
                    "label": label,
                    "classId": int(label_idx),
                }
            )
        dets = _filter_dets(dets, classes)
        meta = load_model_meta(self.models_dir, mid) or {}
        return {
            "width": int(width),
            "height": int(height),
            "modelId": mid,
            "detections": dets,
            "classList": meta.get("classList"),
            "metrics": meta.get("metrics"),
        }

    def detect_batch(
        self,
        images: list[bytes],
        *,
        model_id: str | None = None,
        confidence: float | None = None,
        iou: float | None = None,
        imgsz: int | None = None,
        classes: list[str] | None = None,
    ) -> dict[str, Any]:
        mid = (model_id or self.default_model).strip() or self.default_model
        results = [
            self.detect(
                img,
                model_id=mid,
                confidence=confidence,
                iou=iou,
                imgsz=imgsz,
                classes=classes,
            )
            for img in images
        ]
        return {"modelId": mid, "results": results}
