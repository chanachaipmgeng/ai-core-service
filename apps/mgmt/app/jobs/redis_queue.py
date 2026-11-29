"""Redis job queue. Swap target for ``JOB_QUEUE_BACKEND=redis``.

A separate process runs ``python -m app.jobs.worker`` and BRPOPs the same list
the BFF LPUSHes. The BFF does not start an in-process worker in this mode.
CI does not install redis; the default backend stays memory.
"""

from __future__ import annotations

from app.jobs.models import TERMINAL_STATUSES, Job

_PENDING = "ai-core:jobs:pending"
_JOB = "ai-core:job:{job_id}"
_ACTIVE = "ai-core:active:{project_id}"


class RedisJobQueue:
    def __init__(self, url: str) -> None:
        if not (url or "").strip():
            raise RuntimeError(
                "REDIS_URL is required when JOB_QUEUE_BACKEND=redis. "
                "Leave JOB_QUEUE_BACKEND=memory to keep the in-process queue."
            )
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise RuntimeError(
                "JOB_QUEUE_BACKEND=redis requires the optional redis package, which CI does not install. "
                "Use JOB_QUEUE_BACKEND=memory."
            ) from exc
        self._url = url.strip()
        self._aioredis = aioredis
        self._client = None

    async def _redis(self):
        if self._client is None:
            self._client = self._aioredis.from_url(self._url, decode_responses=True)
        return self._client

    async def enqueue(self, job: Job, *, max_active: int | None = None) -> bool:
        client = await self._redis()
        active_key = _ACTIVE.format(project_id=job.project_id)
        if max_active is not None and int(await client.scard(active_key)) >= max_active:
            return False
        await client.set(_JOB.format(job_id=job.job_id), job.to_json())
        await client.sadd(active_key, job.job_id)
        await client.lpush(_PENDING, job.job_id)
        return True

    async def get(self, job_id: str) -> Job | None:
        client = await self._redis()
        raw = await client.get(_JOB.format(job_id=job_id))
        if not raw:
            return None
        return Job.from_json(raw)

    async def save(self, job: Job) -> None:
        client = await self._redis()
        await client.set(_JOB.format(job_id=job.job_id), job.to_json())
        active = _ACTIVE.format(project_id=job.project_id)
        if job.status in TERMINAL_STATUSES:
            await client.srem(active, job.job_id)
        else:
            await client.sadd(active, job.job_id)

    async def claim_next(self) -> Job | None:
        client = await self._redis()
        item = await client.brpop(_PENDING, timeout=1)
        if not item:
            return None
        _key, job_id = item
        return await self.get(job_id)

    async def count_active(self, project_id: str) -> int:
        client = await self._redis()
        return int(await client.scard(_ACTIVE.format(project_id=project_id)))
