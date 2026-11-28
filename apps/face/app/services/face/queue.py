"""Simplified in-process face GPU queue — priority kinds, no company fair-RR."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any, Callable, Deque, Literal, Optional, TypeVar

logger = logging.getLogger(__name__)

T = TypeVar("T")

JobKind = Literal["checkin", "identify", "detect", "other", "cctv"]
_KIND_ORDER: tuple[JobKind, ...] = ("checkin", "identify", "detect", "other", "cctv")

_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="face-gpu")
_started = False
_worker_count = 0
_active = 0
_completed = 0
_wake: Optional[asyncio.Event] = None
_maxsize = 64
_pending_total = 0
_queues: dict[JobKind, Deque["_Job"]] = {k: deque() for k in _KIND_ORDER}
_devices: list[str] = ["cpu"]
_rr_device = 0
_worker_tasks: list[asyncio.Task] = []
_stale_ms_default = 400.0


@dataclass
class _Job:
    fn: Callable[[], Any]
    kind: JobKind = "other"
    enqueued_at: float = field(default_factory=time.monotonic)
    stale_ms: Optional[float] = None
    future: asyncio.Future[Any] = field(
        default_factory=lambda: asyncio.get_running_loop().create_future()
    )


class StaleFaceJob(Exception):
    """Detect frame waited longer than stale budget."""


def _normalize_kind(kind: Optional[str]) -> JobKind:
    if kind in _KIND_ORDER:
        return kind  # type: ignore[return-value]
    return "other"


def _next_device() -> str:
    global _rr_device
    if not _devices:
        return "cpu"
    device = _devices[_rr_device % len(_devices)]
    _rr_device += 1
    return device


async def start_face_gpu_workers(
    *,
    workers: int = 1,
    queue_size: int = 64,
    devices: Optional[list[str]] = None,
    stale_ms: float = 400.0,
) -> None:
    global _started, _worker_count, _devices, _executor, _wake, _maxsize, _worker_tasks
    global _stale_ms_default
    if _started:
        return
    workers = max(1, int(workers))
    _devices = list(devices or ["cpu"])
    if len(_devices) > 1 and workers < len(_devices):
        workers = len(_devices)
    _executor = ThreadPoolExecutor(max_workers=max(workers, 2), thread_name_prefix="face-gpu")
    _maxsize = max(8, int(queue_size))
    _stale_ms_default = float(stale_ms)
    _wake = asyncio.Event()
    _worker_count = workers
    _worker_tasks = []
    for i in range(workers):
        task = asyncio.create_task(_worker_loop(i), name=f"face-gpu-worker-{i}")
        _worker_tasks.append(task)
    _started = True
    logger.info(
        "Face GPU queue started workers=%s queue_size=%s devices=%s",
        workers,
        _maxsize,
        _devices,
    )


async def stop_face_gpu_workers() -> None:
    global _started, _worker_tasks, _wake
    if not _started:
        return
    _started = False
    if _wake is not None:
        _wake.set()
    for task in _worker_tasks:
        task.cancel()
    await asyncio.gather(*_worker_tasks, return_exceptions=True)
    _worker_tasks = []
    _wake = None


def queue_stats() -> dict[str, Any]:
    pending_by_kind = {k: len(q) for k, q in _queues.items()}
    return {
        "started": _started,
        "workers": _worker_count,
        "pending": _pending_total,
        "active": _active,
        "completed": _completed,
        "maxsize": _maxsize,
        "devices": list(_devices),
        "pendingByKind": pending_by_kind,
    }


def _pop_next() -> Optional[_Job]:
    for kind in _KIND_ORDER:
        q = _queues[kind]
        if q:
            return q.popleft()
    return None


async def _worker_loop(worker_id: int) -> None:
    global _active, _completed, _pending_total
    assert _wake is not None
    while _started:
        job = _pop_next()
        if job is None:
            _wake.clear()
            try:
                await asyncio.wait_for(_wake.wait(), timeout=0.5)
            except asyncio.TimeoutError:
                pass
            continue

        _pending_total = max(0, _pending_total - 1)
        stale_budget = job.stale_ms
        if stale_budget is None and job.kind in ("detect", "cctv"):
            stale_budget = _stale_ms_default
        if stale_budget is not None:
            waited_ms = (time.monotonic() - job.enqueued_at) * 1000.0
            if waited_ms > stale_budget:
                if not job.future.done():
                    job.future.set_exception(StaleFaceJob(f"stale after {waited_ms:.0f}ms"))
                continue

        _active += 1
        loop = asyncio.get_running_loop()
        try:
            result = await loop.run_in_executor(_executor, job.fn)
            if not job.future.done():
                job.future.set_result(result)
        except Exception as exc:  # noqa: BLE001
            if not job.future.done():
                job.future.set_exception(exc)
        finally:
            _active = max(0, _active - 1)
            _completed += 1
            _ = worker_id


async def run_on_face_gpu(
    fn: Callable[[], T],
    *,
    kind: str = "other",
    stale_ms: Optional[float] = None,
    enqueue_timeout: float = 5.0,
) -> T:
    global _pending_total
    if not _started:
        # Fallback: run inline when queue not started (tests / mock)
        return fn()

    if _pending_total >= _maxsize:
        raise RuntimeError("Face GPU queue is full")

    job = _Job(fn=fn, kind=_normalize_kind(kind), stale_ms=stale_ms)
    _queues[job.kind].append(job)
    _pending_total += 1
    if _wake is not None:
        _wake.set()

    try:
        return await asyncio.wait_for(asyncio.shield(job.future), timeout=enqueue_timeout + 30.0)
    except asyncio.TimeoutError as exc:
        raise TimeoutError("Face GPU job timed out") from exc
