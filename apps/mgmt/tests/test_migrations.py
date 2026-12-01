"""Versioned ops-store migrations (ADR-018). Needs Postgres; skips like test_ops_postgres."""

from __future__ import annotations

import os
import uuid
from pathlib import Path
from typing import Iterator

import pytest

from app.ops.migrate import Migration, MigrationError, check, discover, migrate, plan

_DEFAULT_URL = "postgresql://ai_core:ai_core@127.0.0.1:5432/ai_core"


def test_files_are_numbered_and_unique():
    migrations = discover()
    versions = [m.version for m in migrations]
    assert versions == sorted(versions)
    assert versions[0] == 1
    assert versions == list(range(1, len(versions) + 1)), "keep versions contiguous"


def test_bad_file_names_are_refused(tmp_path: Path):
    (tmp_path / "1_bad.sql").write_text("SELECT 1;")
    with pytest.raises(MigrationError):
        discover(tmp_path)


def test_crlf_checkout_has_the_same_checksum(tmp_path: Path):
    (tmp_path / "0001_a.sql").write_bytes(b"SELECT 1;\nSELECT 2;\n")
    lf = discover(tmp_path)[0].checksum
    (tmp_path / "0001_a.sql").write_bytes(b"SELECT 1;\r\nSELECT 2;\r\n")
    assert discover(tmp_path)[0].checksum == lf


@pytest.fixture()
def conn() -> Iterator[object]:
    psycopg = pytest.importorskip("psycopg")
    base = (os.environ.get("OPS_DATABASE_URL") or _DEFAULT_URL).strip()
    try:
        admin = psycopg.connect(base, connect_timeout=3, autocommit=True)
    except Exception as exc:
        pytest.skip(f"Postgres is not reachable ({type(exc).__name__})")
    schema = "mig_pytest_" + uuid.uuid4().hex[:10]
    admin.execute(f'CREATE SCHEMA "{schema}"')
    connection = psycopg.connect(base, connect_timeout=3, options=f"-csearch_path={schema}")
    try:
        yield connection
    finally:
        connection.close()
        admin.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
        admin.close()


def _m(version: int, name: str, sql: str) -> Migration:
    import hashlib

    return Migration(version, name, sql, hashlib.sha256(sql.encode()).hexdigest())


def test_real_migrations_apply_once(conn):
    applied = migrate(conn)
    assert applied == [m.version for m in discover()]
    assert migrate(conn) == []
    check(conn)  # nothing pending


def test_baseline_adopts_a_database_from_the_old_create_on_start(conn):
    # The pre-migration schema step created the same tables with IF NOT EXISTS.
    baseline = discover()[0]
    conn.execute(baseline.sql)
    conn.commit()
    assert 1 in migrate(conn)


def test_edited_migration_stops_startup(conn):
    migrate(conn, [_m(1, "a", "CREATE TABLE t1 (x int);")])
    with pytest.raises(MigrationError, match="changed after it was applied"):
        plan(conn, [_m(1, "a", "CREATE TABLE t1 (x bigint);")])


def test_database_newer_than_code_stops_startup(conn):
    migrate(conn, [_m(1, "a", "CREATE TABLE t1 (x int);"), _m(2, "b", "CREATE TABLE t2 (x int);")])
    with pytest.raises(MigrationError, match="does not know"):
        plan(conn, [_m(1, "a", "CREATE TABLE t1 (x int);")])


def test_failed_migration_rolls_back_and_is_not_recorded(conn):
    good = _m(1, "a", "CREATE TABLE t1 (x int);")
    bad = _m(2, "b", "CREATE TABLE t2 (x int); SELECT * FROM missing_table;")
    with pytest.raises(MigrationError, match="0002_b failed"):
        migrate(conn, [good, bad])
    assert [m.version for m in plan(conn, [good, bad])] == [2]
    exists = conn.execute("SELECT to_regclass('t2')").fetchone()[0]
    conn.commit()
    assert exists is None


def test_check_refuses_pending_when_auto_migrate_is_off(conn):
    with pytest.raises(MigrationError, match="Pending ops-store migrations"):
        check(conn, [_m(1, "a", "CREATE TABLE t1 (x int);")])
