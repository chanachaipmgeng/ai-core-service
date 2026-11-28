"""Passive anti-spoof + multi-frame liveness (heuristic; optional PAD path later)."""

from __future__ import annotations

from typing import Any, Optional, Union

import cv2
import numpy as np

from app.core.settings import get_settings


def check_passive_antispoof_bgr(
    image: np.ndarray,
    bbox: Optional[Union[np.ndarray, list]] = None,
) -> tuple[bool, str, dict[str, float]]:
    settings = get_settings()
    scores: dict[str, float] = {}
    if image is None or not hasattr(image, "shape") or image.ndim != 3:
        return False, "Invalid image frame for anti-spoofing check.", scores

    h, w = image.shape[:2]
    if bbox is not None and len(bbox) >= 4:
        x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
        left = max(0, int(x1))
        top = max(0, int(y1))
        right = min(w, int(x2))
        bottom = min(h, int(y2))
        crop = image[top:bottom, left:right] if (right > left and bottom > top) else image
    else:
        crop = image

    if crop.size == 0 or crop.shape[0] < 16 or crop.shape[1] < 16:
        return False, "Face region too small for anti-spoofing verification.", scores

    ycrcb = cv2.cvtColor(crop, cv2.COLOR_BGR2YCrCb)
    y_chan = ycrcb[:, :, 0].astype(np.float32)
    cr_chan = ycrcb[:, :, 1].astype(np.float32)
    cb_chan = ycrcb[:, :, 2].astype(np.float32)

    chroma_std = float(0.5 * (np.std(cr_chan) + np.std(cb_chan)))
    scores["chromaStd"] = chroma_std
    min_chroma = settings.face_antispoof_min_chroma_std
    if chroma_std < min_chroma:
        return (
            False,
            f"Anti-spoofing rejected: insufficient skin chrominance variance "
            f"({chroma_std:.2f} < {min_chroma}).",
            scores,
        )

    specular_mask = (y_chan >= 250.0) & (np.abs(cr_chan - 128.0) < 8.0) & (np.abs(cb_chan - 128.0) < 8.0)
    specular_ratio = float(np.mean(specular_mask))
    scores["specularRatio"] = specular_ratio
    max_spec = settings.face_antispoof_max_specular_ratio
    if specular_ratio > max_spec:
        return (
            False,
            f"Anti-spoofing rejected: excessive screen glare ({specular_ratio:.2%}).",
            scores,
        )

    return True, "Passive anti-spoofing passed.", scores


def bbox_center(bbox: np.ndarray) -> tuple[float, float]:
    return (
        float((bbox[0] + bbox[2]) / 2.0),
        float((bbox[1] + bbox[3]) / 2.0),
    )


def check_multi_frame_motion(
    bboxes: list[np.ndarray],
    *,
    min_motion_px: float = 3.0,
) -> tuple[bool, str, dict[str, Any]]:
    scores: dict[str, Any] = {"frameCount": len(bboxes)}
    if len(bboxes) < 2:
        scores["motion"] = False
        return True, "Single-frame liveness (passive only).", scores

    centers = [bbox_center(np.asarray(b, dtype=np.float32)) for b in bboxes]
    dists = []
    for i in range(1, len(centers)):
        dx = centers[i][0] - centers[i - 1][0]
        dy = centers[i][1] - centers[i - 1][1]
        dists.append(float((dx * dx + dy * dy) ** 0.5))
    max_motion = max(dists) if dists else 0.0
    scores["maxMotionPx"] = max_motion
    scores["motion"] = max_motion >= min_motion_px
    if max_motion < min_motion_px:
        return False, f"Multi-frame liveness failed: motion {max_motion:.1f}px < {min_motion_px}.", scores
    return True, "Multi-frame motion passed.", scores
