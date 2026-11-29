# ADR-011 — Ops projects, hashed keys, usage, and audit

## Status

Accepted (2026-11-29). Superseded for the Postgres swap by [ADR-012](012-postgres-ops-store.md).

## Update (2026-11-29)

ADR-012 implements `OPS_STORE_BACKEND=postgres`. The paragraph below that says Postgres is not implemented is this ADR's original decision. Startup no longer rejects that backend.

## Context

The Ops Console had seven labs plus the PR #11 / #13 ops (rollback, playground history, train monitor, face quality/liveness, the BFF job queue, and per-project rate, quota, and breaker). It still had no place to create a project, issue a scoped key, read usage, or see the calls a project made. GPU numbers on the train screen stay empty until a worker posts `/v1/train/workers/report`. There is no Postgres in compose. `CORE_API_KEYS` and `PROJECT_API_KEYS` remain the way a process is bootstrapped.

## Decision

Keep the door on the Mgmt BFF `:8093`. The console calls `/v1/mgmt/*` with the service `X-API-Key`. Project keys call `/v1/core/*` and do not administer the directory.

One ops store, selected by `OPS_STORE_BACKEND`:

- `memory` (default): projects, key hashes, usage counters, audit rows, and GPU reports live in the BFF process.
- `fs`: the same document at `OPS_STORE_DIR/ops.json` (default `./data/ops/ops.json`).

Postgres is the later swap of this `OpsStore` and is not implemented. Setting `OPS_STORE_BACKEND=postgres` fails at startup with that reason. Do not add a second directory beside it.

Issued keys are `sha256` only. `POST /v1/mgmt/projects/{id}/keys` returns the raw secret once (`shownOnce`). List and revoke responses, and the store file, do not contain it. A key's scopes are `gateway`, `face`, `vision`, and `registry`. Train jobs require `registry`. Video and batch OCR stay stubs and are not a scope. Rate limit and token budget stay on the project and feed the existing limiter. Environment projects (`CORE_API_KEYS` / `PROJECT_API_KEYS`) are listed and are not rewritten here.

`/v1/core/*` writes an audit row (method, path, status, input preview, output preview, error) and adds to that project's request, token, and latency counters. `GET /v1/mgmt/audit?project_id=` filters the log. The log is capped; the counters are the usage totals.

`GET /v1/mgmt/gpu` is `available: false` until a worker `POST`s `/v1/mgmt/gpu/report` with a `gpu` object (`name`, `utilization`, `memoryUsedMb`, `memoryTotalMb`). The response includes `reportShape`. The host does not invent NVIDIA metrics. This is the same honesty as the train worker report.

Labs on Face, Vision, and Voice / LLM copy cURL, Python, and JavaScript built from the form, aimed at `/v1/core/{process}`.

## Consequences

- CI stays on `OPS_STORE_BACKEND=memory`. No Postgres, CUDA, boto3, or ultralytics.
- A memory store is empty after restart. `fs` keeps the JSON file. Neither is a durable quota ledger across many BFF processes; that is the Postgres swap.
- Audit previews are truncated. Multipart bodies are recorded as a size, not the file bytes.
- The console is still ops/dev. These screens are not customer SSO.
