"""Triton face-embed client seam — stub only for Phase 2 scaffold.

Production Triton wiring (SCRFD local detect + remote recognition) can replace
``predict_face_embeddings`` later without changing HTTP contracts.
"""

from __future__ import annotations

from typing import Any, Optional

import numpy as np


class TritonFaceClient:
    """Placeholder for IVAP-style ``predict_face_embeddings_sync``."""

    def __init__(self, url: str = "", model_name: str = "insightface") -> None:
        self.url = (url or "").strip()
        self.model_name = model_name

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def predict_face_embeddings(self, crops_bgr: list[np.ndarray]) -> Optional[np.ndarray]:
        """Return (N, 512) float32 or None when Triton is unavailable."""
        _ = crops_bgr
        if not self.enabled:
            return None
        # Not implemented in scaffold — callers fall back to local InsightFace.
        return None

    def health(self) -> dict[str, Any]:
        return {"enabled": self.enabled, "url": self.url, "model": self.model_name}
