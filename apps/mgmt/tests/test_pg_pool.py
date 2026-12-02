"""One connection pool per process for the Postgres ops store, job queue, and RAG index."""

from __future__ import annotations

import os
import threading
import time
import uuid
from typing import Iterator

import pytest

from app.core.settings import get_settings

_DEFAULT_URL = "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core"


@pytest.fixture()
def pg_url(monkeypatch) -> Iterator[str]:
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or _DEFAULT_URL).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3, autocommit=True)
    except Exception as exc:
        pytest.skip(f"Postgres is not reachable ({type(exc).__name__})")
    schema = "pool_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    joiner = "&" if "?" in base else "?"
    monkeypatch.setenv("OPS_DB_POOL_MIN", "1")
    monkeypatch.setenv("OPS_DB_POOL_MAX", "4")
    get_settings.cache_clear()
    try:
        yield f"{base}{joiner}options=-csearch_path%3D{schema}"
    finally:
        get_settings.cache_clear()
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()


def test_store_queue_and_index_share_one_pool_and_close_it_last(pg_url):
    from app.jobs.pg_queue import PostgresJobQueue
    from app.ops import pg
    from app.ops.pg_store import PostgresOpsStore
    from app.services.rag_store import PostgresRagStore

    store = PostgresOpsStore(pg_url)
    queue = PostgresJobQueue(pg_url)
    index = PostgresRagStore(pg_url)
    try:
        assert store._db._pool is queue._db._pool is index._db._pool
        assert pg._pools[pg_url][1] == 3
    finally:
        store.close()
        queue.close()
        assert pg_url in pg._pools  # the index still uses it
        index.close()
    assert pg_url not in pg._pools
    with pytest.raises(RuntimeError, match="closed"):
        store.list_projects()


def test_concurrent_calls_do_not_queue_behind_one_connection(pg_url):
    from app.ops.pg_store import PostgresOpsStore

    store = PostgresOpsStore(pg_url)
    try:
        # Each call holds its connection for 0.3 s. With one shared connection, 4 calls take
        # 1.2 s; with a pool of 4 they overlap.
        def slow(conn):
            conn.execute("SELECT pg_sleep(0.3)")

        threads = [threading.Thread(target=store._run, args=(slow,)) for _ in range(4)]
        started = time.perf_counter()
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        assert time.perf_counter() - started < 0.9
    finally:
        store.close()


def test_a_killed_connection_is_replaced_not_fatal(pg_url):
    import psycopg

    from app.ops.pg_store import PostgresOpsStore

    store = PostgresOpsStore(pg_url)
    try:
        store.create_project("alpha", "Alpha", 60, 1000)
        # Postgres restart / failover: every pooled backend is terminated under us.
        with psycopg.connect(pg_url.split("?")[0], autocommit=True) as admin:
            killed = admin.execute(
                "SELECT COUNT(pg_terminate_backend(pid)) FROM pg_stat_activity "
                "WHERE application_name = 'ai-core-ops' AND pid <> pg_backend_pid()"
            ).fetchone()[0]
        assert killed >= 1
        assert store.project("alpha")["projectId"] == "alpha"
    finally:
        store.close()


def test_several_workers_refuse_in_process_backends(monkeypatch):
    from fastapi.testclient import TestClient

    from app.main import app, worker_process_problems

    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("WEB_CONCURRENCY", "3")
    monkeypatch.setenv("OPS_STORE_BACKEND", "memory")
    get_settings.cache_clear()
    try:
        assert len(worker_process_problems(get_settings())) == 3
        with pytest.raises(RuntimeError, match="WEB_CONCURRENCY=3"):
            with TestClient(app):
                pass
    finally:
        get_settings.cache_clear()

    monkeypatch.setenv("OPS_STORE_BACKEND", "postgres")
    monkeypatch.setenv("JOB_QUEUE_BACKEND", "redis")
    monkeypatch.setenv("CONTROLS_BACKEND", "redis")
    get_settings.cache_clear()
    try:
        assert worker_process_problems(get_settings()) == []
    finally:
        get_settings.cache_clear()
