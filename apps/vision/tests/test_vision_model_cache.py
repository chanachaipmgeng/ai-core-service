"""Several models stay loaded, so a cascade does not reload weights on every switch."""

from __future__ import annotations

import sys
import types

import pytest

from app.services.vision.model_cache import LoadedModelCache


class _Loads:
    def __init__(self) -> None:
        self.names: list[str] = []


def _get(cache: LoadedModelCache, loads: _Loads, key: str) -> str:
    def prepare() -> str:
        loads.names.append(key)
        return key

    return cache.get(key, prepare=prepare, place=lambda m: m)


def test_alternating_models_load_once_each():
    cache, loads = LoadedModelCache(2), _Loads()
    for _ in range(5):
        assert _get(cache, loads, "person") == "person"
        assert _get(cache, loads, "ppe") == "ppe"
    assert loads.names == ["person", "ppe"]


def test_least_recently_used_is_evicted():
    evictions: list[int] = []
    cache, loads = LoadedModelCache(2, on_evict=lambda: evictions.append(1)), _Loads()
    for key in ("person", "ppe", "person", "fire"):
        _get(cache, loads, key)
    assert cache.keys() == ["person", "fire"]
    assert evictions == [1]


def test_model_that_fails_to_load_evicts_nothing():
    cache, loads = LoadedModelCache(1), _Loads()
    _get(cache, loads, "person")

    def missing() -> str:
        raise FileNotFoundError("nope")

    with pytest.raises(FileNotFoundError):
        cache.get("typo", prepare=missing, place=lambda m: m)
    assert cache.keys() == ["person"]


@pytest.fixture()
def fake_yolo(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Stand in for Ultralytics, which CI does not install. Records each weight load."""
    loaded: list[str] = []

    class _Yolo:
        def __init__(self, path: str) -> None:
            if "typo" in path:
                raise FileNotFoundError(path)
            loaded.append(path)

        def to(self, _device: str) -> None:
            pass

        def predict(self, frame, **_kw):
            return [types.SimpleNamespace(boxes=None)] * (len(frame) if isinstance(frame, list) else 1)

    monkeypatch.setitem(sys.modules, "ultralytics", types.SimpleNamespace(YOLO=_Yolo))
    return loaded


def _png() -> bytes:
    import cv2
    import numpy as np

    return cv2.imencode(".png", np.zeros((8, 8, 3), dtype=np.uint8))[1].tobytes()


def test_ultralytics_engine_alternates_without_reloading(fake_yolo, tmp_path):
    from app.services.vision.ultralytics_engine import UltralyticsVisionEngine

    for name in ("person", "ppe"):
        (tmp_path / f"{name}.pt").write_bytes(b"x")
    engine = UltralyticsVisionEngine(default_model="person", models_dir=str(tmp_path))
    assert engine.loaded is False
    engine.load()
    for _ in range(3):
        engine.detect(_png(), model_id="person")
        # The file name and the bare id are the same model.
        engine.detect_batch([_png(), _png()], model_id="ppe.pt")
        engine.detect(_png(), model_id="ppe")
    assert fake_yolo == [str(tmp_path / "person.pt"), str(tmp_path / "ppe.pt")]
    assert engine.model_id == "person"

    with pytest.raises(FileNotFoundError):
        engine.detect(_png(), model_id="typo")
    assert engine.loaded is True


def test_onnx_engine_alternates_without_reloading(monkeypatch, tmp_path):
    import numpy as np

    from app.services.vision.onnx_engine import OnnxVisionEngine

    opened: list[str] = []

    class _Session:
        def __init__(self, path, **_kw) -> None:
            opened.append(path)

        def get_providers(self):
            return ["CPUExecutionProvider"]

        def get_inputs(self):
            return [types.SimpleNamespace(name="images")]

        def run(self, _outputs, feed):
            assert "images" in feed
            return [np.zeros((1, 84, 10), dtype=np.float32)]

    monkeypatch.setitem(
        sys.modules,
        "onnxruntime",
        types.SimpleNamespace(
            get_available_providers=lambda: ["CPUExecutionProvider"],
            SessionOptions=types.SimpleNamespace,
            GraphOptimizationLevel=types.SimpleNamespace(ORT_ENABLE_ALL=99),
            InferenceSession=_Session,
        ),
    )
    for name in ("person", "ppe"):
        (tmp_path / f"{name}.onnx").write_bytes(b"x")
    engine = OnnxVisionEngine(default_model="person", models_dir=str(tmp_path))
    for _ in range(3):
        assert engine.detect(_png(), model_id="person")["detections"] == []
        engine.detect(_png(), model_id="ppe")
    assert opened == [str(tmp_path / "person.onnx"), str(tmp_path / "ppe.onnx")]
    with pytest.raises(FileNotFoundError):
        engine.detect(_png(), model_id="missing")
