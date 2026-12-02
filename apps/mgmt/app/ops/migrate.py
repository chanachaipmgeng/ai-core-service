"""Versioned migrations for the Postgres ops store (ADR-018).

Files live in ``app/ops/migrations`` as ``NNNN_name.sql`` and run in order, once each.
``schema_migrations`` records version, name, and a sha256 of the file. Rules:

- a file that was applied must not change (checksum mismatch stops startup)
- a version in the database with no file means the code is older than the database (stop)
- each migration runs in its own transaction with its ``schema_migrations`` row
- ``pg_advisory_lock`` serializes replicas that start at the same time

``OPS_AUTO_MIGRATE=true`` (default) applies pending files at startup. With ``false`` startup
only checks, and an operator runs::

    PYTHONPATH=apps/mgmt python -m app.ops.migrate up      # apply
    PYTHONPATH=apps/mgmt python -m app.ops.migrate status  # list applied / pending
"""

from __future__ import annotations

import hashlib
import re
import sys
from dataclasses import dataclass
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).with_name("migrations")
# Optional track: applied only with RAG_VECTOR_BACKEND=pgvector (needs the vector extension).
# Versions start at 1001 so they never collide with the core track.
PGVECTOR_DIR = Path(__file__).with_name("migrations_pgvector")
_FILE = re.compile(r"^(\d{4})_([a-z0-9_]+)\.sql$")
# Arbitrary constant shared by every BFF replica: "aicore01" as an int64.
ADVISORY_LOCK_ID = 0x61_69_63_6F_72_65_30_31


class MigrationError(RuntimeError):
    pass


@dataclass(frozen=True)
class Migration:
    version: int
    name: str
    sql: str
    checksum: str


def discover(directory: Path = MIGRATIONS_DIR) -> list[Migration]:
    found: list[Migration] = []
    seen: set[int] = set()
    for path in sorted(directory.glob("*.sql")):
        match = _FILE.match(path.name)
        if not match:
            raise MigrationError(f"Migration file name must be NNNN_name.sql: {path.name}")
        version = int(match.group(1))
        if version in seen:
            raise MigrationError(f"Duplicate migration version {version:04d}")
        seen.add(version)
        # Normalize line endings so a Windows checkout has the same checksum.
        sql = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        checksum = hashlib.sha256(sql.encode("utf-8")).hexdigest()
        found.append(Migration(version, match.group(2), sql, checksum))
    return found


_LEDGER = """
CREATE TABLE IF NOT EXISTS schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    checksum TEXT NOT NULL,
    applied_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
)
"""


def _applied(conn) -> dict[int, dict]:
    conn.execute(_LEDGER)
    rows = conn.execute("SELECT version, name, checksum FROM schema_migrations ORDER BY version").fetchall()
    result: dict[int, dict] = {}
    for row in rows:
        record = row if isinstance(row, dict) else {"version": row[0], "name": row[1], "checksum": row[2]}
        result[int(record["version"])] = record
    return result


def plan(
    conn, migrations: list[Migration] | None = None, known: list[Migration] | None = None
) -> list[Migration]:
    """Pending migrations after verifying the ones already applied. Raises MigrationError.

    ``known`` adds files that this code ships but is not applying now (an optional track that is
    off), so a database where they ran is not mistaken for a newer schema.
    """
    migrations = discover() if migrations is None else migrations
    applied = _applied(conn)
    by_version = {m.version: m for m in [*(known or []), *migrations]}
    unknown = sorted(set(applied) - set(by_version))
    if unknown:
        raise MigrationError(
            "Database has migrations this code does not know: "
            + ", ".join(f"{v:04d}" for v in unknown)
            + ". Deploy the newer code or restore the database."
        )
    for version, record in applied.items():
        if record["checksum"] != by_version[version].checksum:
            raise MigrationError(
                f"Migration {version:04d}_{by_version[version].name} changed after it was applied. "
                "Add a new migration instead of editing an applied one."
            )
    return [m for m in migrations if m.version not in applied]


def selected(rag_vector_backend: str | None) -> tuple[list[Migration], list[Migration]]:
    """(files to apply, every file this code knows) for the configured features."""
    core = discover()
    vector = discover(PGVECTOR_DIR)
    if (rag_vector_backend or "").strip().lower() == "pgvector":
        return [*core, *vector], [*core, *vector]
    return core, [*core, *vector]


def migrate(conn, migrations: list[Migration] | None = None, known: list[Migration] | None = None) -> list[int]:
    """Apply pending migrations under an advisory lock. Returns the versions applied."""
    conn.commit()
    conn.execute("SELECT pg_advisory_lock(%s)", (ADVISORY_LOCK_ID,))
    conn.commit()
    done: list[int] = []
    try:
        for migration in plan(conn, migrations, known):
            conn.commit()
            try:
                conn.execute(migration.sql)
                conn.execute(
                    "INSERT INTO schema_migrations (version, name, checksum) VALUES (%s, %s, %s)",
                    (migration.version, migration.name, migration.checksum),
                )
                conn.commit()
            except Exception as exc:
                conn.rollback()
                raise MigrationError(
                    f"Migration {migration.version:04d}_{migration.name} failed: {exc}"
                ) from exc
            done.append(migration.version)
        conn.commit()
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (ADVISORY_LOCK_ID,))
        conn.commit()
    return done


def check(conn, migrations: list[Migration] | None = None, known: list[Migration] | None = None) -> None:
    """Startup check when auto-migrate is off: raise when anything is pending."""
    pending = plan(conn, migrations, known)
    conn.commit()
    if pending:
        names = ", ".join(f"{m.version:04d}_{m.name}" for m in pending)
        raise MigrationError(
            f"Pending ops-store migrations: {names}. Run `python -m app.ops.migrate up` "
            "or set OPS_AUTO_MIGRATE=true."
        )


def main(argv: list[str] | None = None) -> int:
    from app.core.settings import get_settings
    from app.ops.pg import connect

    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "status"
    if command not in {"up", "status"}:
        print("usage: python -m app.ops.migrate [up|status]", file=sys.stderr)
        return 2
    settings = get_settings()
    apply, known = selected(settings.rag_vector_backend)
    url = settings.ops_database_url.strip()
    if not url:
        print("OPS_DATABASE_URL is empty", file=sys.stderr)
        return 2
    conn = connect(url)
    try:
        if command == "up":
            applied = migrate(conn, apply, known)
            print("applied: " + (", ".join(f"{v:04d}" for v in applied) or "nothing (up to date)"))
            return 0
        pending = {m.version for m in plan(conn, apply, known)}
        conn.commit()
        for m in apply:
            state = "pending" if m.version in pending else "applied"
            print(f"{m.version:04d}_{m.name}: {state}")
        return 0
    except MigrationError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
