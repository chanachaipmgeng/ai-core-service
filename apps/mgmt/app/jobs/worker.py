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
from datetime import datetime, timedelta, timezone

from app.jobs.models import (
    TERMINAL_STATUSES,
    Execution,
    Job,
    PermanentJobError,
    retry_delay_seconds,
    utcnow,
)
from app.jobs.queue import JobQueue, build_queue
from app.jobs.webhook import deliver_webhook

logger = logging.getLogger(__name__)

# The BFF runs this loop in-process ("mgmt"); `python -m app.jobs.worker` sets "worker" and serves
# its own /metrics on JOB_WORKER_METRICS_PORT.
_metrics_service = "mgmt"


def _count(name: str, help: str, **labels: str) -> None:
    from ai_core_common.observability import metrics_for

    metrics_for(_metrics_service).inc(name, help, labels)


async def settle(queue: JobQueue, job: Job, outcome: Execution) -> None:
    if outcome.status in TERMINAL_STATUSES:
        _count(
            "ai_core_jobs_finished_total",
            "Jobs that reached a terminal status, by type and status.",
            type=job.type,
            status=outcome.status,
            dead_letter="true" if job.dead_letter else "false",
        )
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
        # Claimed while still "running": the worker that had it stopped renewing its lease.
        reclaimed = job.status == "running"
        job.status = "running"
        job.worker_active = True
        job.attempts += 1
        job.next_attempt_at = None
        job.updated_at = utcnow()
        if reclaimed:
            _count("ai_core_jobs_reclaimed_total", "Running jobs re-queued after their worker died.", type=job.type)
            logger.warning(
                "job reclaimed after a lost worker job_id=%s project_id=%s attempt=%s",
                job.job_id,
                job.project_id,
                job.attempts,
            )
            if job.attempts > max(1, job.max_attempts):
                job.dead_letter = True
                await settle(
                    queue,
                    job,
                    Execution(
                        status="failed",
                        result={"executor": "error", "project_id": job.project_id, "engine": None},
                        error=f"worker stopped during the run; no attempts left ({job.max_attempts})",
                    ),
                )
                continue
        await queue.save(job)
        heartbeat = _start_heartbeat(queue, job.job_id)
        try:
            outcome = await executor.run(job)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            permanent = isinstance(exc, PermanentJobError)
            if not permanent and job.attempts < max(1, job.max_attempts):
                await retry_later(queue, job, exc)
                continue
            logger.exception(
                "job failed job_id=%s project_id=%s attempts=%s", job.job_id, job.project_id, job.attempts
            )
            # Exhausted retries on a transient error: dead letter. A permanent error is a plain failure.
            job.dead_letter = not permanent
            outcome = Execution(
                status="failed",
                result={"executor": "error", "project_id": job.project_id, "engine": None},
                error=str(exc),
            )
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
        await settle(queue, job, outcome)


def _start_heartbeat(queue: JobQueue, job_id: str) -> asyncio.Task | None:
    """Renew the job's running lease while it runs (Redis queue only)."""
    beat = getattr(queue, "heartbeat", None)
    if beat is None:
        return None
    every = max(0.2, float(getattr(queue, "lease_seconds", 60.0)) / 3)

    async def loop() -> None:
        while True:
            await asyncio.sleep(every)
            try:
                await beat(job_id)
            except Exception:
                logger.exception("job lease renewal failed job_id=%s", job_id)

    return asyncio.get_running_loop().create_task(loop())


async def retry_later(queue: JobQueue, job: Job, exc: Exception) -> None:
    settings = get_settings()
    delay = retry_delay_seconds(job.attempts, settings.job_retry_base_seconds, settings.job_retry_max_seconds)
    due = datetime.now(timezone.utc) + timedelta(seconds=delay)
    _count("ai_core_job_retries_total", "Runs that raised and were re-queued with backoff.", type=job.type)
    job.status = "queued"
    job.worker_active = False
    job.error = f"attempt {job.attempts} of {job.max_attempts} failed: {exc}"
    job.next_attempt_at = due.replace(microsecond=0).isoformat().replace("+00:00", "Z")
    job.updated_at = utcnow()
    logger.warning(
        "job retry job_id=%s project_id=%s attempt=%s delay_s=%.1f error=%s",
        job.job_id,
        job.project_id,
        job.attempts,
        delay,
        exc,
    )
    await queue.requeue(job, delay)


async def _serve_redis() -> None:
    global _metrics_service
    settings = get_settings()
    _metrics_service = "worker"
    if settings.metrics_enabled:
        from ai_core_common.observability import serve_metrics

        serve_metrics("worker", int(settings.job_worker_metrics_port))
        logger.info("worker metrics on :%s/metrics", settings.job_worker_metrics_port)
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
