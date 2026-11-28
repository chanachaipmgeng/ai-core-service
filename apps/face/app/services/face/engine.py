"""InsightFace buffalo_l wrapper (ported from Sentinel face_engine + IVAP recognizer)."""

from __future__ import annotations

import logging
import threading
from typing import Any, List, Optional, Tuple

import cv2
import numpy as np

from app.core.settings import get_settings
from app.schemas.face import EMBED_DIM
from app.services.face.liveness import check_multi_frame_motion, check_passive_antispoof_bgr
from app.services.face.quality import check_enrollment_quality_bgr
from app.services.face.triton_stub import TritonFaceClient

logger = logging.getLogger(__name__)

_face_apps: dict[str, Any] = {}
_face_app_lock = threading.Lock()
_thread_device = threading.local()


def set_thread_device(device: str) -> None:
    _thread_device.device = device


def _active_device() -> str:
    pinned = getattr(_thread_device, "device", None)
    if pinned:
        return pinned
    devices = get_settings().device_list()
    return devices[0] if devices else "cpu"


def _cuda_runtime_usable() -> bool:
    try:
        import onnxruntime as ort

        if "CUDAExecutionProvider" not in set(ort.get_available_providers()):
            return False
    except Exception:
        return False
    try:
        import subprocess

        result = subprocess.run(
            ["nvidia-smi", "-L"],
            capture_output=True,
            text=True,
            timeout=8,
        )
        return result.returncode == 0 and "GPU" in (result.stdout or "")
    except Exception:
        return False


def _resolve_providers_and_ctx(device: str) -> Tuple[List[str], int]:
    use_cuda = device.lower().startswith("cuda")
    if use_cuda:
        if not _cuda_runtime_usable():
            logger.warning("FACE_DEVICE is cuda but GPU unusable; falling back to CPU")
            return ["CPUExecutionProvider"], -1
        gpu_id = 0
        if ":" in device:
            gpu_id = int(device.split(":")[1])
        return ["CUDAExecutionProvider", "CPUExecutionProvider"], gpu_id
    return ["CPUExecutionProvider"], -1


def decode_image_bytes(image_bytes: bytes, *, for_detect: bool = False) -> np.ndarray:
    arr = np.frombuffer(image_bytes, dtype=np.uint8)
    image = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Could not decode frame")
    if for_detect:
        height, width = image.shape[:2]
        det = int(get_settings().face_detect_det_size)
        if width > 2 * det:
            scale = (2.0 * det) / float(width)
            image = cv2.resize(
                image,
                (int(round(width * scale)), int(round(height * scale))),
                interpolation=cv2.INTER_AREA,
            )
    return image


class InsightFaceEngine:
    model_version = "buffalo_l"
    name = "insightface"

    def __init__(self, device: str | None = None, triton: TritonFaceClient | None = None) -> None:
        settings = get_settings()
        requested = (device or _active_device() or "cpu").strip()
        self.requested_device = requested
        self.device = requested
        self.model_version = settings.face_model_name or "buffalo_l"
        self._triton = triton or TritonFaceClient()
        self._loaded = False
        self._load_error: str | None = None

    @property
    def loaded(self) -> bool:
        return self._loaded

    @property
    def load_error(self) -> str | None:
        return self._load_error

    def load(self) -> None:
        self._get_app(det_size=get_settings().face_detect_det_size)
        if not self._loaded:
            raise RuntimeError(self._load_error or "InsightFace model failed to load")

    def _insightface_root(self) -> Optional[str]:
        root = (get_settings().face_insightface_root or "").strip()
        return root or None

    def _get_app(self, *, det_size: int):
        from insightface.app import FaceAnalysis

        device = self.device
        size = int(det_size)
        key = f"{device}:{size}"
        cached = _face_apps.get(key)
        if cached is not None:
            self._loaded = True
            return cached
        with _face_app_lock:
            cached = _face_apps.get(key)
            if cached is not None:
                self._loaded = True
                return cached
            providers, ctx_id = _resolve_providers_and_ctx(device)
            # CUDA requested but runtime unusable → either fail hard or soft CPU
            if device.lower().startswith("cuda") and ctx_id < 0:
                if not get_settings().face_allow_cpu_fallback:
                    self._loaded = False
                    self._load_error = (
                        "FACE_DEVICE is cuda but CUDAExecutionProvider / nvidia-smi unavailable"
                    )
                    raise RuntimeError(self._load_error)
                self.device = "cpu"
                device = "cpu"
                key = f"cpu:{size}"
            provider_options: Optional[List[dict]] = None
            if ctx_id >= 0 and providers and providers[0] == "CUDAExecutionProvider":
                provider_options = [{"device_id": ctx_id}, {}]
            kwargs: dict = {"name": self.model_version, "providers": providers}
            root = self._insightface_root()
            if root:
                kwargs["root"] = root
            if provider_options is not None:
                kwargs["provider_options"] = provider_options
            try:
                app = FaceAnalysis(**kwargs)
                app.prepare(ctx_id=ctx_id, det_size=(size, size))
            except Exception as exc:
                if ctx_id < 0:
                    self._loaded = False
                    self._load_error = str(exc)
                    raise
                if not get_settings().face_allow_cpu_fallback:
                    self._loaded = False
                    self._load_error = f"CUDA InsightFace init failed: {exc}"
                    raise RuntimeError(self._load_error) from exc
                logger.warning("CUDA InsightFace init failed (%s); CPU fallback", exc)
                cpu_kwargs: dict = {
                    "name": self.model_version,
                    "providers": ["CPUExecutionProvider"],
                }
                if root:
                    cpu_kwargs["root"] = root
                app = FaceAnalysis(**cpu_kwargs)
                app.prepare(ctx_id=-1, det_size=(size, size))
                self.device = "cpu"
                key = f"cpu:{size}"
            _face_apps[key] = app
            self._loaded = True
            self._load_error = None
            return app

    def detect(self, image_bytes: bytes, *, det_size: int | None = None) -> dict[str, Any]:
        settings = get_settings()
        image = decode_image_bytes(image_bytes, for_detect=True)
        height, width = image.shape[:2]
        size = int(det_size or settings.face_detect_det_size)
        app = self._get_app(det_size=size)
        bboxes, _kpss = app.det_model.detect(image, max_num=0, metric="default")
        faces = []
        if bboxes is not None:
            for box in bboxes:
                x1, y1, x2, y2, score = (float(v) for v in box[:5])
                faces.append(
                    {
                        "x": max(0.0, x1),
                        "y": max(0.0, y1),
                        "width": max(0.0, x2 - x1),
                        "height": max(0.0, y2 - y1),
                        "score": score,
                    }
                )
        return {"width": width, "height": height, "faces": faces}

    def _bbox_dict(self, box: np.ndarray, score: float = 0.0) -> dict[str, float]:
        x1, y1, x2, y2 = (float(v) for v in box[:4])
        return {
            "x": max(0.0, x1),
            "y": max(0.0, y1),
            "width": max(0.0, x2 - x1),
            "height": max(0.0, y2 - y1),
            "score": float(score),
        }

    def _normalize_embedding(self, feat: np.ndarray) -> list[float]:
        vec = np.asarray(feat, dtype=np.float64).reshape(-1)
        if vec.shape[0] != EMBED_DIM:
            raise RuntimeError(f"Unexpected embedding dim {vec.shape[0]} (want {EMBED_DIM})")
        norm = float(np.linalg.norm(vec)) or 1.0
        return (vec / norm).astype(float).tolist()

    def embed(
        self,
        image_bytes: bytes,
        *,
        max_faces: int = 1,
        pre_cropped: bool = False,
        bbox: list[float] | None = None,
    ) -> dict[str, Any]:
        settings = get_settings()
        image = decode_image_bytes(image_bytes, for_detect=False)
        app = self._get_app(det_size=settings.face_embed_det_size)
        faces_out: list[dict[str, Any]] = []
        limit = max(1, int(max_faces))

        if pre_cropped:
            # Synthetic 5-point landmarks for a full-frame crop
            h, w = image.shape[:2]
            kps = np.array(
                [
                    [0.3 * w, 0.35 * h],
                    [0.7 * w, 0.35 * h],
                    [0.5 * w, 0.55 * h],
                    [0.35 * w, 0.75 * h],
                    [0.65 * w, 0.75 * h],
                ],
                dtype=np.float32,
            )
            feat = app.models["recognition"].get_feat([image])
            emb = self._normalize_embedding(feat[0] if len(feat.shape) > 1 else feat)
            faces_out.append(
                {
                    "bbox": {"x": 0.0, "y": 0.0, "width": float(w), "height": float(h), "score": 1.0},
                    "embedding": emb,
                    "score": 1.0,
                }
            )
            _ = kps
            return {"modelVersion": self.model_version, "faces": faces_out}

        faces = app.get(image)
        if not faces:
            return {"modelVersion": self.model_version, "faces": []}

        # Optional bbox filter: keep faces whose center lies inside requested box
        if bbox is not None and len(bbox) == 4:
            x1, y1, x2, y2 = bbox
            filtered = []
            for f in faces:
                cx = float((f.bbox[0] + f.bbox[2]) / 2.0)
                cy = float((f.bbox[1] + f.bbox[3]) / 2.0)
                if x1 <= cx <= x2 and y1 <= cy <= y2:
                    filtered.append(f)
            faces = filtered or faces

        faces = sorted(
            faces,
            key=lambda f: float(f.bbox[2] - f.bbox[0]) * float(f.bbox[3] - f.bbox[1]),
            reverse=True,
        )[:limit]

        # Triton seam: try batch embed of aligned crops; fall back to local normed embedding
        crops = []
        for f in faces:
            # Prefer embedding already on Face object from app.get
            emb = self._normalize_embedding(np.asarray(f.normed_embedding))
            faces_out.append(
                {
                    "bbox": self._bbox_dict(f.bbox, float(getattr(f, "det_score", 0.0) or 0.0)),
                    "embedding": emb,
                    "score": float(getattr(f, "det_score", 0.0) or 0.0),
                }
            )
            _ = crops  # reserved for future Triton crop batching

        if self._triton.enabled:
            # Scaffold: call stub (always None) — keeps the seam wired for later
            _ = self._triton.predict_face_embeddings([])

        return {"modelVersion": self.model_version, "faces": faces_out}

    def quality(self, image_bytes: bytes, *, angle: str | None = None) -> dict[str, Any]:
        settings = get_settings()
        image = decode_image_bytes(image_bytes, for_detect=True)
        app = self._get_app(det_size=settings.face_detect_det_size)
        bboxes, kpss = app.det_model.detect(image, max_num=1, metric="default")
        if bboxes is None or len(bboxes) == 0:
            return {"ok": False, "reason": "No face detected.", "scores": {}}
        box = bboxes[0]
        bbox = [float(v) for v in box[:4]]
        kps = kpss[0] if kpss is not None and len(kpss) > 0 else None
        ok, reason, scores = check_enrollment_quality_bgr(image, bbox, kps, angle=angle)
        return {"ok": ok, "reason": reason, "scores": scores}

    def liveness(self, frames: list[bytes]) -> dict[str, Any]:
        settings = get_settings()
        if not frames:
            return {"passed": False, "reason": "No frames provided.", "scores": {}}

        scores: dict[str, Any] = {"frameCount": len(frames)}
        images = [decode_image_bytes(b, for_detect=True) for b in frames]
        app = self._get_app(det_size=settings.face_detect_det_size)

        bboxes: list[np.ndarray] = []
        first_bbox = None
        for image in images:
            dets, _ = app.det_model.detect(image, max_num=1, metric="default")
            if dets is None or len(dets) == 0:
                return {"passed": False, "reason": "No face detected in a frame.", "scores": scores}
            box = np.asarray(dets[0][:4], dtype=np.float32)
            bboxes.append(box)
            if first_bbox is None:
                first_bbox = box

        ok_p, reason_p, score_p = check_passive_antispoof_bgr(images[0], first_bbox)
        scores.update(score_p)
        scores["passive"] = ok_p
        if not ok_p:
            return {"passed": False, "reason": reason_p, "scores": scores}

        ok_m, reason_m, score_m = check_multi_frame_motion(bboxes)
        scores.update(score_m)
        if not ok_m:
            return {"passed": False, "reason": reason_m, "scores": scores}

        return {"passed": True, "reason": reason_m if len(frames) >= 2 else reason_p, "scores": scores}
