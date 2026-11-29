"""psycopg connection for the ops store. Imported only when the backend is postgres."""

from __future__ import annotations

from datetime import datetime, timezone


def load_driver():
    try:
        import psycopg
        from psycopg.rows import dict_row
        from psycopg.types.json import Jsonb
    except ImportError as exc:
        raise RuntimeError(
            "OPS_STORE_BACKEND=postgres requires the psycopg package. "
            "Leave OPS_STORE_BACKEND=memory for pytest."
        ) from exc
    return psycopg, dict_row, Jsonb


def connect(url: str):
    psycopg, dict_row, _jsonb = load_driver()
    try:
        return psycopg.connect(url, row_factory=dict_row, connect_timeout=5)
    except Exception as exc:
        raise RuntimeError(
            "Could not connect to OPS_DATABASE_URL for OPS_STORE_BACKEND=postgres. "
            "Leave OPS_STORE_BACKEND=memory for pytest."
        ) from exc


def jsonb(value):
    _psycopg, _dict_row, Jsonb = load_driver()
    return Jsonb(value)


def isoformat_z(value) -> str | None:
    if value is None:
        return None
    if isinstance(value, str):
        return value
    moment = value
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    else:
        moment = moment.astimezone(timezone.utc)
    return moment.replace(microsecond=0).isoformat().replace("+00:00", "Z")


def parse_ts(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    return datetime.fromisoformat(text)
