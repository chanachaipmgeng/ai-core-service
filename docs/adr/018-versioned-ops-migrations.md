# ADR-018 — Versioned migrations for the Postgres ops store

## Status

Accepted (2026-12-01). Supersedes the create-on-start schema step in [ADR-012](012-postgres-ops-store.md).

## Context

`ensure_schema` ran a list of `CREATE ... IF NOT EXISTS` statements at startup. That only adds
new tables. It cannot change a column, backfill, or drop anything, it does not record what ran,
and two replicas starting together race on the same DDL. Several BFF replicas on one database is
the next step for production.

The ops store uses `psycopg` directly. Alembic needs SQLAlchemy, a second way to describe tables
that the store does not use.

## Decision

- SQL files in `apps/mgmt/app/ops/migrations/NNNN_name.sql`, applied in order by
  `app/ops/migrate.py`. No new dependency.
- `schema_migrations (version, name, checksum, applied_at)` records each file once.
- Each migration and its ledger row commit in one transaction. A failure rolls back both.
- `pg_advisory_lock` serializes replicas that start at the same moment.
- Startup stops when an applied file's sha256 changed, or when the database has a version the
  code does not know. Line endings are normalized before hashing (Windows checkouts).
- `0001_baseline.sql` is the old statement list, still `IF NOT EXISTS`, so a database created
  by the old step adopts version 1 without changes.
- `OPS_AUTO_MIGRATE=true` (default) applies pending files at startup. `false` only checks and
  refuses to start while anything is pending. The operator then runs
  `PYTHONPATH=apps/mgmt python -m app.ops.migrate up` (or `status`) as a deploy step.

## Rules for new migrations

- Never edit an applied file. Add the next number.
- Prefer additive, backward-compatible changes (new nullable column, new index). A rolling
  deploy runs old and new BFF code against the same schema for a short time.
- `CREATE INDEX CONCURRENTLY` cannot run inside a transaction. Large-table indexes need a
  maintenance step outside this runner.

## Consequences

pytest keeps `OPS_STORE_BACKEND=memory`. The Postgres tests (`test_ops_postgres.py`,
`test_migrations.py`) skip when no server answers. CI runs them against a Postgres service.
