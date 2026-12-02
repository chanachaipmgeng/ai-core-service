"""Job queue. ``build_queue`` is the only swap point (memory or Redis, not both).

When the ops store is Postgres and this backend stays memory, job rows are
written to the jobs table and the worker still runs in the BFF process.
"""

from __future__ import annotations

import asyncio
import threading
from typing import Protocol

from app.core.settings import Settings
from app.jobs.models import ACTIVE_STATUSES, TERMINAL_STATUSES, Job


class JobQueue(Protocol):
    async def enqueue(self, job: Job, *, max_active: int | None = None) -> bool: ...

    async def get(self, job_id: str) -> Job | None: ...

    async def save(self, job: Job) -> None: ...

    async def claim_next(self) -> Job | None: ...

    async def count_active(self, project_id: str) -> int: ...

    async def requeue(self, job: Job, delay_seconds: float) -> None:
        """Save ``job`` (status queued) and make it claimable again after the delay."""
        ...

    async def find_idempotent(self, project_id: str, key: str) -> Job | None: ...

    async def list_dead_letter(self, project_id: str | None, limit: int) -> list[Job]: ...

    async def stats(self) -> dict[str, int]:
        """Jobs per state for /metrics: queued (ready now), delayed (waiting to retry), running, dead_letter."""
        ...


class InProcessJobQueue:
    """Process-local queue. The BFF lifespan runs the single worker."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, Job] = {}
        self._pending: asyncio.Queue[str] = asyncio.Queue()

    async def enqueue(self, job: Job, *, max_active: int | None = None) -> bool:
        with self._lock:
            if job.idempotency_key and self._idempotent_locked(job.project_id, job.idempotency_key):
                raise DuplicateIdempotencyKey(job.idempotency_key)
            if max_active is not None:
                active = sum(
                    1
                    for existing in self._jobs.values()
                    if existing.project_id == job.project_id and existing.status in ACTIVE_STATUSES
                )
                if active >= max_active:
                    return False
            self._jobs[job.job_id] = job
        await self._pending.put(job.job_id)
        return True

    async def get(self, job_id: str) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.snapshot() if job else None

    async def save(self, job: Job) -> None:
        with self._lock:
            current = self._jobs.get(job.job_id)
            if current is not job:
                self._jobs[job.job_id] = job

    async def claim_next(self) -> Job | None:
        try:
            job_id = await asyncio.wait_for(self._pending.get(), timeout=0.2)
        except TimeoutError:
            return None
        with self._lock:
            return self._jobs.get(job_id)

    async def count_active(self, project_id: str) -> int:
        with self._lock:
            return sum(
                1
                for job in self._jobs.values()
                if job.project_id == project_id and job.status in ACTIVE_STATUSES
            )

    async def requeue(self, job: Job, delay_seconds: float) -> None:
        await self.save(job)
        schedule_put(self._pending, job.job_id, delay_seconds)

    async def find_idempotent(self, project_id: str, key: str) -> Job | None:
        with self._lock:
            found = self._idempotent_locked(project_id, key)
            return found.snapshot() if found else None

    def _idempotent_locked(self, project_id: str, key: str) -> Job | None:
        for job in self._jobs.values():
            if job.project_id == project_id and job.idempotency_key == key:
                return job
        return None

    async def list_dead_letter(self, project_id: str | None, limit: int) -> list[Job]:
        with self._lock:
            rows = [
                job.snapshot()
                for job in self._jobs.values()
                if job.dead_letter and (project_id is None or job.project_id == project_id)
            ]
        rows.sort(key=lambda job: job.updated_at, reverse=True)
        return rows[:limit]

    async def stats(self) -> dict[str, int]:
        with self._lock:
            return count_states(list(self._jobs.values()))


def count_states(jobs) -> dict[str, int]:
    out = {"queued": 0, "delayed": 0, "running": 0, "dead_letter": 0}
    for job in jobs:
        if job.status == "queued":
            out["delayed" if job.next_attempt_at else "queued"] += 1
        elif job.status == "running":
            out["running"] += 1
        if job.dead_letter:
            out["dead_letter"] += 1
    return out


class DuplicateIdempotencyKey(Exception):
    """Another job of this project already holds the Idempotency-Key."""


_delayed: set[asyncio.Task] = set()


def schedule_put(pending: asyncio.Queue[str], job_id: str, delay_seconds: float) -> None:
    """Put ``job_id`` back on an in-process queue after the delay (kept referenced until done)."""

    async def later() -> None:
        await asyncio.sleep(max(0.0, delay_seconds))
        await pending.put(job_id)

    task = asyncio.get_running_loop().create_task(later())
    _delayed.add(task)
    task.add_done_callback(_delayed.discard)


def build_queue(settings: Settings) -> JobQueue:
    """Memory unless JOB_QUEUE_BACKEND=redis. Do not add a second broker."""
    from app.ops.store import postgres_selected, require_database_url

    backend = (settings.job_queue_backend or "memory").strip().lower()
    if backend in {"memory", "inmemory", "in-process", "inprocess", "local"}:
        if postgres_selected(settings):
            from app.jobs.pg_queue import PostgresJobQueue

            return PostgresJobQueue(require_database_url(settings))
        return InProcessJobQueue()
    if backend == "redis":
        from app.jobs.redis_queue import RedisJobQueue

        return RedisJobQueue(settings.redis_url)
    raise RuntimeError(
        f"Unknown JOB_QUEUE_BACKEND={backend!r}. Use memory (default) or redis — not RabbitMQ and not Celery."
    )


def is_terminal(status: str) -> bool:
    return status in TERMINAL_STATUSES
