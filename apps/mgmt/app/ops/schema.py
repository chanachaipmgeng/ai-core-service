"""Create-on-start tables for the Postgres ops store.

This repo has no migration tool. ``ensure_schema`` is idempotent and is the
only schema step. There is no vector extension and no second directory of tables.
``rag_documents`` and ``rag_chunks`` hold one project's chunk embeddings as JSON.
Cosine runs in the BFF. ``media_images`` stores dataset and gallery metadata
(no file bytes, no bytea).
``project_controls`` holds the rate window and circuit breaker. Spent tokens in
that row are rebuilt from ``usage_logs`` on startup. ``gpu_reports`` holds worker
GPU posts. There is no table named ``gpu``.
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
    """
    CREATE TABLE IF NOT EXISTS project_controls (
        project_id TEXT PRIMARY KEY,
        tokens_used INTEGER NOT NULL DEFAULT 0,
        window_start TIMESTAMPTZ,
        window_count INTEGER NOT NULL DEFAULT 0,
        inflight INTEGER NOT NULL DEFAULT 0,
        failures INTEGER NOT NULL DEFAULT 0,
        state TEXT NOT NULL DEFAULT 'closed',
        opened_at TIMESTAMPTZ,
        probe BOOLEAN NOT NULL DEFAULT FALSE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS gpu_reports (
        worker_id TEXT PRIMARY KEY,
        gpu JSONB,
        detail TEXT,
        reported_at TIMESTAMPTZ NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS api_keys_project_idx ON api_keys (project_id)",
    "CREATE INDEX IF NOT EXISTS usage_logs_project_idx ON usage_logs (project_id, created_at)",
    "CREATE INDEX IF NOT EXISTS audit_logs_project_created_idx ON audit_logs (project_id, created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS media_images (
        image_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL REFERENCES projects (id),
        kind TEXT NOT NULL,
        label TEXT NOT NULL DEFAULT '',
        filename TEXT NOT NULL,
        content_type TEXT NOT NULL,
        sha256 TEXT NOT NULL,
        storage_uri TEXT NOT NULL,
        size_bytes INTEGER NOT NULL,
        created_at TIMESTAMPTZ NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS jobs_project_status_idx ON jobs (project_id, status)",
    "CREATE INDEX IF NOT EXISTS media_images_project_kind_idx ON media_images (project_id, kind, created_at DESC)",
    """
    CREATE TABLE IF NOT EXISTS rag_documents (
        document_id TEXT PRIMARY KEY,
        project_id TEXT NOT NULL,
        title TEXT NOT NULL,
        chunk_count INTEGER NOT NULL,
        engine TEXT NOT NULL,
        truncated BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMPTZ NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS rag_chunks (
        chunk_id TEXT PRIMARY KEY,
        document_id TEXT NOT NULL REFERENCES rag_documents (document_id) ON DELETE CASCADE,
        project_id TEXT NOT NULL,
        title TEXT NOT NULL,
        chunk_text TEXT NOT NULL,
        embedding JSONB NOT NULL,
        engine TEXT NOT NULL
    )
    """,
    "CREATE INDEX IF NOT EXISTS rag_documents_project_idx ON rag_documents (project_id, document_id)",
    "CREATE INDEX IF NOT EXISTS rag_chunks_project_idx ON rag_chunks (project_id, document_id)",
)


def ensure_schema(conn) -> None:
    for statement in _STATEMENTS:
        conn.execute(statement)
    conn.commit()
