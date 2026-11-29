"""Best-effort webhook. Delivery does not decide the job status."""

from __future__ import annotations

import logging

import httpx

from app.jobs.models import Job

logger = logging.getLogger(__name__)


async def deliver_webhook(job: Job, *, timeout: float = 3.0) -> None:
    if not job.webhook_url:
        return
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        response = await client.post(job.webhook_url, json=job.to_public())
        response.raise_for_status()
    logger.info("webhook delivered job_id=%s project_id=%s", job.job_id, job.project_id)
