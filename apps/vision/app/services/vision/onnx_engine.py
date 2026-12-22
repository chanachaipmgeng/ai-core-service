"""ONNX Runtime YOLO detect — shaped after Sentinel ``people_yolo`` (all-class capable)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Optional

import numpy as np

from app.services.vision.mock_engine import _filter_dets
from app.services.vision.model_cache import LoadedModelCache
from app.services.vision.path_utils import resolve_model_path

logger = logging.getLogger(__name__)

# COCO-80 names (Ultralytics default) — used when ONNX export has no embedded names
_COCO80 = (
    "person", "bicycle", "car", "motorcycle", "airplane", "bus", "train", "truck", "boat",
    "traffic light", "fire hydrant", "stop sign", "parking meter", "bench", "bird", "cat",
    "dog", "horse", "sheep", "cow", "elephant", "bear", "zebra", "giraffe", "backpack",
    "umbrella", "handbag", "tie", "suitcase", "frisbee", "skis", "snowboard", "sports ball",
    "kite", "baseball bat", "baseball glove", "skateboard", "surfboard", "tennis racket",
    "bottle", "wine glass", "cup", "fork", "knife", "spoon", "bowl", "banana", "apple",
    "sandwich", "orange", "broccoli", "carrot", "hot dog", "pizza", "donut", "cake",
    "chair", "couch", "potted plant", "bed", "dining table", "toilet", "tv", "laptop",
    "mouse", "remote", "keyboard", "cell phone", "microwave", "oven", "toaster", "sink",
    "refrigerator", "book", "clock", "vase", "scissors", "teddy bear", "hair drier",
    "toothbrush",
)


def _decode_bgr(image_bytes: bytes) -> np.ndarray:
    import cv2

    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    frame = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("Could not decode image bytes")
    return frame


def _letterbox(
    img: np.ndarray, new_shape: int
) -> tuple[np.ndarray, float, tuple[float, float]]:
    import cv2

    h, w = img.shape[:2]
    r = min(new_shape / h, new_shape / w)
    nh, nw = int(round(h * r)), int(round(w * r))
    resized = cv2.resize(img, (nw, nh), interpolation=cv2.INTER_LINEAR)
    canvas = np.full((new_shape, new_shape, 3), 114, dtype=np.uint8)
    dw = (new_shape - nw) / 2.0
    dh = (new_shape - nh) / 2.0
    top, left = int(round(dh - 0.1)), int(round(dw - 0.1))
    canvas[top : top + nh, left : left + nw] = resized
    return canvas, r, (dw, dh)


def _nms(boxes: np.ndarray, scores: np.ndarray, iou_thr: float) -> list[int]:
    if boxes.size == 0:
        return []
    x1, y1, x2, y2 = boxes[:, 0], boxes[:, 1], boxes[:, 2], boxes[:, 3]
    areas = (x2 - x1).clip(min=0) * (y2 - y1).clip(min=0)
    order = scores.argsort()[::-1]
    keep: list[int] = []
    while order.size > 0:
        i = int(order[0])
        keep.append(i)
        if order.size == 1:
            break
        xx1 = np.maximum(x1[i], x1[order[1:]])
        yy1 = np.maximum(y1[i], y1[order[1:]])
        xx2 = np.minimum(x2[i], x2[order[1:]])
        yy2 = np.minimum(y2[i], y2[order[1:]])
        inter = (xx2 - xx1).clip(min=0) * (yy2 - yy1).clip(min=0)
        iou = inter / (areas[i] + areas[order[1:]] - inter + 1e-9)
        order = order[1:][iou <= iou_thr]
    return keep


class OnnxVisionEngine:
    name = "onnx"

    def __init__(
        self,
        *,
        device: str = "cpu",
        default_model: str = "yolov8n",
        models_dir: str = "models",
        confidence: float = 0.5,
        nms_threshold: float = 0.45,
        imgsz: int = 640,
        providers: Optional[list[str]] = None,
        max_loaded_models: int = 3,
    ) -> None:
        self.device = device or "cpu"
        self.default_model = default_model or "yolov8n"
        self.models_dir = models_dir
        self._confidence = float(confidence)
        self._nms_threshold = float(nms_threshold)
        self._imgsz = int(imgsz)
        self._providers = providers or ["CPUExecutionProvider"]
        self._models = LoadedModelCache(max_loaded_models)

    @property
    def loaded(self) -> bool:
        return len(self._models) > 0

    @property
    def model_id(self) -> str:
        """The default model while it is loaded, else the most recently used one."""
        stems = [Path(key).stem for key in self._models.keys()]
        if not stems or Path(self.default_model).stem in stems:
            return self.default_model
        return stems[-1]

    def load(self, model_id: str | None = None) -> None:
        self._get_session(model_id)

    def _get_session(self, model_id: str | None) -> Any:
        mid = (model_id or self.default_model).strip() or self.default_model
        path = resolve_model_path(self.models_dir, mid, extensions=(".onnx",))

        def prepare() -> Path:
            if not path.is_file():
                raise FileNotFoundError(f"missing_model:{path}")
            return path

        return self._models.get(str(path), prepare=prepare, place=self._open_session)

    def _open_session(self, path: Path) -> Any:
        import onnxruntime as ort

        avail = set(ort.get_available_providers())
        wanted = [p for p in self._providers if p in avail] or ["CPUExecutionProvider"]
        opts = ort.SessionOptions()
        opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        sess = ort.InferenceSession(str(path), sess_options=opts, providers=wanted)
        logger.info("ONNX YOLO loaded path=%s providers=%s", path, sess.get_providers())
        return sess

    def list_models(self) -> list[dict[str, Any]]:
        root = Path(self.models_dir)
        found: list[dict[str, Any]] = []
        seen: set[str] = set()
        if root.is_dir():
            for p in sorted(root.glob("*.onnx")):
                seen.add(p.stem)
                found.append(
                    {
                        "id": p.stem,
                        "engine": self.name,
                        "path": str(p),
                        "available": True,
                        "default": p.stem == self.default_model,
                    }
                )
        if self.default_model not in seen:
            path = resolve_model_path(self.models_dir, self.default_model, extensions=(".onnx",))
            found.insert(
                0,
                {
                    "id": self.default_model,
                    "engine": self.name,
                    "path": str(path),
                    "available": path.is_file(),
                    "default": True,
                },
            )
        return found

    def _predict_frame(
        self,
        session: Any,
        frame: np.ndarray,
        *,
        confidence: float,
        iou: float,
        imgsz: int,
    ) -> list[dict[str, Any]]:
        img, ratio, (dw, dh) = _letterbox(frame, imgsz)
        blob = img[:, :, ::-1].astype(np.float32) / 255.0
        blob = np.transpose(blob, (2, 0, 1))[None, ...]
        outputs = session.run(None, {session.get_inputs()[0].name: blob})
        pred = outputs[0]
        if pred.ndim == 3:
            pred = pred[0]
        if pred.shape[0] < pred.shape[1] and pred.shape[0] <= 84 + 10:
            pred = pred.T
        if pred.shape[1] < 5:
            return []

        boxes_xywh = pred[:, :4]
        class_scores = pred[:, 4:]
        class_ids = class_scores.argmax(axis=1)
        scores = class_scores.max(axis=1)
        mask = scores >= confidence
        boxes_xywh = boxes_xywh[mask]
        scores = scores[mask]
        class_ids = class_ids[mask]
        if boxes_xywh.size == 0:
            return []

        cx, cy, w, h = boxes_xywh[:, 0], boxes_xywh[:, 1], boxes_xywh[:, 2], boxes_xywh[:, 3]
        boxes = np.stack([cx - w / 2, cy - h / 2, cx + w / 2, cy + h / 2], axis=1)
        keep = _nms(boxes, scores, iou)
        boxes, scores, class_ids = boxes[keep], scores[keep], class_ids[keep]

        orig_h, orig_w = frame.shape[:2]
        dets: list[dict[str, Any]] = []
        for box, score, cid in zip(boxes, scores, class_ids, strict=True):
            bx1 = max(0.0, min(float(orig_w - 1), (float(box[0]) - dw) / ratio))
            by1 = max(0.0, min(float(orig_h - 1), (float(box[1]) - dh) / ratio))
            bx2 = max(0.0, min(float(orig_w - 1), (float(box[2]) - dw) / ratio))
            by2 = max(0.0, min(float(orig_h - 1), (float(box[3]) - dh) / ratio))
            if bx2 <= bx1 or by2 <= by1:
                continue
            ci = int(cid)
            label = _COCO80[ci] if 0 <= ci < len(_COCO80) else str(ci)
            dets.append(
                {
                    "bbox": [bx1, by1, bx2, by2],
                    "confidence": float(score),
                    "label": label,
                    "classId": ci,
                }
            )
        return dets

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
        session = self._get_session(mid)
        conf = self._confidence if confidence is None else float(confidence)
        nms = self._nms_threshold if iou is None else float(iou)
        size = self._imgsz if imgsz is None else int(imgsz)
        dets = _filter_dets(self._predict_frame(session, frame, confidence=conf, iou=nms, imgsz=size), classes)
        return {"width": int(w), "height": int(h), "modelId": mid, "detections": dets}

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
