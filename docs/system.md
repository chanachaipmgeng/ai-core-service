# What is running

Picture of `main` (OpenAPI 0.17.0). Work that is not here is [`docs/ops/remaining-work.md`](ops/remaining-work.md).

## Processes

| Process | Port | Role |
|---|---|---|
| Gateway `apps/gateway` | 8088 | LLM generate/stream, STT, TTS, text embeddings, Nano Banana 3 images |
| Face `apps/face` | 8089 | detect, embed, quality, liveness, compare |
| Vision `apps/vision` | 8090 | YOLO detect, batch, models. Not face |
| Registry `apps/registry` | 8091 | models, activate/deploy/rollback, dataset stage and annotate round trip (ADR-019), train with retry, restart recovery, and resume from last.pt (ADR-023), offline compare with an optional promote gate (ADR-024), playground history |
| Ops Console `apps/console` | 8092 | ops/dev UI. Browser calls go through the BFF |
| Mgmt BFF `apps/mgmt` | 8093 | the only door |

Each process has `/health` and `/ready`. CI stays on mock and stub (`FACE_ENGINE=mock`, `VISION_ENGINE=mock`, `REGISTRY_BACKEND=mock`, `TRAIN_BACKEND=stub`). Pytest uses `OPS_STORE_BACKEND=memory`.

## BFF routes

`X-API-Key` or `Authorization: Bearer` on `/v1/core/*` resolves to `project_id`. The store keeps the sha256 of an issued key. The raw key is returned once. `X-Tenant-Id` is log-only.

- `GET /v1/mgmt/status`, `GET /v1/mgmt/catalog`
- `/v1/core/{gateway,face,vision,registry}/*` reverse proxy
- `POST /v1/core/jobs` returns `job_id`. Poll `GET /v1/core/jobs/{job_id}` or pass `webhook_url`. Queue is `JOB_QUEUE_BACKEND=memory` (worker inside the BFF) or `redis` (`python -m app.jobs.worker`). Train hands off when `JOB_TRAIN_EXECUTOR=registry`. OCR and RAG run when the payload has work. Video and stream jobs record status only
  - A run that raises (crash, upstream 5xx or unreachable) is re-queued with exponential backoff (`JOB_RETRY_BASE_SECONDS`, capped at `JOB_RETRY_MAX_SECONDS`) until `JOB_MAX_ATTEMPTS`, then ends `failed` with `dead_letter: true` and the webhook fires once. A failure the executor reports (bad payload, unknown source, registry 4xx) is final. `GET /v1/mgmt/jobs/dead-letter` (service key) lists dead letters; `POST /v1/core/jobs/{job_id}/retry` re-queues a failed job of the caller's project
  - Redis queue: a running job holds a lease (`JOB_RUN_LEASE_SECONDS`, default 60) that its worker renews while it runs. If the worker dies, another worker re-queues the job when the lease expires; the lost run counts as an attempt, and a job whose attempts are used up this way ends in dead letter. Delivery is at least once: a job can run twice if its worker loses Redis for a whole lease
  - `Idempotency-Key` (per project): the same key and body returns the original job with 200 and `Idempotent-Replayed: true`; the same key with another body is 409
  - Several BFF replicas: use `JOB_QUEUE_BACKEND=redis` with the separate worker. With the Postgres ops store and the memory queue, a job is claimed only by the replica that accepted it, and a restarting replica re-queues every `running` row
- `POST /v1/core/images/generate` — Nano Banana 3 via the gateway, then store as media `kind=generated` for the caller's project. List and download stay on `/v1/core/images`. Requires the gateway scope
- `POST /v1/core/ocr` and `POST /v1/core/ocr/batch` — UTF-8, a digital PDF text layer (`pypdf`), scanned PDF pages (`pypdfium2` then RapidOCR), PNG/JPEG pixels (RapidOCR). `live_model` stays false
- `POST /v1/core/rag/documents`, `/query`, `/ingest` — chunk, embed, cosine-plus-lexical rerank for one `project_id`. Default embedder is the local hash. `RAG_EMBED_BACKEND=gateway` calls the gateway and does not fall back
- `POST /v1/core/stream/sources` — register `rtsp`, `webrtc`, or `audio`. `ingest` stays false
- `POST /v1/core/guardrails/check` and `/eval` — rules. A failed eval with `block_promote` makes that project's promote return 409
- `GET /v1/core/inference/health`, `POST /v1/core/inference/triton/{vision|face}` (always 503), `POST /v1/core/inference/llm/chat` (forwards only after vLLM or TGI answers)
- Projects, keys, usage, audit, GPU report, and dataset/gallery/generated images under `/v1/mgmt/*`, plus `POST /v1/mgmt/copy` for media and RAG documents across projects (ADR-020)

Rate limit, token quota, and a per-project circuit breaker run on `/v1/core/*` (`CONTROLS_BACKEND=memory` or `redis`). The debit is the larger of the route's server cost (`TOKEN_COST_RULES`, else `DEFAULT_TOKEN_COST`) and the caller's `X-Token-Cost` or job `tokens`. Bodies over `CORE_MAX_BODY_BYTES` get 413. Webhooks to private or local addresses are refused. Production settings: [`docs/ops/security-baseline.md`](ops/security-baseline.md).

## Console

Port 8092. Panels: Overview, Projects, Face, Vision, Voice / LLM, Playground, Train, Datasets, Registry, Jobs, OCR, Images, RAG, Streams, Guardrails, Adapters, Usage / GPU, Audit, Settings. Copy-code samples target `/v1/core/*`. The Face lab gallery stays in the browser. Dataset, gallery, and generated images on the Datasets screen are ops metadata, not the product enroll store. The Images screen calls `POST /v1/core/images/generate` (ADR-025).

## Postgres

`OPS_STORE_BACKEND=postgres` is the same ops store. Mgmt compose starts Postgres 16. Tables come from versioned SQL migrations in `apps/mgmt/app/ops/migrations` (ADR-018; `OPS_AUTO_MIGRATE=true` applies them at startup, `python -m app.ops.migrate up` applies them as a deploy step). No vector extension unless `RAG_VECTOR_BACKEND=pgvector` (ADR-022: the `migrations_pgvector` track adds a `vector` column and Postgres returns the nearest candidates for the rerank):

`schema_migrations`, `projects`, `api_keys` (hash only), `usage_logs`, `audit_logs`, `jobs` (in-process queue only), `project_controls`, `gpu_reports`, `media_images` (no file bytes), `rag_documents`, `rag_chunks` (embedding JSON; cosine runs in the BFF), `stream_sources`, `guardrail_evals`.

Every Postgres-backed part of a BFF process (ops store, job queue, RAG index) shares one connection pool (`OPS_DB_POOL_MIN`/`OPS_DB_POOL_MAX`); a dead connection is replaced when borrowed. On startup, spent tokens are rebuilt from `SUM(usage_logs.tokens)`. `GET /v1/mgmt/gpu` stays unavailable until `POST /v1/mgmt/gpu/report`. Stream registrations (`stream_sources`) and guardrail evals (`guardrail_evals`) are ops-store rows, so every BFF replica and the Redis worker see them (ADR-021). In-flight count and the half-open probe reset on process start.

`memory` and `fs` keep the rate window, spent tokens, and circuit breaker in the process. `fs` writes the RAG index to `OPS_STORE_DIR/rag.json`.

## Artifact store

`REGISTRY_BACKEND=mock|fs|s3`. Bytes live at `blobs/{sha256}` (registry weights and ops image bytes on the same path). `s3` is MinIO in `deploy/docker-compose.registry.minio.yml`. Activate/deploy writes `{modelKey}.pt` into `REGISTRY_MATERIALIZE_DIR` when that directory is set. Playground history stays on the registry process.

## Dual-path

These names are for product repos. This service does not read them.

| Flag | Effect |
|---|---|
| `AI_CORE_MGMT_URL` empty | product keeps its local engine |
| `AI_CORE_MGMT_URL=http://<host>:8093` | product calls this BFF |
| `AI_CORE_API_KEY` | same secret as `CORE_API_KEYS` |
| `AI_CORE_URL` or `AI_CORE_GATEWAY_URL` | direct gateway |
| `AI_CORE_FACE_URL`, `AI_CORE_VISION_URL`, `AI_CORE_REGISTRY_URL` | direct process URLs |
| `AI_CORE_TRAIN` | product opt-in for train jobs. Postgres in the product stays the job catalog |

## GPU settings

One set, in `.env.example`, `deploy/docker-compose.mgmt.yml`, BFF settings, and the console Adapters and Settings screens. Health is a probe. The URL is not returned.

| Name | What it does now |
|---|---|
| `TRITON_URL` | Probe vision and face. `live` stays false. Infer stays 503 |
| `VLLM_URL` | Chat forwards only after this URL answers |
| `TGI_URL` | Same rule |
| `LLM_MODEL_ID` | Fills `model` when the chat body omits it. Does not invent a completion |

When both LLM URLs are set, `LLM_SERVING_BACKEND` must be `vllm` or `tgi`. An empty `TRITON_URL` still honors `TRITON_VISION_URL` and `TRITON_FACE_URL`. Those two are not on the console checklist. `VISION_TRITON_URL` on the vision process does not change detect: the Triton client returns nothing and the in-process engine runs.

Compose does not start Triton, vLLM, or TGI. Face, vision, and train CUDA images are overlays (`deploy/docker-compose.face.gpu.yml`, `vision.gpu.yml`, `registry.gpu.yml`). The recipe is [`docs/ops/oneshot-runtime.md`](ops/oneshot-runtime.md). Default images stay mock and stub.
