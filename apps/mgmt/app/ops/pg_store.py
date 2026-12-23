"""Postgres OpsStore. Same methods as the memory store.

Tables: projects, api_keys (sha256 only), usage_logs, audit_logs, media_images,
project_controls, gpu_reports, rag_documents, and rag_chunks (JSON embeddings).
``media_images`` is metadata only (no file bytes).
Bytes stay on the registry artifact path.
In-process jobs are written by ``PostgresJobQueue``, not by this class.
``rebuild_control_state`` sets ``tokens_used`` from ``SUM(usage_logs.tokens)`` and
clears in-flight slots. ``CONTROLS_BACKEND=redis`` does not call that method.
"""

from __future__ import annotations

import hashlib
import secrets
import uuid
from datetime import datetime, timezone

from app.core.keys import KeyDirectory, ProjectPolicy, valid_project_id
from app.ops.control_state import control_values, runtime_from_row
from app.ops.pg import PgRunner, isoformat_z, jsonb, parse_ts
from app.ops.schema import ensure_schema
from app.ops.store import (
    AUDIT_CAP,
    MEDIA_CAP,
    _clean_name,
    _new_image,
    _normalize_scopes,
    assemble_gpu_snapshot,
    provider_key_order,
)

_ZERO_USAGE = {"requests": 0, "tokens": 0, "latencyMsSum": 0, "errors": 0}


class PostgresOpsStore:
    def __init__(self, url: str) -> None:
        self.backend = "postgres"
        self._db = PgRunner(url)
        try:
            self._db.run(ensure_schema)
        except Exception:
            self._db.close()
            raise

    def close(self) -> None:
        self._db.close()

    def _run(self, fn):
        return self._db.run(fn)

    def apply_policies(self, directory: KeyDirectory) -> None:
        for row in self.list_projects():
            directory.upsert_policy(
                ProjectPolicy(
                    project_id=row["projectId"],
                    rate_limit_per_min=int(row["rateLimitPerMin"]),
                    token_quota=int(row["tokenQuota"]),
                )
            )

    def project(self, project_id: str) -> dict | None:
        def read(conn):
            row = conn.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
            return _project(row) if row else None

        return self._run(read)

    def list_projects(self) -> list[dict]:
        def read(conn):
            rows = conn.execute("SELECT * FROM projects ORDER BY id").fetchall()
            return [_project(row) for row in rows]

        return self._run(read)

    def create_project(self, project_id: str, name: str, rate_limit_per_min: int, token_quota: int) -> dict:
        if not valid_project_id(project_id):
            raise ValueError(f"Invalid project_id {project_id!r}")
        if rate_limit_per_min < 1 or token_quota < 1:
            raise ValueError("rateLimitPerMin and tokenQuota must be >= 1")
        cleaned = _clean_name(name, fallback=project_id)
        created = datetime.now(timezone.utc)

        def write(conn):
            existing = conn.execute("SELECT id FROM projects WHERE id = %s", (project_id,)).fetchone()
            if existing is not None:
                raise ValueError(f"Project {project_id} already exists")
            conn.execute(
                """
                INSERT INTO projects (id, name, status, quota_config, source, created_at)
                VALUES (%s, %s, 'active', %s, 'store', %s)
                """,
                (
                    project_id,
                    cleaned,
                    jsonb({"rateLimitPerMin": rate_limit_per_min, "tokenQuota": token_quota}),
                    created,
                ),
            )
            row = conn.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
            return _project(row)

        return self._run(write)

    def update_project(
        self,
        project_id: str,
        *,
        name: str | None = None,
        rate_limit_per_min: int | None = None,
        token_quota: int | None = None,
    ) -> dict | None:
        if rate_limit_per_min is not None and rate_limit_per_min < 1:
            raise ValueError("rateLimitPerMin must be >= 1")
        if token_quota is not None and token_quota < 1:
            raise ValueError("tokenQuota must be >= 1")
        cleaned = _clean_name(name, fallback=project_id) if name is not None else None

        def write(conn):
            current = conn.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
            if current is None:
                return None
            quota = dict(current["quota_config"])
            next_name = cleaned if cleaned is not None else current["name"]
            if rate_limit_per_min is not None:
                quota["rateLimitPerMin"] = rate_limit_per_min
            if token_quota is not None:
                quota["tokenQuota"] = token_quota
            conn.execute(
                "UPDATE projects SET name = %s, quota_config = %s WHERE id = %s",
                (next_name, jsonb(quota), project_id),
            )
            if rate_limit_per_min is not None:
                conn.execute(
                    "UPDATE api_keys SET rate_limit = %s WHERE project_id = %s",
                    (rate_limit_per_min, project_id),
                )
            row = conn.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
            return _project(row)

        return self._run(write)

    def issue_key(self, project_id: str, name: str, scopes: list[str]) -> tuple[dict, str]:
        """Returns the public record and the raw key. The raw key is not stored."""
        normalized = _normalize_scopes(scopes)
        secret = "ak_" + secrets.token_urlsafe(24)
        digest = hashlib.sha256(secret.encode("utf-8")).hexdigest()
        key_id = "k_" + uuid.uuid4().hex[:12]
        created = datetime.now(timezone.utc)
        label = _clean_name(name, fallback="key")

        def write(conn):
            project = conn.execute("SELECT quota_config FROM projects WHERE id = %s", (project_id,)).fetchone()
            if project is None:
                raise KeyError(project_id)
            if conn.execute("SELECT key_id FROM api_keys WHERE key_hash = %s", (digest,)).fetchone():
                raise ValueError("Duplicate API key")
            rate_limit = int(project["quota_config"]["rateLimitPerMin"])
            conn.execute(
                """
                INSERT INTO api_keys (
                    key_id, project_id, name, prefix, key_hash, scopes,
                    rate_limit, expires_at, created_at, revoked_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, NULL, %s, NULL)
                """,
                (key_id, project_id, label, secret[:8], digest, jsonb(normalized), rate_limit, created),
            )
            row = conn.execute("SELECT * FROM api_keys WHERE key_id = %s", (key_id,)).fetchone()
            return _key(row), secret

        return self._run(write)

    def list_keys(self, project_id: str) -> list[dict]:
        def read(conn):
            rows = conn.execute(
                "SELECT * FROM api_keys WHERE project_id = %s ORDER BY created_at, key_id",
                (project_id,),
            ).fetchall()
            return [_key(row) for row in rows]

        return self._run(read)

    def revoke_key(self, project_id: str, key_id: str) -> dict | None:
        def write(conn):
            row = conn.execute(
                "SELECT * FROM api_keys WHERE key_id = %s AND project_id = %s",
                (key_id, project_id),
            ).fetchone()
            if row is None:
                return None
            if row["revoked_at"] is None:
                conn.execute(
                    "UPDATE api_keys SET revoked_at = %s WHERE key_id = %s",
                    (datetime.now(timezone.utc), key_id),
                )
                row = conn.execute("SELECT * FROM api_keys WHERE key_id = %s", (key_id,)).fetchone()
            return _key(row)

        return self._run(write)

    def key_by_hash(self, digest: str) -> dict | None:
        def read(conn):
            row = conn.execute("SELECT * FROM api_keys WHERE key_hash = %s", (digest,)).fetchone()
            return _key(row) if row else None

        return self._run(read)

    def record_call(self, event: dict) -> dict:
        row_id = "a_" + uuid.uuid4().hex[:12]
        created = datetime.now(timezone.utc)
        record = {
            "id": row_id,
            "projectId": event["projectId"],
            "keyId": event.get("keyId"),
            "method": event["method"],
            "path": event["path"],
            "status": int(event["status"]),
            "latencyMs": int(event["latencyMs"]),
            "tokens": int(event["tokens"]),
            "input": str(event.get("input") or "")[:1500],
            "output": str(event.get("output") or "")[:1500],
            "error": event.get("error"),
            "createdAt": isoformat_z(created),
        }

        def write(conn):
            conn.execute(
                """
                INSERT INTO usage_logs (
                    id, project_id, key_id, method, path, status, latency_ms, tokens, error, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    record["id"],
                    record["projectId"],
                    record["keyId"],
                    record["method"],
                    record["path"],
                    record["status"],
                    record["latencyMs"],
                    record["tokens"],
                    record["error"],
                    created,
                ),
            )
            conn.execute(
                """
                INSERT INTO audit_logs (
                    id, project_id, key_id, method, path, status, latency_ms, tokens,
                    input_preview, output_preview, error, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    record["id"],
                    record["projectId"],
                    record["keyId"],
                    record["method"],
                    record["path"],
                    record["status"],
                    record["latencyMs"],
                    record["tokens"],
                    record["input"],
                    record["output"],
                    record["error"],
                    created,
                ),
            )
            conn.execute(
                """
                DELETE FROM audit_logs
                WHERE id IN (
                    SELECT id FROM audit_logs
                    ORDER BY created_at DESC, id DESC
                    OFFSET %s
                )
                """,
                (AUDIT_CAP,),
            )
            return dict(record)

        return self._run(write)

    def list_audit(self, project_id: str | None, limit: int) -> list[dict]:
        def read(conn):
            if project_id:
                rows = conn.execute(
                    """
                    SELECT * FROM audit_logs
                    WHERE project_id = %s
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (project_id, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM audit_logs
                    ORDER BY created_at DESC, id DESC
                    LIMIT %s
                    """,
                    (limit,),
                ).fetchall()
            return [_audit(row) for row in rows]

        return self._run(read)

    def usage(self, project_id: str | None) -> list[dict]:
        def read(conn):
            if project_id:
                rows = conn.execute(
                    """
                    SELECT project_id,
                           COUNT(*)::int AS requests,
                           COALESCE(SUM(tokens), 0)::int AS tokens,
                           COALESCE(SUM(latency_ms), 0)::int AS latency_ms_sum,
                           COALESCE(SUM(CASE WHEN status >= 400 THEN 1 ELSE 0 END), 0)::int AS errors
                    FROM usage_logs
                    WHERE project_id = %s
                    GROUP BY project_id
                    """,
                    (project_id,),
                ).fetchall()
                found = {_usage(row)["projectId"]: _usage(row) for row in rows}
                return [found.get(project_id, {"projectId": project_id, **_public_zero()})]
            rows = conn.execute(
                """
                SELECT project_id,
                       COUNT(*)::int AS requests,
                       COALESCE(SUM(tokens), 0)::int AS tokens,
                       COALESCE(SUM(latency_ms), 0)::int AS latency_ms_sum,
                       COALESCE(SUM(CASE WHEN status >= 400 THEN 1 ELSE 0 END), 0)::int AS errors
                FROM usage_logs
                GROUP BY project_id
                ORDER BY project_id
                """
            ).fetchall()
            return [_usage(row) for row in rows]

        return self._run(read)

    def rebuild_control_state(self) -> None:
        """Spent quota becomes SUM(usage_logs.tokens). In-flight slots die with the process."""

        def write(conn):
            conn.execute(
                """
                INSERT INTO project_controls (project_id, tokens_used)
                SELECT project_id, COALESCE(SUM(tokens), 0)::int
                FROM usage_logs
                GROUP BY project_id
                ON CONFLICT (project_id) DO UPDATE
                SET tokens_used = EXCLUDED.tokens_used,
                    inflight = 0,
                    probe = FALSE
                """
            )
            conn.execute(
                """
                UPDATE project_controls
                SET tokens_used = 0,
                    inflight = 0,
                    probe = FALSE
                WHERE NOT EXISTS (
                    SELECT 1 FROM usage_logs
                    WHERE usage_logs.project_id = project_controls.project_id
                )
                """
            )

        self._run(write)

    def mutate_control(self, project_id: str, step):
        """Read-modify-write one project's rate window and breaker under a row lock."""

        def write(conn):
            conn.execute(
                """
                INSERT INTO project_controls (project_id) VALUES (%s)
                ON CONFLICT (project_id) DO NOTHING
                """,
                (project_id,),
            )
            row = conn.execute(
                "SELECT * FROM project_controls WHERE project_id = %s FOR UPDATE",
                (project_id,),
            ).fetchone()
            updated, extra = step(runtime_from_row(row))
            values = control_values(updated)
            values["project_id"] = project_id
            conn.execute(
                """
                UPDATE project_controls SET
                    tokens_used = %(tokens_used)s,
                    window_start = %(window_start)s,
                    window_count = %(window_count)s,
                    inflight = %(inflight)s,
                    failures = %(failures)s,
                    state = %(state)s,
                    opened_at = %(opened_at)s,
                    probe = %(probe)s
                WHERE project_id = %(project_id)s
                """,
                values,
            )
            return extra

        return self._run(write)

    def report_gpu(self, worker_id: str, gpu: dict | None, detail: str | None) -> dict:
        reported_at = datetime.now(timezone.utc)
        row = {
            "workerId": worker_id,
            "gpu": gpu,
            "reportedAt": isoformat_z(reported_at),
            "detail": detail,
        }

        def write(conn):
            conn.execute(
                """
                INSERT INTO gpu_reports (worker_id, gpu, detail, reported_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (worker_id) DO UPDATE SET
                    gpu = EXCLUDED.gpu,
                    detail = EXCLUDED.detail,
                    reported_at = EXCLUDED.reported_at
                """,
                (worker_id, jsonb(gpu) if gpu is not None else None, detail, reported_at),
            )
            return dict(row)

        return self._run(write)

    def add_stream_source(self, row: dict) -> dict:
        def write(conn):
            conn.execute(
                """
                INSERT INTO stream_sources (source_id, project_id, name, kind, url, created_at)
                VALUES (%s, %s, %s, %s, %s, %s)
                """,
                (
                    row["source_id"],
                    row["project_id"],
                    row["name"],
                    row["kind"],
                    row["url"],
                    parse_ts(row["created_at"]),
                ),
            )
            return dict(row)

        return self._run(write)

    def get_stream_source(self, project_id: str, source_id: str) -> dict | None:
        def read(conn):
            found = conn.execute(
                "SELECT * FROM stream_sources WHERE source_id = %s AND project_id = %s",
                (source_id, project_id),
            ).fetchone()
            return _stream_row(found) if found else None

        return self._run(read)

    def list_stream_sources(self, project_id: str) -> list[dict]:
        def read(conn):
            rows = conn.execute(
                "SELECT * FROM stream_sources WHERE project_id = %s ORDER BY created_at, source_id",
                (project_id,),
            ).fetchall()
            return [_stream_row(row) for row in rows]

        return self._run(read)

    def put_guardrail_eval(self, project_id: str, model_key: str, version: str, record: dict) -> None:
        def write(conn):
            conn.execute(
                """
                INSERT INTO guardrail_evals (project_id, model_key, version, record, updated_at)
                VALUES (%s, %s, %s, %s, NOW())
                ON CONFLICT (project_id, model_key, version) DO UPDATE SET
                    record = EXCLUDED.record,
                    updated_at = NOW()
                """,
                (project_id, model_key, version, jsonb(record)),
            )

        self._run(write)

    def list_provider_keys(self) -> list[dict]:
        def read(conn):
            rows = conn.execute("SELECT * FROM provider_keys").fetchall()
            return sorted((_provider_key_row(row) for row in rows), key=provider_key_order)

        return self._run(read)

    def add_provider_key(self, row: dict) -> dict:
        def write(conn):
            found = conn.execute(
                """
                INSERT INTO provider_keys (key_id, provider, label, ciphertext, last4, priority, enabled,
                                           created_at, updated_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING *
                """,
                (
                    row["keyId"],
                    row["provider"],
                    row["label"],
                    row["ciphertext"],
                    row["last4"],
                    int(row["priority"]),
                    bool(row["enabled"]),
                    parse_ts(row["createdAt"]),
                    parse_ts(row["updatedAt"]),
                ),
            ).fetchone()
            return _provider_key_row(found)

        return self._run(write)

    def update_provider_key(self, key_id: str, changes: dict) -> dict | None:
        sets: list[str] = []
        values: list = []
        for name, value in changes.items():
            column = _PROVIDER_KEY_COLUMNS.get(name)
            if column is None:
                continue
            sets.append(f"{column} = %s")
            values.append(parse_ts(value) if name == "lastTestedAt" and value else value)

        def write(conn):
            found = conn.execute(
                f"UPDATE provider_keys SET {', '.join([*sets, 'updated_at = NOW()'])} "
                "WHERE key_id = %s RETURNING *",
                (*values, key_id),
            ).fetchone()
            return _provider_key_row(found) if found else None

        return self._run(write)

    def delete_provider_key(self, key_id: str) -> dict | None:
        def write(conn):
            found = conn.execute("DELETE FROM provider_keys WHERE key_id = %s RETURNING *", (key_id,)).fetchone()
            return _provider_key_row(found) if found else None

        return self._run(write)

    def get_guardrail_eval(self, project_id: str, model_key: str, version: str) -> dict | None:
        def read(conn):
            found = conn.execute(
                "SELECT record FROM guardrail_evals WHERE project_id = %s AND model_key = %s AND version = %s",
                (project_id, model_key, version),
            ).fetchone()
            return dict(found["record"]) if found else None

        return self._run(read)

    def gpu_snapshot(self) -> dict:
        def read(conn):
            rows = conn.execute(
                "SELECT worker_id, gpu, detail, reported_at FROM gpu_reports ORDER BY worker_id"
            ).fetchall()
            reported = [
                {
                    "workerId": row["worker_id"],
                    "gpu": row["gpu"],
                    "reportedAt": isoformat_z(row["reported_at"]),
                    "detail": row["detail"],
                }
                for row in rows
            ]
            return assemble_gpu_snapshot(reported)

        return self._run(read)

    def add_image(
        self,
        *,
        project_id: str,
        kind: str,
        label: str,
        filename: str,
        content_type: str,
        sha256: str,
        storage_uri: str,
        size: int,
    ) -> dict:
        row = _new_image(
            project_id=project_id,
            kind=kind,
            label=label,
            filename=filename,
            content_type=content_type,
            sha256=sha256,
            storage_uri=storage_uri,
            size=size,
        )

        def write(conn):
            existing = conn.execute("SELECT id FROM projects WHERE id = %s", (project_id,)).fetchone()
            if existing is None:
                raise ValueError(f"Project {project_id} is not in the ops store")
            owned = conn.execute(
                "SELECT COUNT(*) AS n FROM media_images WHERE project_id = %s",
                (project_id,),
            ).fetchone()
            if int(owned["n"]) >= MEDIA_CAP:
                raise ValueError(f"Project {project_id} already has {MEDIA_CAP} images")
            conn.execute(
                """
                INSERT INTO media_images (
                    image_id, project_id, kind, label, filename, content_type,
                    sha256, storage_uri, size_bytes, created_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    row["imageId"],
                    project_id,
                    row["kind"],
                    row["label"],
                    row["filename"],
                    row["contentType"],
                    row["sha256"],
                    row["storageUri"],
                    row["bytes"],
                    parse_ts(row["createdAt"]),
                ),
            )
            stored = conn.execute(
                "SELECT * FROM media_images WHERE image_id = %s",
                (row["imageId"],),
            ).fetchone()
            return _image(stored)

        return self._run(write)

    def list_images(self, project_id: str, kind: str | None) -> list[dict]:
        def read(conn):
            if kind:
                rows = conn.execute(
                    """
                    SELECT * FROM media_images
                    WHERE project_id = %s AND kind = %s
                    ORDER BY created_at DESC
                    """,
                    (project_id, kind),
                ).fetchall()
            else:
                rows = conn.execute(
                    """
                    SELECT * FROM media_images
                    WHERE project_id = %s
                    ORDER BY created_at DESC
                    """,
                    (project_id,),
                ).fetchall()
            return [_image(row) for row in rows]

        return self._run(read)

    def get_image(self, image_id: str, project_id: str) -> dict | None:
        def read(conn):
            row = conn.execute(
                "SELECT * FROM media_images WHERE image_id = %s AND project_id = %s",
                (image_id, project_id),
            ).fetchone()
            return _image(row) if row else None

        return self._run(read)

    def delete_image(self, image_id: str, project_id: str) -> dict | None:
        def write(conn):
            row = conn.execute(
                "SELECT * FROM media_images WHERE image_id = %s AND project_id = %s",
                (image_id, project_id),
            ).fetchone()
            if row is None:
                return None
            conn.execute(
                "DELETE FROM media_images WHERE image_id = %s AND project_id = %s",
                (image_id, project_id),
            )
            return _image(row)

        return self._run(write)

    def contains_secret(self, secret: str) -> bool:
        """True when a raw key leaked into a Postgres column. Tests use this."""
        if not secret:
            return False
        needle = secret

        def read(conn):
            found = conn.execute(
                """
                SELECT
                    EXISTS (
                        SELECT 1 FROM projects
                        WHERE strpos(name, %(s)s) > 0
                           OR strpos(status, %(s)s) > 0
                           OR strpos(quota_config::text, %(s)s) > 0
                           OR strpos(source, %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM api_keys
                        WHERE strpos(name, %(s)s) > 0
                           OR strpos(prefix, %(s)s) > 0
                           OR strpos(key_hash, %(s)s) > 0
                           OR strpos(scopes::text, %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM usage_logs
                        WHERE strpos(method, %(s)s) > 0
                           OR strpos(path, %(s)s) > 0
                           OR strpos(COALESCE(error, ''), %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM audit_logs
                        WHERE strpos(input_preview, %(s)s) > 0
                           OR strpos(output_preview, %(s)s) > 0
                           OR strpos(COALESCE(error, ''), %(s)s) > 0
                           OR strpos(path, %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM media_images
                        WHERE strpos(label, %(s)s) > 0
                           OR strpos(filename, %(s)s) > 0
                           OR strpos(storage_uri, %(s)s) > 0
                           OR strpos(sha256, %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM jobs
                        WHERE strpos(payload::text, %(s)s) > 0
                           OR strpos(COALESCE(result::text, ''), %(s)s) > 0
                           OR strpos(COALESCE(error, ''), %(s)s) > 0
                           OR strpos(COALESCE(webhook_url, ''), %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM gpu_reports
                        WHERE strpos(COALESCE(gpu::text, ''), %(s)s) > 0
                           OR strpos(COALESCE(detail, ''), %(s)s) > 0
                           OR strpos(worker_id, %(s)s) > 0
                    )
                    OR EXISTS (
                        SELECT 1 FROM project_controls
                        WHERE strpos(project_id, %(s)s) > 0
                           OR strpos(state, %(s)s) > 0
                    )
                AS leaked
                """,
                {"s": needle},
            ).fetchone()
            return bool(found["leaked"])

        return self._run(read)


def _project(row: dict) -> dict:
    quota = row["quota_config"] or {}
    return {
        "projectId": row["id"],
        "name": row["name"],
        "status": row["status"],
        "rateLimitPerMin": int(quota["rateLimitPerMin"]),
        "tokenQuota": int(quota["tokenQuota"]),
        "createdAt": isoformat_z(row["created_at"]),
        "source": row["source"],
    }


def _key(row: dict) -> dict:
    scopes = row["scopes"] or []
    expires = row["expires_at"]
    revoked = row["revoked_at"]
    view = {
        "keyId": row["key_id"],
        "projectId": row["project_id"],
        "name": row["name"],
        "prefix": row["prefix"],
        "keyHash": row["key_hash"],
        "scopes": list(scopes),
        "rateLimit": int(row["rate_limit"]) if row["rate_limit"] is not None else None,
        "expiresAt": isoformat_z(expires),
        "createdAt": isoformat_z(row["created_at"]),
        "revokedAt": isoformat_z(revoked),
    }
    if expires is not None and revoked is None:
        moment = expires if isinstance(expires, datetime) else None
        if moment is not None:
            if moment.tzinfo is None:
                moment = moment.replace(tzinfo=timezone.utc)
            if moment <= datetime.now(timezone.utc):
                view["revokedAt"] = isoformat_z(moment)
    return view


def _audit(row: dict) -> dict:
    return {
        "id": row["id"],
        "projectId": row["project_id"],
        "keyId": row["key_id"],
        "method": row["method"],
        "path": row["path"],
        "status": int(row["status"]),
        "latencyMs": int(row["latency_ms"]),
        "tokens": int(row["tokens"]),
        "input": row["input_preview"],
        "output": row["output_preview"],
        "error": row["error"],
        "createdAt": isoformat_z(row["created_at"]),
    }


def _usage(row: dict) -> dict:
    count = int(row["requests"])
    avg = round(int(row["latency_ms_sum"]) / count, 1) if count else 0
    return {
        "projectId": row["project_id"],
        "requests": count,
        "tokens": int(row["tokens"]),
        "avgLatencyMs": avg,
        "errors": int(row["errors"]),
    }


def _image(row: dict) -> dict:
    return {
        "imageId": row["image_id"],
        "projectId": row["project_id"],
        "kind": row["kind"],
        "label": row["label"] or "",
        "filename": row["filename"],
        "contentType": row["content_type"],
        "sha256": row["sha256"],
        "storageUri": row["storage_uri"],
        "bytes": int(row["size_bytes"]),
        "createdAt": isoformat_z(row["created_at"]),
    }


def _public_zero() -> dict:
    return {
        "requests": _ZERO_USAGE["requests"],
        "tokens": _ZERO_USAGE["tokens"],
        "avgLatencyMs": 0,
        "errors": _ZERO_USAGE["errors"],
    }


_PROVIDER_KEY_COLUMNS = {
    "label": "label",
    "ciphertext": "ciphertext",
    "last4": "last4",
    "priority": "priority",
    "enabled": "enabled",
    "lastTestStatus": "last_test_status",
    "lastTestOk": "last_test_ok",
    "lastTestedAt": "last_tested_at",
}


def _provider_key_row(row) -> dict:
    return {
        "keyId": row["key_id"],
        "provider": row["provider"],
        "label": row["label"],
        "ciphertext": row["ciphertext"],
        "last4": row["last4"],
        "priority": int(row["priority"]),
        "enabled": bool(row["enabled"]),
        "lastTestStatus": row["last_test_status"],
        "lastTestOk": row["last_test_ok"],
        "lastTestedAt": isoformat_z(row["last_tested_at"]),
        "createdAt": isoformat_z(row["created_at"]),
        "updatedAt": isoformat_z(row["updated_at"]),
    }


def _stream_row(row) -> dict:
    return {
        "source_id": row["source_id"],
        "project_id": row["project_id"],
        "name": row["name"],
        "kind": row["kind"],
        "url": row["url"],
        "created_at": isoformat_z(row["created_at"]),
    }
