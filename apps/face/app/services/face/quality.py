"""Image + enrollment quality gates (ported from Sentinel, settings-local)."""

from __future__ import annotations

from typing import Any, Optional, Union

import cv2
import numpy as np

from app.core.settings import get_settings


def _face_region(gray: np.ndarray, bbox: Union[np.ndarray, list]) -> np.ndarray:
    h, w = gray.shape[:2]
    x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    bw = max(1.0, x2 - x1)
    bh = max(1.0, y2 - y1)
    pad_x = bw * 0.15
    pad_y = bh * 0.15
    left = max(0, int(x1 - pad_x))
    top = max(0, int(y1 - pad_y))
    right = min(w, int(x2 + pad_x))
    bottom = min(h, int(y2 + pad_y))
    return gray[top:bottom, left:right]


def check_image_quality_bgr(
    image: np.ndarray,
    bbox: Optional[Union[np.ndarray, list]] = None,
    *,
    blur_threshold: Optional[float] = None,
) -> tuple[bool, str, dict[str, float]]:
    settings = get_settings()
    scores: dict[str, float] = {}
    if image is None or not hasattr(image, "shape"):
        return False, "Could not read the image file.", scores

    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    region = _face_region(gray, bbox) if bbox is not None else gray
    if region.size == 0:
        return False, "Face region is empty.", scores

    brightness = float(region.mean())
    scores["brightness"] = brightness
    if not (settings.image_brightness_min <= brightness <= settings.image_brightness_max):
        return (
            False,
            f"Image brightness ({brightness:.2f}) is outside the acceptable range "
            f"({settings.image_brightness_min}-{settings.image_brightness_max}).",
            scores,
        )

    blur_limit = settings.image_blur_threshold if blur_threshold is None else float(blur_threshold)
    blur_value = float(cv2.Laplacian(region, cv2.CV_64F).var())
    scores["blur"] = blur_value
    if blur_limit > 0 and blur_value < blur_limit:
        return (
            False,
            f"Image is too blurry (Blur value: {blur_value:.2f}, Threshold: {blur_limit}).",
            scores,
        )
    return True, "Image quality is good.", scores


def _face_size_ratio(image: np.ndarray, bbox: Union[np.ndarray, list]) -> float:
    h, w = image.shape[:2]
    if h <= 0 or w <= 0:
        return 0.0
    x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
    area = max(0.0, x2 - x1) * max(0.0, y2 - y1)
    return float(area / float(h * w))


def _pose_from_kps(kps: Optional[np.ndarray]) -> tuple[Optional[float], Optional[float], Optional[float]]:
    if kps is None:
        return None, None, None
    arr = np.asarray(kps, dtype=np.float32)
    if arr.ndim != 2 or arr.shape[0] < 5:
        return None, None, None
    left_eye, right_eye, nose, left_mouth, right_mouth = arr[0], arr[1], arr[2], arr[3], arr[4]
    eye_mid = (left_eye + right_eye) * 0.5
    mouth_mid = (left_mouth + right_mouth) * 0.5
    eye_dist = float(np.linalg.norm(right_eye - left_eye)) + 1e-6
    face_v_span = float(max(1.0, abs(mouth_mid[1] - eye_mid[1])))
    yaw = float(np.degrees(np.arctan2(nose[0] - eye_mid[0], eye_dist)))
    vert_mid_y = (eye_mid[1] + mouth_mid[1]) * 0.5
    pitch = float(np.degrees(np.arctan2(nose[1] - vert_mid_y, face_v_span)))
    roll = float(np.degrees(np.arctan2(right_eye[1] - left_eye[1], right_eye[0] - left_eye[0])))
    return yaw, pitch, roll


def check_enrollment_quality_bgr(
    image: np.ndarray,
    bbox: Optional[Union[np.ndarray, list]] = None,
    kps: Optional[np.ndarray] = None,
    *,
    angle: Optional[str] = None,
) -> tuple[bool, str, dict[str, Any]]:
    settings = get_settings()
    scores: dict[str, Any] = {}
    if image is None or not hasattr(image, "shape") or image.ndim != 3:
        return False, "Invalid image for enrollment quality check.", scores

    ok, msg, base = check_image_quality_bgr(image, bbox)
    scores.update(base)
    scores["baseQuality"] = msg
    if not ok:
        return False, msg, scores

    if bbox is None or len(bbox) < 4:
        return False, "Face bounding box required for enrollment quality gate.", scores

    ratio = _face_size_ratio(image, bbox)
    scores["faceRatio"] = ratio
    if ratio < settings.enroll_min_face_ratio:
        return (
            False,
            f"Face too small for enrollment (ratio={ratio:.3f} < {settings.enroll_min_face_ratio}).",
            scores,
        )

    angle_norm = (angle or "FRONT").strip().upper()
    scores["angle"] = angle_norm
    max_yaw = settings.enroll_max_yaw_deg
    if angle_norm in ("LEFT", "RIGHT"):
        max_yaw = max(max_yaw, 55.0)
    max_pitch = 40.0 if angle_norm in ("UP", "DOWN") else 25.0
    max_roll = settings.enroll_max_roll_deg
    yaw, pitch, roll = _pose_from_kps(kps)
    if yaw is not None:
        scores["yawDeg"] = yaw
    if pitch is not None:
        scores["pitchDeg"] = pitch
    if roll is not None:
        scores["rollDeg"] = roll
    if yaw is not None and abs(yaw) > max_yaw:
        return False, f"Face pose too angled (|yaw|={abs(yaw):.1f}° > {max_yaw}°).", scores
    if pitch is not None and abs(pitch) > max_pitch:
        return False, f"Face pose too pitched (|pitch|={abs(pitch):.1f}° > {max_pitch}°).", scores
    if roll is not None and abs(roll) > max_roll:
        return False, f"Face pose too rolled (|roll|={abs(roll):.1f}° > {max_roll}°).", scores

    return True, "Enrollment quality passed.", scores
