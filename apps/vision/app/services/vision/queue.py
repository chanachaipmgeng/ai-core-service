"""Simplified in-process vision GPU queue — FIFO, no cross-request tracker."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Optional, TypeVar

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


@dataclass
class _Job:
    fn: Callable[[], Any]
    enqueued_at: float = field(default_factory=time.monotonic)
    future: asyncio.Future[Any] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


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
) -> None:
    global _started, _worker_count, _devices, _executor, _wake, _maxsize, _worker_tasks
    if _started:
        return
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
    logger.info("vision GPU workers started count=%s devices=%s", workers, _devices)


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
    _started = False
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


async def _worker_loop(idx: int) -> None:
    assert _wake is not None
    while True:
        try:
            while not _pending:
                _wake.clear()
                await _wake.wait()
                if not _started:
                    return
            job = _pending.popleft()
            loop = asyncio.get_running_loop()
            device = _next_device()
            try:
                result = await loop.run_in_executor(_executor, job.fn)
                if not job.future.done():
                    job.future.set_result(result)
            except Exception as exc:  # noqa: BLE001
                if not job.future.done():
                    job.future.set_exception(exc)
            _ = device, idx
        except asyncio.CancelledError:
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
