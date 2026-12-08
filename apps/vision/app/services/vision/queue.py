"""In-process vision GPU queue: FIFO, with optional dynamic batching.

Plain jobs are opaque callables, one per worker turn. A batched job carries one
frame and a batch key (model and predict parameters). When ``max_batch`` > 1, a
worker that picks up a batched job waits up to ``batch_window_ms`` for more
queued frames with the same key, then runs them as one forward through
``batch_fn``. Frames with a different key are never merged. ``max_batch`` = 1
(the default) keeps one frame per forward.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Hashable, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vision-gpu")
_started = False
_worker_count = 0
_wake: Optional[asyncio.Event] = None
_maxsize = 64
_pending: Deque["_Job"] = deque()
_devices: list[str] = ["cpu"]
_rr_device = 0
_worker_tasks: list[asyncio.Task] = []
_max_batch = 1
_batch_window_s = 0.005
_batches = 0
_batched_frames = 0

BatchFn = Callable[[list[bytes]], list[Any]]


@dataclass
class _Job:
    fn: Optional[Callable[[], Any]] = None
    enqueued_at: float = field(default_factory=time.monotonic)
    future: asyncio.Future[Any] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )
    # Set for a batched frame. Jobs merge only when batch_key is equal.
    batch_key: Optional[Hashable] = None
    image: bytes = b""
    batch_fn: Optional[BatchFn] = None


def _next_device() -> str:
    global _rr_device
    if not _devices:
        return "cpu"
    device = _devices[_rr_device % len(_devices)]
    _rr_device += 1
    return device


async def start_vision_gpu_workers(
    *,
    workers: int = 1,
    queue_size: int = 64,
    devices: Optional[list[str]] = None,
    max_batch: int = 1,
    batch_window_ms: float = 5.0,
) -> None:
    global _started, _worker_count, _devices, _executor, _wake, _maxsize, _worker_tasks
    global _max_batch, _batch_window_s
    if _started:
        return
    _max_batch = max(1, int(max_batch))
    _batch_window_s = max(0.0, float(batch_window_ms)) / 1000.0
    workers = max(1, int(workers))
    _devices = list(devices or ["cpu"])
    if len(_devices) > 1 and workers < len(_devices):
        workers = len(_devices)
    _executor = ThreadPoolExecutor(max_workers=max(workers, 2), thread_name_prefix="vision-gpu")
    _maxsize = max(1, int(queue_size))
    _wake = asyncio.Event()
    _worker_count = workers
    _worker_tasks = [asyncio.create_task(_worker_loop(i)) for i in range(workers)]
    _started = True
    logger.info(
        "vision GPU workers started count=%s devices=%s max_batch=%s window_ms=%s",
        workers,
        _devices,
        _max_batch,
        _batch_window_s * 1000.0,
    )


async def stop_vision_gpu_workers() -> None:
    global _started, _worker_tasks, _wake, _pending
    if not _started:
        return
    _started = False
    if _wake is not None:
        _wake.set()
    for t in _worker_tasks:
        t.cancel()
    await asyncio.gather(*_worker_tasks, return_exceptions=True)
    _worker_tasks = []
    _wake = None
    while _pending:
        job = _pending.popleft()
        if not job.future.done():
            job.future.set_exception(RuntimeError("vision GPU workers stopped"))
    _executor.shutdown(wait=False, cancel_futures=True)


def reset_vision_queue_for_tests() -> None:
    """Hard-reset module globals between TestClient lifecycles (pytest)."""
    global _started, _worker_count, _wake, _maxsize, _pending, _devices, _rr_device, _worker_tasks, _executor
    global _max_batch, _batch_window_s, _batches, _batched_frames
    _started = False
    _max_batch = 1
    _batch_window_s = 0.005
    _batches = 0
    _batched_frames = 0
    _worker_count = 0
    _wake = None
    _maxsize = 64
    _pending = deque()
    _devices = ["cpu"]
    _rr_device = 0
    _worker_tasks = []
    try:
        _executor.shutdown(wait=False, cancel_futures=True)
    except Exception:  # noqa: BLE001
        pass
    _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="vision-gpu")


def queue_stats() -> dict[str, Any]:
    return {
        "started": _started,
        "workers": _worker_count,
        "pending": len(_pending),
        "maxsize": _maxsize,
        "maxBatch": _max_batch,
        "batchWindowMs": _batch_window_s * 1000.0,
        "batches": _batches,
        "batchedFrames": _batched_frames,
    }


def _take_same_key(group: list[_Job]) -> None:
    """Move queued frames with the group's key into the group, oldest first."""
    key = group[0].batch_key
    if len(group) >= _max_batch:
        return
    for job in list(_pending):
        if job.batch_key is not None and job.batch_key == key:
            _pending.remove(job)
            group.append(job)
            if len(group) >= _max_batch:
                return


def _run_batch(batch_fn: BatchFn, images: list[bytes]) -> list[Any]:
    results = list(batch_fn(images))
    if len(results) != len(images):
        raise RuntimeError(f"batch returned {len(results)} results for {len(images)} frames")
    return results


async def _run_group(group: list[_Job]) -> None:
    global _batches, _batched_frames
    loop = asyncio.get_running_loop()
    batch_fn = group[0].batch_fn
    assert batch_fn is not None
    try:
        results = await loop.run_in_executor(_executor, _run_batch, batch_fn, [j.image for j in group])
    except Exception as exc:  # noqa: BLE001
        for job in group:
            if not job.future.done():
                job.future.set_exception(exc)
        return
    _batches += 1
    _batched_frames += len(group)
    for job, result in zip(group, results, strict=True):
        if not job.future.done():
            job.future.set_result(result)


async def _worker_loop(idx: int) -> None:
    assert _wake is not None
    while True:
        group: list[_Job] = []
        try:
            while not _pending:
                _wake.clear()
                await _wake.wait()
                if not _started:
                    return
            job = _pending.popleft()
            device = _next_device()
            if job.batch_key is not None:
                group = [job]
                _take_same_key(group)
                if len(group) < _max_batch and _batch_window_s > 0:
                    await asyncio.sleep(_batch_window_s)
                    _take_same_key(group)
                await _run_group(group)
                group = []
                continue
            loop = asyncio.get_running_loop()
            assert job.fn is not None
            try:
                result = await loop.run_in_executor(_executor, job.fn)
                if not job.future.done():
                    job.future.set_result(result)
            except Exception as exc:  # noqa: BLE001
                if not job.future.done():
                    job.future.set_exception(exc)
            _ = device, idx
        except asyncio.CancelledError:
            for job in group:
                if not job.future.done():
                    job.future.set_exception(RuntimeError("vision GPU workers stopped"))
            return


async def run_on_vision_gpu(fn: Callable[[], T]) -> T:
    """Enqueue a sync detect callable onto the vision worker pool."""
    if not _started or _wake is None:
        loop = asyncio.get_running_loop()
        return await loop.run_in_executor(_executor, fn)
    if len(_pending) >= _maxsize:
        raise RuntimeError("vision GPU queue is full")
    job: _Job = _Job(fn=fn)
    _pending.append(job)
    _wake.set()
    return await job.future


async def run_vision_detect_batched(image: bytes, *, key: Hashable, batch_fn: BatchFn) -> Any:
    """Enqueue one frame. Frames with an equal ``key`` may share one ``batch_fn`` call.

    ``batch_fn`` takes a list of frames and returns one result per frame, in order.
    """
    if not _started or _wake is None:
        loop = asyncio.get_running_loop()
        results = await loop.run_in_executor(_executor, _run_batch, batch_fn, [image])
        return results[0]
    if len(_pending) >= _maxsize:
        raise RuntimeError("vision GPU queue is full")
    job = _Job(batch_key=key, image=image, batch_fn=batch_fn)
    _pending.append(job)
    _wake.set()
    return await job.future
