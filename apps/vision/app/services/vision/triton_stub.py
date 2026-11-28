"""Triton YOLO client seam — stub only for Phase 2B scaffold.

IVAP-style ``predict_yolo`` can replace this later without changing HTTP contracts.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np


class TritonVisionClient:
    """Placeholder for remote YOLO inference."""

    def __init__(self, url: str = "", model_name: str = "yolov8") -> None:
        self.url = (url or "").strip()
        self.model_name = model_name

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def predict_yolo(
        self,
        frames_bgr: list[np.ndarray],
        *,
        confidence: float | None = None,
        iou: float | None = None,
    ) -> Optional[list[list[dict[str, Any]]]]:
        _ = frames_bgr, confidence, iou
        if not self.enabled:
            return None
        # Not implemented in scaffold — callers fall back to local engine.
        return None

    def health(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "url": self.url, "model": self.model_name}
