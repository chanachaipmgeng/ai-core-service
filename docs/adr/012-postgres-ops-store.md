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
| `project_controls` | rate window, circuit breaker, spent-token counter |
| `gpu_reports` | last `POST /v1/mgmt/gpu/report` per worker |
| `media_images` | dataset and gallery metadata only (sha256, storage URI). No file bytes |

Issued keys are still sha256. The raw secret is returned once and is not a column. `expires_at` is null until something sets it; a past timestamp is treated as revoked. `rate_limit` on the key is copied from the project. The limiter still reads the project policy.

`JOB_QUEUE_BACKEND=redis` does not also write the `jobs` table. Redis remains the only external broker. With Postgres and the memory queue, the worker still runs inside the BFF. A restart requeues `queued` and `running` rows for that one worker. Two BFF processes must not share this table while the queue backend is memory.

`CONTROLS_BACKEND=memory` with this store reads and writes `project_controls`. That is the same limiter, not a third backend. `CONTROLS_BACKEND=redis` does not also write the table. On startup, `tokens_used` is set from `SUM(usage_logs.tokens)` for each project, then live admits debit the row. A project that already hit quota stays denied after a restart. In-flight count and the half-open probe are cleared on startup because those requests died with the process. The rate window (`window_start`, `window_count`) and the breaker (`state`, `failures`, `opened_at`) stay. `GET /v1/mgmt/gpu` stays unavailable until a worker posts. Postgres keeps that report. The host does not invent NVIDIA metrics.

This store has no vector extension and no Triton client. Stream registrations and guardrail evals stay in the BFF process (ADR-014). RAG documents and JSON chunk embeddings are rows in this same database (ADR-015), not a vector extension. Product enroll galleries stay in consumer apps. Ops dataset and gallery metadata is `media_images` (ADR-013); the file is not a column.

`memory` and `fs` stay. On those backends the rate window, spent-token counter, and circuit breaker still live in the process, so a restart admits again until the in-memory counter reaches the quota. `fs` still writes GPU reports into `ops.json`. `memory` drops them.

## Consequences

- CI does not need a Postgres server. The client library is installed. `apps/mgmt/tests/test_ops_postgres.py` skips when nothing accepts `OPS_DATABASE_URL`.
- A memory store is still empty after restart. Postgres keeps projects, hashes, usage, audit, in-process jobs, image metadata, the rate window, the spent-token counter, the circuit breaker, and GPU reports.
- Playground history stays on the registry process (ADR-009). Model bytes stay in the registry store.
- The console is still ops/dev. This database is not customer SSO.
