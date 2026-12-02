"""Job records stored under project_id.

Video and stream results are status only. OCR and RAG jobs carry engine output
when the payload has work to do.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

ACTIVE_STATUSES = frozenset({"queued", "running"})
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
JOB_TYPES = frozenset({"train", "video", "ocr", "stream", "rag"})


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_job_type(raw: str) -> str:
    value = (raw or "").strip().lower().replace("-", "_")
    if value in {"batch_ocr", "ocr_batch"}:
        return "ocr"
    if value == "rag_ingest":
        return "rag"
    if value in JOB_TYPES:
        return value
    raise ValueError(raw)


def public_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Drop raw base64 from API responses. The worker still sees the original."""
    return _redact(copy.deepcopy(payload))


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        redacted: dict[str, Any] = {}
        for key, item in value.items():
            if key == "base64" and isinstance(item, str):
                redacted[key] = {"redacted": True, "chars": len(item)}
            else:
                redacted[key] = _redact(item)
        return redacted
    if isinstance(value, list):
        return [_redact(item) for item in value]
    return value


class PermanentJobError(RuntimeError):
    """The job cannot succeed by running again (bad input, upstream 4xx). Not retried."""


def retry_delay_seconds(attempt: int, base: float, cap: float) -> float:
    """Exponential backoff after ``attempt`` failed runs: base, 2*base, 4*base, ... up to cap."""
    return min(cap, base * (2 ** max(0, attempt - 1)))


@dataclass
class Execution:
    status: str
    result: dict[str, Any] | None = None
    error: str | None = None


@dataclass
class Job:
    job_id: str
    project_id: str
    type: str
    status: str
    payload: dict[str, Any]
    webhook_url: str | None
    result: dict[str, Any] | None
    error: str | None
    created_at: str
    updated_at: str
    webhook_sent: bool = False
    worker_active: bool = False
    # Runs started so far. A crash or upstream outage re-queues until max_attempts.
    attempts: int = 0
    max_attempts: int = 1
    next_attempt_at: str | None = None
    # Failed after max_attempts. Listed by GET /v1/mgmt/jobs/dead-letter; POST .../retry re-queues.
    dead_letter: bool = False
    # Idempotency-Key from the caller and a hash of what it submitted (never returned).
    idempotency_key: str | None = None
    request_hash: str | None = None

    def snapshot(self) -> Job:
        return Job(
            job_id=self.job_id,
            project_id=self.project_id,
            type=self.type,
            status=self.status,
            payload=copy.deepcopy(self.payload),
            webhook_url=self.webhook_url,
            result=copy.deepcopy(self.result) if self.result is not None else None,
            error=self.error,
            created_at=self.created_at,
            updated_at=self.updated_at,
            webhook_sent=self.webhook_sent,
            worker_active=self.worker_active,
            attempts=self.attempts,
            max_attempts=self.max_attempts,
            next_attempt_at=self.next_attempt_at,
            dead_letter=self.dead_letter,
            idempotency_key=self.idempotency_key,
            request_hash=self.request_hash,
        )

    def to_public(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "project_id": self.project_id,
            "type": self.type,
            "status": self.status,
            "payload": public_payload(self.payload),
            "webhook_url": self.webhook_url,
            "result": copy.deepcopy(self.result) if self.result is not None else None,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "attempts": self.attempts,
            "max_attempts": self.max_attempts,
            "next_attempt_at": self.next_attempt_at,
            "dead_letter": self.dead_letter,
            "idempotency_key": self.idempotency_key,
        }

    def to_json(self) -> str:
        import json

        data = {
            **self.to_public(),
            "webhook_sent": self.webhook_sent,
            "worker_active": self.worker_active,
            "request_hash": self.request_hash,
        }
        # Redis keeps the raw payload so a worker can still read base64.
        data["payload"] = self.payload
        return json.dumps(data)

    @classmethod
    def from_json(cls, raw: str) -> Job:
        import json

        data = json.loads(raw)
        return cls(
            job_id=str(data["job_id"]),
            project_id=str(data["project_id"]),
            type=str(data["type"]),
            status=str(data["status"]),
            payload=dict(data.get("payload") or {}),
            webhook_url=data.get("webhook_url"),
            result=data.get("result"),
            error=data.get("error"),
            created_at=str(data.get("created_at") or ""),
            updated_at=str(data.get("updated_at") or ""),
            webhook_sent=bool(data.get("webhook_sent", False)),
            worker_active=bool(data.get("worker_active", False)),
            attempts=int(data.get("attempts") or 0),
            max_attempts=int(data.get("max_attempts") or 1),
            next_attempt_at=data.get("next_attempt_at"),
            dead_letter=bool(data.get("dead_letter", False)),
            idempotency_key=data.get("idempotency_key"),
            request_hash=data.get("request_hash"),
        )
