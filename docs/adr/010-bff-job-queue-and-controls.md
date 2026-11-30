# ADR-010 — BFF job queue and per-project controls

## Status

Accepted (2026-11-29). The queue and the limiter below still match the code. OCR execution, the RAG index, stream registration, guardrails, and `OPS_STORE_BACKEND=postgres` were decided later ([ADR-012](012-postgres-ops-store.md), [ADR-014](014-target-services.md), [ADR-015](015-image-ocr-and-vector-rag.md)). Sentences that say an OCR job is status-only, or that Postgres is not part of core, are this ADR's original decision.

## Context

The Mgmt BFF on :8093 was a status aggregate and a reverse proxy. Train jobs were created by a short call to registry. Video and batch OCR had no door. `CORE_API_KEYS` was one shared secret with no project, quota, or breaker. Redis is not in compose. Triton inside core remains a stub, and there is no vLLM, OCR, RAG, stream, or guardrails process in this repo.

## Decision

One queue, selected by `JOB_QUEUE_BACKEND`:

- `memory` (default): an in-process queue and one worker started in the BFF lifespan. The HTTP handler only enqueues.
- `redis`: the same queue interface. The BFF does not start a second worker. Run `python -m app.jobs.worker` against `REDIS_URL`.

Do not add RabbitMQ or Celery next to this.

`POST /v1/core/jobs` returns `job_id` with status `queued`. Callers poll `GET /v1/core/jobs/{job_id}` or set `webhook_url`. Jobs are stored under the key's `project_id`. Another project gets 404. Each project also has a cap on queued plus running jobs so one caller cannot fill the worker.

Executors:

- `train` with `JOB_TRAIN_EXECUTOR=registry` submits to registry `/v1/train/jobs` and records the upstream id. The BFF job reaches `succeeded` when registry reports `completed`. It does not train inside the BFF.
- `train` with `JOB_TRAIN_EXECUTOR=stub`, plus `video` and `ocr` / `batch_ocr`, record status only. `result.engine` is null. No OCR or video engine is invoked.

One limiter, selected by `CONTROLS_BACKEND`, with the same admit/finish interface:

- `memory` (default) holds rate window, token debit, in-flight count, and breaker state in the process.
- `redis` is the only alternate. It calls the same transition functions.

On `/v1/core/*`, before the handler queues or proxies:

1. `X-API-Key`, or `Authorization: Bearer` with the same secret, resolves to `project_id`.
2. A per-project circuit breaker and in-flight cap fail fast for that project only.
3. The per-project rate limit is checked.
4. Token quota is debited.

`CORE_API_KEYS` still works and maps to `SERVICE_PROJECT_ID` (default `service`). `PROJECT_API_KEYS` is a JSON list. The directory keeps sha256 hashes, not the raw secrets. Env remains the way a secret is injected, same as `CORE_API_KEYS`. `/v1/mgmt/*` stays on the service key. `X-Tenant-Id` is still not RBAC.

Upstream proxy calls are what move the breaker. Job create/poll does not reset it. A project whose upstream calls fail, or that exceeds its in-flight cap, is rejected while other projects continue. Proxy requests send `X-Project-Id` and the service outbound key, not the caller's raw key.

## Consequences

- CI stays on memory and stub/registry-mock. Redis, CUDA, boto3, and ultralytics are not required.
- Video and OCR jobs are accepted so callers can integrate the door. Their results are not documents or frames.
- A full train remains registry's job. The BFF poll budget is short so the worker is not pinned to one GPU run; `GET` refreshes a running handoff.
- In-memory counters reset when the process restarts. That is the memory ops store. When `OPS_STORE_BACKEND=postgres` and `CONTROLS_BACKEND=memory`, ADR-012 keeps the same limiter's rows in `project_controls` and rebuilds spent tokens from `usage_logs`.
- Postgres, a vector DB, and a Redis service are still not part of core. The interfaces above are the swap when they are added.
