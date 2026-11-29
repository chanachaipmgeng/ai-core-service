"""Map ``project_controls`` rows to ``ProjectRuntime``. No database calls."""

from __future__ import annotations

from datetime import datetime, timezone

from app.core.controls import ProjectRuntime


def runtime_from_row(row: dict | None) -> ProjectRuntime:
    if row is None:
        return ProjectRuntime()
    window = _epoch(row.get("window_start"))
    opened = _epoch(row.get("opened_at"))
    return ProjectRuntime(
        tokens_used=int(row.get("tokens_used") or 0),
        window_start=-1.0 if window is None else window,
        window_count=int(row.get("window_count") or 0),
        inflight=int(row.get("inflight") or 0),
        failures=int(row.get("failures") or 0),
        state=str(row.get("state") or "closed"),
        opened_at=0.0 if opened is None else opened,
        probe=bool(row.get("probe") or False),
    )


def control_values(runtime: ProjectRuntime) -> dict:
    """Column values for an update. An unset window or breaker time is NULL."""
    return {
        "tokens_used": int(runtime.tokens_used),
        "window_start": _timestamp(runtime.window_start),
        "window_count": int(runtime.window_count),
        "inflight": int(runtime.inflight),
        "failures": int(runtime.failures),
        "state": runtime.state,
        "opened_at": _timestamp(runtime.opened_at) if runtime.opened_at > 0 else None,
        "probe": bool(runtime.probe),
    }


def _epoch(value) -> float | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        moment = value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)
        return moment.timestamp()
    return float(value)


def _timestamp(epoch: float) -> datetime | None:
    if epoch < 0:
        return None
    return datetime.fromtimestamp(epoch, tz=timezone.utc)
