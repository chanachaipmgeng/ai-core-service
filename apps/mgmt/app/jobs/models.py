"""Job records stored under project_id. Video and OCR results are status only."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

ACTIVE_STATUSES = frozenset({"queued", "running"})
TERMINAL_STATUSES = frozenset({"succeeded", "failed", "cancelled"})
JOB_TYPES = frozenset({"train", "video", "ocr"})


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def normalize_job_type(raw: str) -> str:
    value = (raw or "").strip().lower().replace("-", "_")
    if value in {"batch_ocr", "ocr_batch"}:
        return "ocr"
    if value in JOB_TYPES:
        return value
    raise ValueError(raw)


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
        )

    def to_public(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "project_id": self.project_id,
            "type": self.type,
            "status": self.status,
            "payload": copy.deepcopy(self.payload),
            "webhook_url": self.webhook_url,
            "result": copy.deepcopy(self.result) if self.result is not None else None,
            "error": self.error,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }

    def to_json(self) -> str:
        import json

        return json.dumps(
            {
                **self.to_public(),
                "webhook_sent": self.webhook_sent,
                "worker_active": self.worker_active,
            }
        )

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
        )
