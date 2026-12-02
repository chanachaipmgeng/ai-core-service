"""Redis job queue. Swap target for ``JOB_QUEUE_BACKEND=redis``.

A separate process runs ``python -m app.jobs.worker`` and BRPOPs the same list
the BFF LPUSHes. The BFF does not start an in-process worker in this mode.
CI does not install redis; the default backend stays memory.
"""

from __future__ import annotations

import asyncio
import time

from app.jobs.models import TERMINAL_STATUSES, Job
from app.jobs.queue import DuplicateIdempotencyKey

_PENDING = "ai-core:jobs:pending"
_JOB = "ai-core:job:{job_id}"
_ACTIVE = "ai-core:active:{project_id}"
# Retries wait here (score = unix time due) until claim_next moves them to _PENDING.
_DELAYED = "ai-core:jobs:delayed"
# Dead-lettered job ids (score = unix time).
_DEAD = "ai-core:jobs:dead"
# Jobs a worker is running (score = lease expiry, unix time). The worker renews the lease while
# it runs; a lease that expires means that worker died, and the job goes back to _PENDING.
_RUNNING = "ai-core:jobs:running"
_IDEMPOTENCY = "ai-core:idem:{project_id}:{key}"
_IDEMPOTENCY_TTL = 7 * 24 * 3600


# Pop one pending job and record its lease in one step, so a worker that dies right after the pop
# still leaves a lease behind for another worker to reclaim.
_CLAIM = """
local job_id = redis.call('RPOP', KEYS[1])
if job_id then redis.call('ZADD', KEYS[2], tonumber(ARGV[1]), job_id) end
return job_id
"""

# Move jobs whose lease expired back to pending. ZREM makes each move happen once.
_RECLAIM = """
local expired = redis.call('ZRANGEBYSCORE', KEYS[1], '-inf', ARGV[1], 'LIMIT', 0, 50)
local moved = {}
for _, job_id in ipairs(expired) do
  if redis.call('ZREM', KEYS[1], job_id) == 1 then
    redis.call('LPUSH', KEYS[2], job_id)
    table.insert(moved, job_id)
  end
end
return moved
"""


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
        self._claim = None
        self._reclaim = None
        from app.core.settings import get_settings

        self.lease_seconds = max(1.0, float(get_settings().job_run_lease_seconds))

    async def _redis(self):
        if self._client is None:
            self._client = self._aioredis.from_url(self._url, decode_responses=True)
            self._claim = self._client.register_script(_CLAIM)
            self._reclaim = self._client.register_script(_RECLAIM)
        return self._client

    async def enqueue(self, job: Job, *, max_active: int | None = None) -> bool:
        client = await self._redis()
        active_key = _ACTIVE.format(project_id=job.project_id)
        if max_active is not None and int(await client.scard(active_key)) >= max_active:
            return False
        if job.idempotency_key:
            claimed = await client.set(
                _IDEMPOTENCY.format(project_id=job.project_id, key=job.idempotency_key),
                job.job_id,
                nx=True,
                ex=_IDEMPOTENCY_TTL,
            )
            if not claimed:
                raise DuplicateIdempotencyKey(job.idempotency_key)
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
        if job.dead_letter:
            await client.zadd(_DEAD, {job.job_id: time.time()})
        else:
            await client.zrem(_DEAD, job.job_id)
        if job.status != "running":
            await client.zrem(_RUNNING, job.job_id)

    async def claim_next(self) -> Job | None:
        client = await self._redis()
        await self._release_due(client)
        await self.reclaim_expired()
        job_id = await self._claim(keys=[_PENDING, _RUNNING], args=[time.time() + self.lease_seconds])
        if not job_id:
            await asyncio.sleep(0.2)
            return None
        return await self.get(job_id)

    async def stats(self) -> dict[str, int]:
        client = await self._redis()
        return {
            "queued": int(await client.llen(_PENDING)),
            "delayed": int(await client.zcard(_DELAYED)),
            "running": int(await client.zcard(_RUNNING)),
            "dead_letter": int(await client.zcard(_DEAD)),
        }

    async def heartbeat(self, job_id: str) -> None:
        """Extend the running lease of ``job_id`` (only while it is still leased)."""
        client = await self._redis()
        await client.zadd(_RUNNING, {job_id: time.time() + self.lease_seconds}, xx=True)

    async def reclaim_expired(self) -> list[str]:
        """Jobs whose worker stopped renewing the lease go back to the queue. Returns their ids."""
        await self._redis()
        moved = await self._reclaim(keys=[_RUNNING, _PENDING], args=[time.time()])
        return [str(job_id) for job_id in moved or []]

    async def count_active(self, project_id: str) -> int:
        client = await self._redis()
        return int(await client.scard(_ACTIVE.format(project_id=project_id)))

    async def requeue(self, job: Job, delay_seconds: float) -> None:
        await self.save(job)
        client = await self._redis()
        await client.zadd(_DELAYED, {job.job_id: time.time() + max(0.0, delay_seconds)})

    async def _release_due(self, client) -> None:
        due = await client.zrangebyscore(_DELAYED, "-inf", time.time())
        for job_id in due:
            # zrem returns 1 for exactly one worker, so a due job is pushed once.
            if await client.zrem(_DELAYED, job_id):
                await client.lpush(_PENDING, job_id)

    async def find_idempotent(self, project_id: str, key: str) -> Job | None:
        client = await self._redis()
        job_id = await client.get(_IDEMPOTENCY.format(project_id=project_id, key=key))
        return await self.get(job_id) if job_id else None

    async def list_dead_letter(self, project_id: str | None, limit: int) -> list[Job]:
        client = await self._redis()
        jobs: list[Job] = []
        for job_id in await client.zrevrange(_DEAD, 0, -1):
            job = await self.get(job_id)
            if job and (project_id is None or job.project_id == project_id):
                jobs.append(job)
                if len(jobs) >= limit:
                    break
        return jobs
