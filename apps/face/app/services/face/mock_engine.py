"""Deterministic face engine for CI — no InsightFace / CUDA / weights."""

from __future__ import annotations

import base64
import hashlib
import math
from typing import Any

import numpy as np

from app.schemas.face import EMBED_DIM


def _decode_bytes(image_bytes: bytes) -> tuple[int, int]:
    """Infer a synthetic frame size from payload length (no OpenCV required)."""
    n = max(1, len(image_bytes))
    # Stable pseudo dimensions from size hash
    h = int(hashlib.sha256(image_bytes[:64] or b"x").hexdigest()[:4], 16)
    width = 320 + (h % 320)
    height = 240 + ((h >> 4) % 240)
    # Prefer real JPEG/PNG size markers when present (optional soft parse)
    if image_bytes[:2] == b"\xff\xd8":
        # JPEG — leave synthetic dims
        pass
    _ = n
    return width, height


def _unit_vector(seed: bytes) -> list[float]:
    digest = hashlib.sha256(seed).digest()
    # Expand to 512 ints via repeated hashing, map to stable floats (no NaN/Inf)
    raw = bytearray()
    block = digest
    while len(raw) < EMBED_DIM * 4:
        block = hashlib.sha256(block).digest()
        raw.extend(block)
    ints = np.frombuffer(bytes(raw[: EMBED_DIM * 4]), dtype=np.uint32).astype(np.float64)
    arr = np.sin(ints * (2.0 * math.pi / 2**32))
    norm = float(np.linalg.norm(arr)) or 1.0
    return (arr / norm).tolist()


class MockFaceEngine:
    model_version = "buffalo_l"
    name = "mock"

    def __init__(self, device: str = "cpu") -> None:
        self.device = device or "cpu"
        self._loaded = True

    @property
    def loaded(self) -> bool:
        return self._loaded

    def load(self) -> None:
        self._loaded = True

    def detect(self, image_bytes: bytes, *, det_size: int | None = None) -> dict[str, Any]:
        width, height = _decode_bytes(image_bytes)
        # One centered synthetic face
        fw = width * 0.35
        fh = height * 0.45
        x = (width - fw) / 2.0
        y = (height - fh) / 2.0
        _ = det_size
        return {
            "width": width,
            "height": height,
            "faces": [
                {
                    "x": float(x),
                    "y": float(y),
                    "width": float(fw),
                    "height": float(fh),
                    "score": 0.99,
                }
            ],
        }

    def embed(
        self,
        image_bytes: bytes,
        *,
        max_faces: int = 1,
        pre_cropped: bool = False,
        bbox: list[float] | None = None,
    ) -> dict[str, Any]:
        det = self.detect(image_bytes)
        faces_out: list[dict[str, Any]] = []
        limit = max(1, int(max_faces))
        for i, face in enumerate(det["faces"][:limit]):
            seed = image_bytes[:128] + str(i).encode() + (str(bbox).encode() if bbox else b"")
            if pre_cropped:
                seed += b"|crop"
            emb = _unit_vector(seed)
            assert len(emb) == EMBED_DIM
            faces_out.append({"bbox": face, "embedding": emb, "score": face["score"]})
        if not faces_out and bbox is not None:
            # Still produce one vector when caller forced a crop bbox
            x1, y1, x2, y2 = bbox
            faces_out.append(
                {
                    "bbox": {
                        "x": float(x1),
                        "y": float(y1),
                        "width": float(max(0.0, x2 - x1)),
                        "height": float(max(0.0, y2 - y1)),
                        "score": 1.0,
                    },
                    "embedding": _unit_vector(image_bytes[:128] + b"|bbox"),
                    "score": 1.0,
                }
            )
        return {"modelVersion": self.model_version, "faces": faces_out}

    def quality(self, image_bytes: bytes, *, angle: str | None = None) -> dict[str, Any]:
        det = self.detect(image_bytes)
        face = det["faces"][0] if det["faces"] else None
        scores: dict[str, Any] = {
            "brightness": 128.0,
            "blur": 120.0,
            "faceRatio": 0.15,
            "angle": (angle or "FRONT").upper(),
        }
        if face is None:
            return {"ok": False, "reason": "No face detected.", "scores": scores}
        scores["faceRatio"] = (face["width"] * face["height"]) / float(
            max(1, det["width"] * det["height"])
        )
        return {"ok": True, "reason": "Mock quality passed.", "scores": scores}

    def liveness(self, frames: list[bytes]) -> dict[str, Any]:
        if not frames:
            return {"passed": False, "reason": "No frames provided.", "scores": {}}
        scores: dict[str, Any] = {"frameCount": len(frames), "passive": True}
        # Multi-frame: require non-identical payloads when >1 frame (cheap motion proxy)
        if len(frames) >= 2:
            same = all(frames[i] == frames[0] for i in range(1, len(frames)))
            scores["motion"] = not same
            if same:
                return {
                    "passed": False,
                    "reason": "Multi-frame liveness failed: identical frames.",
                    "scores": scores,
                }
        return {"passed": True, "reason": "Mock liveness passed.", "scores": scores}


def decode_base64_image(data: str) -> bytes:
    raw = data.strip()
    if "," in raw and raw.lower().startswith("data:"):
        raw = raw.split(",", 1)[1]
    return base64.b64decode(raw)


def cosine_distance(a: list[float], b: list[float]) -> float:
    """1 - cosine similarity. Engine embeddings are unit length already; normalizing here keeps a
    caller's raw vector from producing a distance outside [0, 2] (or inf / NaN, which JSON sends
    as null)."""
    va = np.asarray(a, dtype=np.float64)
    vb = np.asarray(b, dtype=np.float64)
    if not (np.all(np.isfinite(va)) and np.all(np.isfinite(vb))):
        raise ValueError("embeddings must contain only finite numbers")
    # Scale before the norm so values near the float limit do not overflow.
    va = va / (np.max(np.abs(va)) or 1.0)
    vb = vb / (np.max(np.abs(vb)) or 1.0)
    na, nb = float(np.linalg.norm(va)), float(np.linalg.norm(vb))
    if na == 0.0 or nb == 0.0:
        raise ValueError("embeddings must not be all zeros")
    cosine = float(np.dot(va / na, vb / nb))
    return float(1.0 - min(1.0, max(-1.0, cosine)))


def compare_embeddings(
    a: list[float],
    b: list[float],
    *,
    threshold: float = 0.4,
) -> dict[str, Any]:
    if len(a) != EMBED_DIM or len(b) != EMBED_DIM:
        raise ValueError(f"embeddings must be length {EMBED_DIM}")
    distance = cosine_distance(a, b)
    similarity = 1.0 - distance
    return {
        "match": distance < float(threshold),
        "distance": distance,
        "similarity": similarity,
        "threshold": float(threshold),
    }


# Silence unused import warning for math in some linters
_ = math
