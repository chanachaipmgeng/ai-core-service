"""Dynamic batching: concurrent single-frame detects with the same key share one forward."""

from __future__ import annotations

import asyncio
import base64

import pytest

from app.services.vision import queue


@pytest.fixture(autouse=True)
def _reset_queue():
    queue.reset_vision_queue_for_tests()
    yield
    queue.reset_vision_queue_for_tests()


class _Recorder:
    def __init__(self) -> None:
        self.calls: list[list[bytes]] = []

    def __call__(self, images: list[bytes]) -> list[dict]:
        self.calls.append(list(images))
        return [{"image": img.decode()} for img in images]


async def _start(max_batch: int, window_ms: float = 50.0, workers: int = 1) -> None:
    await queue.start_vision_gpu_workers(
        workers=workers, queue_size=64, max_batch=max_batch, batch_window_ms=window_ms
    )


async def test_concurrent_same_key_frames_share_one_forward():
    await _start(max_batch=8)
    rec = _Recorder()
    try:
        results = await asyncio.gather(
            *(queue.run_vision_detect_batched(f"img{i}".encode(), key=("m",), batch_fn=rec) for i in range(4))
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert [r["image"] for r in results] == ["img0", "img1", "img2", "img3"]
    assert len(rec.calls) == 1
    assert len(rec.calls[0]) == 4
    stats = queue.queue_stats()
    assert stats["batches"] == 1
    assert stats["batchedFrames"] == 4


async def test_batch_never_exceeds_max_batch():
    await _start(max_batch=3)
    rec = _Recorder()
    try:
        results = await asyncio.gather(
            *(queue.run_vision_detect_batched(f"img{i}".encode(), key=("m",), batch_fn=rec) for i in range(7))
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert [r["image"] for r in results] == [f"img{i}" for i in range(7)]
    assert all(len(c) <= 3 for c in rec.calls)
    assert sum(len(c) for c in rec.calls) == 7


async def test_different_keys_are_not_merged():
    await _start(max_batch=8)
    rec = _Recorder()
    try:
        results = await asyncio.gather(
            queue.run_vision_detect_batched(b"a", key=("yolov8n", 0.5), batch_fn=rec),
            queue.run_vision_detect_batched(b"b", key=("other", 0.5), batch_fn=rec),
            queue.run_vision_detect_batched(b"c", key=("yolov8n", 0.5), batch_fn=rec),
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert [r["image"] for r in results] == ["a", "b", "c"]
    assert sorted(len(c) for c in rec.calls) == [1, 2]
    for call in rec.calls:
        assert call in ([b"a", b"c"], [b"b"])


async def test_max_batch_one_runs_each_frame_alone():
    await _start(max_batch=1)
    rec = _Recorder()
    try:
        await asyncio.gather(
            *(queue.run_vision_detect_batched(f"img{i}".encode(), key=("m",), batch_fn=rec) for i in range(3))
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert [len(c) for c in rec.calls] == [1, 1, 1]


async def test_batch_error_reaches_every_waiter():
    await _start(max_batch=4)

    def boom(images: list[bytes]) -> list[dict]:
        raise RuntimeError("cuda oom")

    try:
        results = await asyncio.gather(
            *(queue.run_vision_detect_batched(b"x", key=("m",), batch_fn=boom) for _ in range(3)),
            return_exceptions=True,
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert all(isinstance(r, RuntimeError) and "cuda oom" in str(r) for r in results)


async def test_wrong_result_count_is_an_error_not_a_misroute():
    await _start(max_batch=4)

    def short(images: list[bytes]) -> list[dict]:
        return [{"image": "only-one"}]

    try:
        results = await asyncio.gather(
            *(queue.run_vision_detect_batched(b"x", key=("m",), batch_fn=short) for _ in range(2)),
            return_exceptions=True,
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert all(isinstance(r, RuntimeError) for r in results)


async def test_batched_and_plain_jobs_share_the_queue():
    await _start(max_batch=4)
    rec = _Recorder()
    try:
        plain, batched = await asyncio.gather(
            queue.run_on_vision_gpu(lambda: "plain"),
            queue.run_vision_detect_batched(b"img", key=("m",), batch_fn=rec),
        )
    finally:
        await queue.stop_vision_gpu_workers()
    assert plain == "plain"
    assert batched == {"image": "img"}


async def test_without_started_workers_runs_inline():
    rec = _Recorder()
    result = await queue.run_vision_detect_batched(b"solo", key=("m",), batch_fn=rec)
    assert result == {"image": "solo"}
    assert rec.calls == [[b"solo"]]


def test_detect_route_uses_batching_when_enabled(monkeypatch, auth_headers):
    monkeypatch.setenv("VISION_MAX_BATCH", "4")
    monkeypatch.setenv("VISION_BATCH_WINDOW_MS", "1")
    from fastapi.testclient import TestClient

    from app.core.settings import get_settings
    from app.services.vision.service import reset_engine_cache

    get_settings.cache_clear()
    reset_engine_cache()
    from app.main import app

    png = base64.b64decode(
        "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg=="
    )
    try:
        with TestClient(app) as c:
            r = c.post("/v1/vision/detect", headers=auth_headers, files={"file": ("a.png", png, "image/png")})
            assert r.status_code == 200, r.text
            assert r.json()["modelId"] == "yolov8n"
            assert queue.queue_stats()["maxBatch"] == 4
            assert queue.queue_stats()["batchedFrames"] == 1
    finally:
        get_settings.cache_clear()
        reset_engine_cache()
