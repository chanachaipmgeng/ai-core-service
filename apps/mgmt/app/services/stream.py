"""Register a stream source and record a status job.

Nothing here opens RTSP, WebRTC, or an audio file, and nothing is sent to STT.
Registrations live in the ops store, so every BFF replica and the Redis worker see them.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from urllib.parse import urlparse

from app.jobs.models import Execution, Job
from app.ops.binding import get_ops_store, reset_ops_store

_SCHEMES = {
    "rtsp": {"rtsp", "rtsps"},
    "webrtc": {"http", "https"},
    "audio": {"http", "https"},
}


class StreamError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class StreamSource:
    source_id: str
    project_id: str
    name: str
    kind: str
    url: str
    created_at: str

    def public(self) -> dict:
        return {
            "source_id": self.source_id,
            "project_id": self.project_id,
            "name": self.name,
            "kind": self.kind,
            "url": self.url,
            "status": "registered",
            "ingest": False,
            "engine": None,
            "live": False,
            "created_at": self.created_at,
            "message": "Registered only. The core does not open this stream.",
        }


class StreamStore:
    """Stream registrations in the ops store (memory, fs, or postgres ``stream_sources``)."""

    def add(self, source: StreamSource) -> None:
        get_ops_store().add_stream_source(asdict(source))

    def get(self, project_id: str, source_id: str) -> StreamSource | None:
        row = get_ops_store().get_stream_source(project_id, source_id)
        return StreamSource(**row) if row else None

    def list(self, project_id: str) -> list[StreamSource]:
        return [StreamSource(**row) for row in get_ops_store().list_stream_sources(project_id)]


_store = StreamStore()


def get_stream_store() -> StreamStore:
    return _store


def reset_stream_store() -> None:
    """Tests: drop the bound ops store so the next call starts empty."""
    reset_ops_store()


def register_source(*, project_id: str, name: str, kind: str, url: str) -> StreamSource:
    label = " ".join((name or "").split())
    if not label or len(label) > 80:
        raise StreamError("name is required and must be 80 characters or fewer")
    normalized = (kind or "").strip().lower()
    schemes = _SCHEMES.get(normalized)
    if schemes is None:
        raise StreamError("kind must be rtsp, webrtc, or audio")
    location = (url or "").strip()
    parsed = urlparse(location)
    if parsed.scheme not in schemes or not parsed.netloc or len(location) > 2000:
        allowed = ", ".join(sorted(schemes))
        raise StreamError(f"{normalized} url must use {allowed}")
    source = StreamSource(
        source_id=str(uuid.uuid4()),
        project_id=project_id,
        name=label,
        kind=normalized,
        url=location,
        created_at=_utcnow(),
    )
    get_stream_store().add(source)
    return source


def execute_stream_job(job: Job) -> Execution:
    source_id = str((job.payload or {}).get("source_id") or "").strip()
    source = None
    if source_id:
        source = get_stream_store().get(job.project_id, source_id)
        if source is None:
            return Execution(
                status="failed",
                result={
                    "executor": "stub",
                    "engine": None,
                    "ingest": False,
                    "live": False,
                    "project_id": job.project_id,
                },
                error="Unknown source_id for this project",
            )
    return Execution(
        status="succeeded",
        result={
            "executor": "stub",
            "engine": None,
            "ingest": False,
            "live": False,
            "type": "stream",
            "project_id": job.project_id,
            "source": source.public() if source else None,
            "message": "Status only. No RTSP, WebRTC, or audio ingest is running.",
        },
    )


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
