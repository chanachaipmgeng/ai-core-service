"""In-process job queue whose rows live in Postgres.

Selected when ``JOB_QUEUE_BACKEND=memory`` and ``OPS_STORE_BACKEND=postgres``.
The BFF lifespan still runs the single worker. ``JOB_QUEUE_BACKEND=redis`` does
not write this table. A restart requeues queued and running jobs for that one
worker. Do not point two BFF processes at this table with the memory queue.
"""

from __future__ import annotations

import asyncio
import threading

from app.jobs.models import ACTIVE_STATUSES, TERMINAL_STATUSES, Job
from app.jobs.queue import DuplicateIdempotencyKey, schedule_put
from app.ops.pg import connect, isoformat_z, jsonb, parse_ts
from app.ops.schema import ensure_schema


class PostgresJobQueue:
    def __init__(self, url: str) -> None:
        self._lock = threading.Lock()
        self._pending: asyncio.Queue[str] = asyncio.Queue()
        self._conn = connect(url)
        try:
            ensure_schema(self._conn)
            self._recover_locked()
        except Exception:
            self._conn.close()
            raise

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _recover_locked(self) -> None:
        """Caller holds no lock. Used only from ``__init__`` before the worker starts."""
        self._conn.execute(
            """
            UPDATE jobs
            SET status = 'queued', worker_active = FALSE, updated_at = NOW()
            WHERE status = 'running'
            """
        )
        rows = self._conn.execute(
            "SELECT job_id FROM jobs WHERE status = 'queued' ORDER BY created_at, job_id"
        ).fetchall()
        self._conn.commit()
        for row in rows:
            self._pending.put_nowait(row["job_id"])

    def _run(self, fn):
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Postgres job queue is closed")
            try:
                result = fn(self._conn)
                self._conn.commit()
                return result
            except Exception:
                self._conn.rollback()
                raise

    async def enqueue(self, job: Job, *, max_active: int | None = None) -> bool:
        def write(conn) -> bool:
            if max_active is not None and _count_active(conn, job.project_id) >= max_active:
                return False
            _insert(conn, job)
            return True

        try:
            accepted = self._run(write)
        except Exception as exc:
            if job.idempotency_key and type(exc).__name__ == "UniqueViolation":
                raise DuplicateIdempotencyKey(job.idempotency_key) from exc
            raise
        if accepted:
            await self._pending.put(job.job_id)
        return accepted

    async def get(self, job_id: str) -> Job | None:
        def read(conn):
            row = conn.execute("SELECT * FROM jobs WHERE job_id = %s", (job_id,)).fetchone()
            return _job(row).snapshot() if row else None

        return self._run(read)

    async def save(self, job: Job) -> None:
        def write(conn) -> None:
            conn.execute(
                """
                UPDATE jobs
                SET status = %s,
                    payload = %s,
                    webhook_url = %s,
                    result = %s,
                    error = %s,
                    updated_at = %s,
                    webhook_sent = %s,
                    worker_active = %s,
                    attempts = %s,
                    max_attempts = %s,
                    next_attempt_at = %s,
                    dead_letter = %s
                WHERE job_id = %s
                """,
                (
                    job.status,
                    jsonb(job.payload),
                    job.webhook_url,
                    jsonb(job.result) if job.result is not None else None,
                    job.error,
                    parse_ts(job.updated_at),
                    job.webhook_sent,
                    job.worker_active,
                    job.attempts,
                    job.max_attempts,
                    parse_ts(job.next_attempt_at) if job.next_attempt_at else None,
                    job.dead_letter,
                    job.job_id,
                ),
            )

        self._run(write)

    async def claim_next(self) -> Job | None:
        try:
            job_id = await asyncio.wait_for(self._pending.get(), timeout=0.2)
        except TimeoutError:
            return None

        def read(conn):
            row = conn.execute("SELECT * FROM jobs WHERE job_id = %s", (job_id,)).fetchone()
            if row is None or row["status"] in TERMINAL_STATUSES:
                return None
            return _job(row)

        return self._run(read)

    async def count_active(self, project_id: str) -> int:
        return self._run(lambda conn: _count_active(conn, project_id))

    async def requeue(self, job: Job, delay_seconds: float) -> None:
        await self.save(job)
        schedule_put(self._pending, job.job_id, delay_seconds)

    async def find_idempotent(self, project_id: str, key: str) -> Job | None:
        def read(conn):
            row = conn.execute(
                "SELECT * FROM jobs WHERE project_id = %s AND idempotency_key = %s",
                (project_id, key),
            ).fetchone()
            return _job(row).snapshot() if row else None

        return self._run(read)

    async def list_dead_letter(self, project_id: str | None, limit: int) -> list[Job]:
        def read(conn):
            if project_id is None:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE dead_letter ORDER BY updated_at DESC LIMIT %s", (limit,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM jobs WHERE dead_letter AND project_id = %s ORDER BY updated_at DESC LIMIT %s",
                    (project_id, limit),
                ).fetchall()
            return [_job(row) for row in rows]

        return self._run(read)


def _count_active(conn, project_id: str) -> int:
    statuses = list(ACTIVE_STATUSES)
    placeholders = ", ".join(["%s"] * len(statuses))
    row = conn.execute(
        f"""
        SELECT COUNT(*)::int AS n FROM jobs
        WHERE project_id = %s AND status IN ({placeholders})
        """,
        (project_id, *statuses),
    ).fetchone()
    return int(row["n"])


def _insert(conn, job: Job) -> None:
    conn.execute(
        """
        INSERT INTO jobs (
            job_id, project_id, type, status, payload, webhook_url, result, error,
            created_at, updated_at, webhook_sent, worker_active,
            attempts, max_attempts, next_attempt_at, dead_letter, idempotency_key, request_hash
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            job.job_id,
            job.project_id,
            job.type,
            job.status,
            jsonb(job.payload),
            job.webhook_url,
            jsonb(job.result) if job.result is not None else None,
            job.error,
            parse_ts(job.created_at),
            parse_ts(job.updated_at),
            job.webhook_sent,
            job.worker_active,
            job.attempts,
            job.max_attempts,
            parse_ts(job.next_attempt_at) if job.next_attempt_at else None,
            job.dead_letter,
            job.idempotency_key,
            job.request_hash,
        ),
    )


def _job(row: dict) -> Job:
    return Job(
        job_id=row["job_id"],
        project_id=row["project_id"],
        type=row["type"],
        status=row["status"],
        payload=dict(row["payload"] or {}),
        webhook_url=row["webhook_url"],
        result=dict(row["result"]) if isinstance(row["result"], dict) else row["result"],
        error=row["error"],
        created_at=isoformat_z(row["created_at"]) or "",
        updated_at=isoformat_z(row["updated_at"]) or "",
        webhook_sent=bool(row["webhook_sent"]),
        worker_active=bool(row["worker_active"]),
        attempts=int(row.get("attempts") or 0),
        max_attempts=int(row.get("max_attempts") or 1),
        next_attempt_at=isoformat_z(row.get("next_attempt_at")),
        dead_letter=bool(row.get("dead_letter")),
        idempotency_key=row.get("idempotency_key"),
        request_hash=row.get("request_hash"),
    )
