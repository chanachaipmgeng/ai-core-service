"""psycopg connection for the ops store. Imported only when the backend is postgres."""

from __future__ import annotations

import threading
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


class PgRunner:
    """Runs ``fn(conn)`` in one transaction on a pooled connection (commit on return, rollback on raise).

    Every Postgres-backed part of the BFF (ops store, job queue, RAG index) shares one pool per
    database URL per process, sized by OPS_DB_POOL_MIN / OPS_DB_POOL_MAX. Concurrent calls no longer
    wait behind one connection's lock, and a connection that died (Postgres restart, failover) is
    replaced when it is next borrowed instead of failing every call until the process restarts.
    """

    def __init__(self, url: str) -> None:
        self._url = url
        self._pool = _acquire_pool(url)
        self._closed = False

    def run(self, fn):
        if self._closed:
            raise RuntimeError("Postgres connection pool is closed")
        with self._pool.connection() as conn:
            return fn(conn)

    def close(self) -> None:
        if not self._closed:
            self._closed = True
            _release_pool(self._url)


_pools: dict[str, list] = {}  # url -> [pool, users]
_pools_lock = threading.Lock()


def _acquire_pool(url: str):
    with _pools_lock:
        entry = _pools.get(url)
        if entry is None:
            entry = [_open_pool(url), 0]
            _pools[url] = entry
        entry[1] += 1
        return entry[0]


def _release_pool(url: str) -> None:
    with _pools_lock:
        entry = _pools.get(url)
        if entry is None:
            return
        entry[1] -= 1
        if entry[1] > 0:
            return
        del _pools[url]
    entry[0].close()


def _open_pool(url: str):
    psycopg, dict_row, _jsonb = load_driver()
    try:
        from psycopg_pool import ConnectionPool
    except ImportError as exc:
        raise RuntimeError("OPS_STORE_BACKEND=postgres requires the psycopg-pool package.") from exc
    from app.core.settings import get_settings

    settings = get_settings()
    low = max(1, int(settings.ops_db_pool_min))
    high = max(low, int(settings.ops_db_pool_max))
    pool = ConnectionPool(
        url,
        min_size=low,
        max_size=high,
        kwargs={"row_factory": dict_row, "connect_timeout": 5, "application_name": "ai-core-ops"},
        check=ConnectionPool.check_connection,
        timeout=float(settings.ops_db_pool_timeout_seconds),
        name="ai-core-ops",
        open=False,
    )
    try:
        pool.open(wait=True, timeout=10)
    except Exception as exc:
        pool.close()
        raise RuntimeError(
            "Could not connect to OPS_DATABASE_URL for OPS_STORE_BACKEND=postgres. "
            "Leave OPS_STORE_BACKEND=memory for pytest."
        ) from exc
    return pool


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
