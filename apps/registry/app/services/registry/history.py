"""Ops playground history — comparison log for console labs, not a tenant CMS.

Persists to ``ops-history.json`` when the registry backend is fs or s3.
Mock / CI keeps an in-memory ring buffer.
"""

from __future__ import annotations

import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.schemas.registry import PlaygroundEvent, PlaygroundEventCreate

MAX_EVENTS = 200
MAX_PREVIEW = 4000


def _utcnow() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def _clip(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value)
    if len(text) <= MAX_PREVIEW:
        return text
    return text[: MAX_PREVIEW - 1] + "…"


class OpsHistoryStore:
    def __init__(self, path: Path | None) -> None:
        self._lock = threading.Lock()
        self._path = path
        self._items: list[dict[str, Any]] = []
        if path is not None and path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    self._items = [x for x in raw if isinstance(x, dict)][:MAX_EVENTS]
            except Exception:
                self._items = []

    def _flush(self) -> None:
        if self._path is None:
            return
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._items, indent=2), encoding="utf-8")

    def add(self, body: PlaygroundEventCreate) -> PlaygroundEvent:
        event = PlaygroundEvent(
            id=uuid.uuid4().hex[:16],
            lab=body.lab,
            action=body.action.strip()[:80] or "run",
            ok=bool(body.ok),
            summary=_clip(body.summary.strip()) or "",
            requestPreview=_clip(body.requestPreview),
            responsePreview=_clip(body.responsePreview),
            createdAt=_utcnow(),
        )
        with self._lock:
            self._items.insert(0, event.model_dump())
            del self._items[MAX_EVENTS:]
            self._flush()
        return event

    def list_events(self, *, lab: str | None = None, limit: int = 50) -> list[PlaygroundEvent]:
        cap = max(1, min(int(limit or 50), MAX_EVENTS))
        with self._lock:
            rows = list(self._items)
        if lab:
            rows = [row for row in rows if row.get("lab") == lab]
        return [PlaygroundEvent(**row) for row in rows[:cap]]

    def delete(self, event_id: str) -> bool:
        with self._lock:
            before = len(self._items)
            self._items = [row for row in self._items if row.get("id") != event_id]
            removed = len(self._items) != before
            if removed:
                self._flush()
        return removed


_store: OpsHistoryStore | None = None


def get_history_store() -> OpsHistoryStore:
    global _store
    if _store is None:
        from app.core.settings import get_settings

        settings = get_settings()
        backend = (settings.registry_backend or "mock").strip().lower()
        path: Path | None = None
        if backend in ("fs", "s3") and settings.registry_data_dir:
            path = Path(settings.registry_data_dir) / "ops-history.json"
        _store = OpsHistoryStore(path)
    return _store


def reset_history_store() -> None:
    global _store
    _store = None
