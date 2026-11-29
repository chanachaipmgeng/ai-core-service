"""Single queue consumer.

Memory backend: the BFF lifespan starts this loop in-process because the queue
lives in that process. Redis backend: run a second process instead

    PYTHONPATH=apps/mgmt python -m app.jobs.worker

Do not run both a RabbitMQ consumer and this worker.
"""

from __future__ import annotations

import asyncio
import logging

from app.core.settings import get_settings
from app.jobs.executor import build_executor
from app.jobs.models import TERMINAL_STATUSES, Execution, Job, utcnow
from app.jobs.queue import JobQueue, build_queue
from app.jobs.webhook import deliver_webhook

logger = logging.getLogger(__name__)


async def settle(queue: JobQueue, job: Job, outcome: Execution) -> None:
    job.status = outcome.status
    job.result = outcome.result
    job.error = outcome.error
    job.updated_at = utcnow()
    job.worker_active = False
    await queue.save(job)
    if job.status in TERMINAL_STATUSES and job.webhook_url and not job.webhook_sent:
        job.webhook_sent = True
        await queue.save(job)
        try:
            await deliver_webhook(job, timeout=get_settings().job_webhook_timeout_seconds)
        except Exception:
            logger.exception(
                "webhook delivery failed job_id=%s project_id=%s", job.job_id, job.project_id
            )


async def run_worker(queue: JobQueue, executor, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            job = await queue.claim_next()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("job queue claim failed")
            await asyncio.sleep(0.2)
            continue
        if job is None:
            continue
        job.status = "running"
        job.worker_active = True
        job.updated_at = utcnow()
        await queue.save(job)
        try:
            outcome = await executor.run(job)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("job failed job_id=%s project_id=%s", job.job_id, job.project_id)
            outcome = Execution(
                status="failed",
                result={"executor": "error", "project_id": job.project_id, "engine": None},
                error=str(exc),
            )
        await settle(queue, job, outcome)


async def _serve_redis() -> None:
    settings = get_settings()
    queue = build_queue(settings)
    executor = build_executor(settings)
    stop = asyncio.Event()
    await run_worker(queue, executor, stop)


def main() -> None:
    settings = get_settings()
    backend = (settings.job_queue_backend or "memory").strip().lower()
    if backend != "redis":
        raise SystemExit(
            "The memory queue worker already runs inside the BFF process. "
            "Set JOB_QUEUE_BACKEND=redis and REDIS_URL, then run python -m app.jobs.worker. "
            "Do not start a second broker."
        )
    asyncio.run(_serve_redis())


if __name__ == "__main__":
    main()
