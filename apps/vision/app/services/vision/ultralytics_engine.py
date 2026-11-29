"""Ultralytics YOLOv8 wrapper — ported from IVAP ``YOLODetector`` (stateless HTTP)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import numpy as np

from app.services.vision.mock_engine import _filter_dets
from app.services.vision.model_meta import load_model_meta
from app.services.vision.path_utils import resolve_model_path
from app.services.vision.triton_stub import TritonVisionClient

logger = logging.getLogger(__name__)


def _decode_bgr(image_bytes: bytes) -> np.ndarray:
    import cv2

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Could not decode image bytes")
    return frame


def _cuda_available() -> bool:
    try:
        import torch

        return bool(torch.cuda.is_available())
    except Exception:  # noqa: BLE001
        return False


class UltralyticsVisionEngine:
    name = "ultralytics"

    def __init__(
        self,
        *,
        device: str = "cpu",
        default_model: str = "yolov8n",
        models_dir: str = "models",
        confidence: float = 0.5,
        nms_threshold: float = 0.45,
        imgsz: int = 640,
        triton_url: str = "",
        allow_cpu_fallback: bool = True,
    ) -> None:
        self.device = device or "cpu"
        self.default_model = default_model or "yolov8n"
        self.models_dir = models_dir
        self._confidence = float(confidence)
        self._nms_threshold = float(nms_threshold)
        self._imgsz = int(imgsz)
        self._allow_cpu_fallback = bool(allow_cpu_fallback)
        self._model = None
        self._loaded_path: str | None = None
        self._loaded = False
        self._triton = TritonVisionClient(url=triton_url)

    @property
    def loaded(self) -> bool:
        return self._loaded

    @property
    def model_id(self) -> str:
        if self._loaded_path:
            return Path(self._loaded_path).stem
        return self.default_model

    def _resolve_device(self) -> str:
        device = (self.device or "cpu").strip() or "cpu"
        if not device.lower().startswith("cuda"):
            return device
        if _cuda_available():
            return device
        if not self._allow_cpu_fallback:
            raise RuntimeError(
                "VISION_DEVICE is cuda but torch.cuda is unavailable "
                "(VISION_ALLOW_CPU_FALLBACK=false)"
            )
        logger.warning("CUDA unavailable for Ultralytics; falling back to cpu")
        self.device = "cpu"
        return "cpu"

    def load(self, model_id: str | None = None) -> None:
        from ultralytics import YOLO

        mid = (model_id or self.default_model).strip() or self.default_model
        path = resolve_model_path(self.models_dir, mid, extensions=(".pt", ".onnx", ".engine"))
        # Ultralytics can download known names (yolov8n.pt) when file missing
        load_arg = str(path) if path.is_file() else (mid if mid.endswith(".pt") else f"{mid}.pt")
        device = self._resolve_device()
        logger.info("Loading Ultralytics YOLO from %s on %s", load_arg, device)
        self._model = YOLO(load_arg)
        try:
            self._model.to(device)
            self.device = device
        except Exception as exc:  # noqa: BLE001
            if device.lower().startswith("cuda") and not self._allow_cpu_fallback:
                self._loaded = False
                raise RuntimeError(f"YOLO .to({device}) failed: {exc}") from exc
            logger.warning("YOLO .to(%s) failed (%s) — falling back to cpu", device, exc)
            self.device = "cpu"
            try:
                self._model.to("cpu")
            except Exception:  # noqa: BLE001
                pass
        self._loaded_path = str(path) if path.is_file() else load_arg
        self._loaded = True

    def list_models(self) -> list[dict[str, Any]]:
        root = Path(self.models_dir)
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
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
            path = resolve_model_path(self.models_dir, self.default_model)
            meta = load_model_meta(self.models_dir, self.default_model) or {}
            found.insert(
                0,
                {
                    "id": self.default_model,
                    "engine": self.name,
                    "path": str(path),
                    "available": path.is_file(),
                    "default": True,
                    "classList": meta.get("classList"),
                    "version": meta.get("version"),
                    "metrics": meta.get("metrics"),
                    "fromRegistry": bool(meta),
                },
            )
        return found

    def _ensure(self, model_id: str | None) -> None:
        mid = (model_id or self.default_model).strip() or self.default_model
        want = resolve_model_path(self.models_dir, mid, extensions=(".pt", ".onnx", ".engine"))
        if self._model is None or (
            self._loaded_path
            and Path(self._loaded_path).stem != mid
            and Path(self._loaded_path).name != want.name
        ):
            self.load(mid)

    def _boxes_from_results(self, results: Any) -> list[dict[str, Any]]:
        detections: list[dict[str, Any]] = []
        for result in results:
            boxes = result.boxes
            if boxes is None:
                continue
            for i in range(len(boxes)):
                xyxy = boxes.xyxy[i].cpu().numpy()
                conf = float(boxes.conf[i].cpu().numpy())
                cls = int(boxes.cls[i].cpu().numpy())
                label = result.names.get(cls, str(cls))
                detections.append(
                    {
                        "bbox": [float(xyxy[0]), float(xyxy[1]), float(xyxy[2]), float(xyxy[3])],
                        "confidence": conf,
                        "label": str(label),
                        "classId": cls,
                    }
                )
        return detections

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
        frame = _decode_bgr(image_bytes)
        h, w = frame.shape[:2]
        mid = (model_id or self.default_model).strip() or self.default_model

        triton = self._triton.predict_yolo(
            [frame],
            confidence=confidence,
            iou=iou,
        )
        if triton is not None:
            dets = _filter_dets(triton[0] if triton else [], classes)
            return {"width": int(w), "height": int(h), "modelId": mid, "detections": dets}

        self._ensure(mid)
        assert self._model is not None
        conf = self._confidence if confidence is None else float(confidence)
        nms = self._nms_threshold if iou is None else float(iou)
        size = self._imgsz if imgsz is None else int(imgsz)
        results = self._model.predict(frame, conf=conf, iou=nms, imgsz=size, verbose=False)
        dets = _filter_dets(self._boxes_from_results(results), classes)
        meta = load_model_meta(self.models_dir, mid) or {}
        return {
            "width": int(w),
            "height": int(h),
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
        if not images:
            return {"modelId": mid, "results": []}
        frames = [_decode_bgr(b) for b in images]

        triton = self._triton.predict_yolo(frames, confidence=confidence, iou=iou)
        if triton is not None:
            results = []
            for frame, dets in zip(frames, triton, strict=True):
                h, w = frame.shape[:2]
                results.append(
                    {
                        "width": int(w),
                        "height": int(h),
                        "modelId": mid,
                        "detections": _filter_dets(dets, classes),
                    }
                )
            return {"modelId": mid, "results": results}

        self._ensure(mid)
        assert self._model is not None
        conf = self._confidence if confidence is None else float(confidence)
        nms = self._nms_threshold if iou is None else float(iou)
        size = self._imgsz if imgsz is None else int(imgsz)
        raw_results = self._model.predict(frames, conf=conf, iou=nms, imgsz=size, verbose=False)
        out = []
        for frame, result in zip(frames, raw_results, strict=True):
            h, w = frame.shape[:2]
            dets = _filter_dets(self._boxes_from_results([result]), classes)
            out.append({"width": int(w), "height": int(h), "modelId": mid, "detections": dets})
        return {"modelId": mid, "results": out}
