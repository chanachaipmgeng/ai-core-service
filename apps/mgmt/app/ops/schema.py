"""Create-on-start tables for the Postgres ops store.

This repo has no migration tool. ``ensure_schema`` is idempotent and is the
only schema step. There is no vector extension, no GPU table, and no second
directory of tables.
"""

from __future__ import annotations

_STATEMENTS: tuple[str, ...] = (
    """
    CREATE TABLE IF NOT EXISTS projects (
        id TEXT PRIMARY KEY,
        name TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'active',
        quota_config JSONB NOT NULL,
        source TEXT NOT NULL DEFAULT 'store',
        created_at TIMESTAMPTZ NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS api_keys (
        key_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects (id),
        name TEXT NOT NULL,
        prefix TEXT NOT NULL,
        key_hash TEXT NOT NULL UNIQUE,
        scopes JSONB NOT NULL,
        rate_limit INTEGER NOT NULL,
        expires_at TIMESTAMPTZ,
        created_at TIMESTAMPTZ NOT NULL,
        revoked_at TIMESTAMPTZ
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS usage_logs (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        key_id TEXT,
        method TEXT NOT NULL,
        path TEXT NOT NULL,
        status INTEGER NOT NULL,
        latency_ms INTEGER NOT NULL,
        tokens INTEGER NOT NULL,
        error TEXT,
        created_at TIMESTAMPTZ NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS audit_logs (
        id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        key_id TEXT,
        method TEXT NOT NULL,
        path TEXT NOT NULL,
        status INTEGER NOT NULL,
        latency_ms INTEGER NOT NULL,
        tokens INTEGER NOT NULL,
        input_preview TEXT NOT NULL,
        output_preview TEXT NOT NULL,
        error TEXT,
        created_at TIMESTAMPTZ NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS jobs (
        job_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        type TEXT NOT NULL,
        status TEXT NOT NULL,
        payload JSONB NOT NULL,
        webhook_url TEXT,
        result JSONB,
        error TEXT,
        created_at TIMESTAMPTZ NOT NULL,
        updated_at TIMESTAMPTZ NOT NULL,
        webhook_sent BOOLEAN NOT NULL DEFAULT FALSE,
        worker_active BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    "CREATE INDEX IF NOT EXISTS api_keys_project_idx ON api_keys (project_id)",
    "CREATE INDEX IF NOT EXISTS usage_logs_project_idx ON usage_logs (project_id, created_at)",
    "CREATE INDEX IF NOT EXISTS audit_logs_project_created_idx ON audit_logs (project_id, created_at DESC)",
    "CREATE INDEX IF NOT EXISTS jobs_project_status_idx ON jobs (project_id, status)",
)


def ensure_schema(conn) -> None:
    for statement in _STATEMENTS:
        conn.execute(statement)
    conn.commit()
