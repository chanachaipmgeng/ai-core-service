# AGENTS.md — ai-core-service

Shared AI core for product repos. Phase 1 = CPU gateway. Phase 2 = face / vision.
Phase 2C/2D = registry + train backends + Ops Console. Mgmt BFF = door for proxy, jobs, and per-project limits.

## Layout

| Path | Role |
|---|---|
| `apps/gateway` | FastAPI process (llm + stt/tts + text embeddings + Nano Banana 3 images) on **:8088** |
| `apps/face` | FastAPI process (detect/embed/quality/liveness/compare) on **:8089** |
| `apps/vision` | FastAPI process (YOLO detect / batch / models) on **:8090** |
| `apps/registry` | FastAPI process (model-registry + train) on **:8091** |
| `apps/console` | Vite/React Ops Console on **:8092** |
| `apps/mgmt` | Management BFF on **:8093** (status, `/v1/core/*` proxy, async jobs, OCR, Nano Banana 3 images, RAG, stream status, guardrails, inference adapters, per-project limits, projects/keys/usage/audit, dataset/gallery/generated images, cross-project copy). No extra public port |
| `contracts/openapi.yaml` | HTTP contract SoT (v0.17.0); each app's `tests/test_contract.py` holds it to its part |
| `clients/python`, `clients/typescript` | Consumer stubs |
| `docs/adr/` | Architecture decisions |
| `libs/ai_core_common` | Code every process shares (security baseline, observability). Never copy it into an app; `scripts/test_all.sh` fails if one does |
| `deploy/` | Dockerfiles + compose; Helm chart in `deploy/helm/ai-core` (`docs/ops/kubernetes.md`) |

## Hard constraints

- Do **not** put product prompts, GraphRAG, Neo4j, tenant galleries, pipeline ROI/PPE,
  or tenant RBAC here
- YOLO / object detect belongs only in `apps/vision` — never in gateway or face images
- Gateway, face, vision, and registry auth is service `X-API-Key` only. The BFF accepts that key or `Authorization: Bearer` and binds it to `project_id` (hashes only; an issued raw key is returned once). `X-Tenant-Id` is log-only, not RBAC
- Ops store: `OPS_STORE_BACKEND=memory|fs|postgres` (projects, key hashes, usage_logs, audit logs, dataset/gallery/generated image metadata; in-process jobs, `project_controls`, and `gpu_reports` when postgres). The RAG index uses that same swap: process memory, `OPS_STORE_DIR/rag.json`, or `rag_documents` / `rag_chunks` (JSON embeddings; with `RAG_VECTOR_BACKEND=pgvector` also a `vector` column searched in Postgres, ADR-022 — its migrations are the separate `migrations_pgvector` track, applied only when enabled). Stream sources and guardrail evals follow that backend too (ADR-021); never keep shared state in a module dict, because BFF replicas and the Redis worker are separate processes. Postgres schema changes are new numbered files in `apps/mgmt/app/ops/migrations` (ADR-018); never edit an applied one. memory is the pytest default. Compose runs Postgres for mgmt. Image bytes use `REGISTRY_BACKEND` `blobs/{sha256}`, not the ops document. On postgres, spent tokens are rebuilt from `usage_logs` at startup. memory and fs keep the rate window, spent tokens, and circuit breaker in the process. `GET /v1/mgmt/gpu` stays unavailable until `POST /v1/mgmt/gpu/report`
- Registry: `REGISTRY_BACKEND=mock|fs|s3`; train: `TRAIN_BACKEND=stub|ultralytics`
- CI uses mock/stub — no CUDA, boto3, or ultralytics required for pytest
- Face prod GPU: `deploy/Dockerfile.face.gpu` + `docker-compose.face.gpu.yml` (see `docs/ops/face-gpu.md`);
  keep `FACE_ENGINE=mock` for pytest; `/ready` must reflect real `modelLoaded` / `engine`
- Vision prod GPU: `Dockerfile.vision.gpu` + `docker-compose.vision.gpu.yml` (`docs/ops/vision-gpu.md`);
  keep `VISION_ENGINE=mock` for pytest; `/ready` truthful when `VISION_REQUIRE_MODEL=true`
- Registry S3 + train GPU: `docker-compose.registry.minio.yml` + `Dockerfile.registry.gpu`
  (`docs/ops/registry-s3.md`); `/ready` probes `storeOk` / `trainOk` when REQUIRE_* flags set
- One-shot NVIDIA bring-up: `docs/ops/oneshot-runtime.md`
- Ready-model loop: activate/deploy materializes into `REGISTRY_MATERIALIZE_DIR`
  (shared `/models`); `POST /v1/models/{key}/rollback` restores the previous
  production artifact and reloads vision; `POST /v1/datasets/stage`; annotate round trip
  `GET /v1/datasets/{id}/export` → external editor → `POST /v1/datasets/{id}/import` keeps the same
  `datasetUri` (ADR-019; no editor, history, or RBAC in core); console
  Promote & smoke and Rollback. Ops playground history is `POST /v1/ops/history`
  (comparison log, not a tenant CMS). Train lab reads `/v1/train/workers`
  (GPU fields stay empty until a worker reports). Ops dataset and face-gallery
  images are project-scoped artifacts (`/v1/mgmt/media`, kinds `dataset`, `gallery`,
  `generated`), not GraphRAG and not the product gallery source of truth. The Face
  lab list stays in the browser. Nano Banana 3 generate-and-store is ADR-025.
  `POST /v1/mgmt/copy` (service key) copies media rows (same sha256) or RAG documents to another
  project (ADR-020); a project key still sees only its own rows
- Triton in core remains stub-only (ADR-008). The BFF adapter may probe a configured URL and still reports `live: false` (ADR-014). Do not route vision or face detect through it
- OCR, RAG, stream registration, guardrails, and Nano Banana 3 image generate-and-store are BFF routes under `/v1/core/*` (ADR-014, ADR-015, ADR-016, ADR-025). They are not new processes. Image generation itself runs on the gateway with `GOOGLE_API_KEY`. OCR reads text, a PDF text layer, scanned PDF pages (pypdfium2 + RapidOCR, CPU), and PNG/JPEG pixels. RAG is a per-project index on the ops-store backend, not GraphRAG. Stream does not ingest CCTV. GPU cutover settings are `TRITON_URL`, `VLLM_URL`, `TGI_URL`, and `LLM_MODEL_ID`. Triton `live` stays false. Chat stays 503 until the vLLM or TGI URL answers
- Security baseline (`docs/ops/security-baseline.md`): `APP_ENV=production` refuses dev keys, short keys,
  `CORS_ALLOW_ORIGINS=*`, and (BFF) a missing or shared `PROXY_API_KEY`. It lives once in
  `libs/ai_core_common/security.py`, imported by every app (`PYTHONPATH` includes `libs`). The BFF owns token cost
  (`TOKEN_COST_RULES`; a caller can raise it, never lower it), caps bodies (`CORE_MAX_BODY_BYTES`), and
  refuses private webhook targets (DNS pinned at delivery). Upstream ports publish on `UPSTREAM_BIND` (production: `127.0.0.1`,
  BFF on service names; production mgmt refuses `host.docker.internal` upstream URLs)
- Observability (`docs/ops/observability.md`): `libs/ai_core_common/observability.py`, imported by every
  app. It is the outermost middleware: `X-Request-Id` in and out, one access log line
  (`LOG_FORMAT=json` for collectors), and `GET /metrics` labelled by route template, never the raw path
- Console is ops/dev only — no tenant SSO; prefer mgmt BFF for browser calls. Never feed a key to the
  console build: operators paste one at runtime (sessionStorage), and `vite.config.ts` refuses
  credential-like `VITE_*` vars (ADR-017)
- Upstream provider keys (ADR-026): Ops Console "Provider keys" → `/v1/mgmt/provider-keys` (Fernet under
  `PROVIDER_KEYS_SECRET`, masked on read, audit without key). The gateway pulls them via `PROVIDER_KEYS_URL`
  and fails over on 401/402/403/429; env keys stay last. Only the BFF upstream key may call `/resolve`
- Do **not** delete product-local engines in consumer repos from this repo

## Commands

```bash
# Python 3.12 (rapidocr-onnxruntime 1.4.x does not install on 3.13)
pip install -r requirements.txt
bash scripts/test_all.sh            # set OPS_DATABASE_URL to also run the Postgres tests
ruff check .                        # config in pyproject.toml
python scripts/check_openapi.py     # contract structure
# Contract tests (tests/test_contract.py in every app) need: pip install schemathesis==4.1.4

cd apps/console && npm install && npm test && npm run build
```

CI (`.github/workflows/ci.yml`) runs lint, every suite against Postgres 16, the mgmt suite on its
exact pins, the console build, `pip-audit` / `npm audit`, and builds every CPU image (non-root check).
Dependabot (`.github/dependabot.yml`) opens weekly grouped updates.

## Extending core

1. Add FastAPI process under `apps/<name>` + OpenAPI paths
2. Register in `apps/console/src/services/catalog.ts` + panel
3. Add upstream URL + proxy map in `apps/mgmt`
4. Add compose overlay under `deploy/`
