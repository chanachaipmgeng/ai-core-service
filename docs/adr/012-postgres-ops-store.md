# ADR-012 — Postgres ops store

## Status

Accepted (2026-11-29)

## Context

[ADR-011](011-ops-projects-usage-audit.md) kept projects, key hashes, usage, audit, and GPU reports in memory or one JSON file, and rejected `OPS_STORE_BACKEND=postgres` at startup. [ADR-010](010-bff-job-queue-and-controls.md) kept jobs in the BFF process unless `JOB_QUEUE_BACKEND=redis`. A restart dropped the directory, the call log, and any job that had not finished. There is still no migration tool in this repo, and CI must keep running without a database server.

## Decision

`OPS_STORE_BACKEND=postgres` is the same `OpsStore`, not a second directory. The mgmt compose file starts Postgres 16 and sets that backend. Pytest and the Settings default stay `memory`.

Tables are created on startup:

| Table | Columns that matter |
|---|---|
| `projects` | `id`, `name`, `status`, `quota_config` |
| `api_keys` | `project_id`, `key_hash`, `scopes`, `rate_limit`, `expires_at` |
| `usage_logs` | one row per `/v1/core` call; `GET /v1/mgmt/usage` sums them |
| `audit_logs` | the same calls with input and output previews, capped at 2000 |
| `jobs` | in-process queue only (`JOB_QUEUE_BACKEND=memory`) |

Issued keys are still sha256. The raw secret is returned once and is not a column. `expires_at` is null until something sets it; a past timestamp is treated as revoked. `rate_limit` on the key is copied from the project. The limiter still reads the project policy.

`JOB_QUEUE_BACKEND=redis` does not also write the `jobs` table. Redis remains the only external broker. With Postgres and the memory queue, the worker still runs inside the BFF. A restart requeues `queued` and `running` rows for that one worker. Two BFF processes must not share this table while the queue backend is memory.

These stay in process memory:

- Rate-limit window, `tokens_used`, and the circuit breaker (`CONTROLS_BACKEND`). Configured `quota_config` is durable. The spent-token counter is not rebuilt from `usage_logs`, so a restart admits requests again until the in-memory counter reaches the quota. Usage totals still include the earlier calls.
- GPU reports. `GET /v1/mgmt/gpu` is unavailable until a worker posts again. The host does not invent NVIDIA metrics.

No vector extension, Triton client, OCR engine, RAG index, or product gallery.

`memory` and `fs` stay. `fs` still writes GPU reports into `ops.json`. Postgres does not.

## Consequences

- CI does not need a Postgres server. The client library is installed. `apps/mgmt/tests/test_ops_postgres.py` skips when nothing accepts `OPS_DATABASE_URL`.
- A memory store is still empty after restart. Postgres keeps projects, hashes, usage, audit, and in-process jobs.
- Playground history stays on the registry process (ADR-009). Model bytes stay in the registry store.
- The console is still ops/dev. This database is not customer SSO.
