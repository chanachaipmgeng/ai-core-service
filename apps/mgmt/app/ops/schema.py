"""Schema entry point for the Postgres ops store.

Tables come from versioned SQL files in ``app/ops/migrations`` (ADR-018), applied by
``app.ops.migrate``. There is no vector extension and no second directory of tables.
``rag_documents`` and ``rag_chunks`` hold one project's chunk embeddings as JSON.
Cosine runs in the BFF. ``media_images`` stores dataset and gallery metadata
(no file bytes, no bytea).
``project_controls`` holds the rate window and circuit breaker. Spent tokens in
that row are rebuilt from ``usage_logs`` on startup. ``gpu_reports`` holds worker
GPU posts. There is no table named ``gpu``.
"""

from __future__ import annotations

from app.ops.migrate import check, migrate, selected


def ensure_schema(conn, auto_migrate: bool | None = None) -> None:
    """Apply pending migrations (OPS_AUTO_MIGRATE=true) or require none are pending.

    The pgvector track is included only when RAG_VECTOR_BACKEND=pgvector.
    """
    from app.core.settings import get_settings

    settings = get_settings()
    if auto_migrate is None:
        auto_migrate = settings.ops_auto_migrate
    apply, known = selected(settings.rag_vector_backend)
    if auto_migrate:
        migrate(conn, apply, known)
    else:
        check(conn, apply, known)
