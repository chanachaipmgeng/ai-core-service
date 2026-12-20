# ai-core-service

Shared AI core for MyHR / IVAP product repos.

| Process | Port | Modules |
|---|---|---|
| `apps/gateway` | **8088** | `llm-gateway`, `tts-stt`, text `embedding-service`, Nano Banana 3 images |
| `apps/face` | **8089** | `face-inference` — detect / embed / quality / liveness / compare |
| `apps/vision` | **8090** | `vision-inference` — YOLO detect / batch / models |
| `apps/registry` | **8091** | `model-registry` + train (`stub` \| `ultralytics`) + store (`mock` \| `fs` \| `s3`) |
| `apps/console` | **8092** | Ops Console (Vite/React) — exercises every process |
| `apps/mgmt` | **8093** | Management BFF — status, `/v1/core/*` proxy, jobs, OCR, Nano Banana 3 images, RAG, stream status, guardrails, inference adapters, projects, usage, audit, dataset/gallery/generated images |

OpenAPI source of truth: [`contracts/openapi.yaml`](contracts/openapi.yaml) (v0.17.0).  
What is running: [`docs/system.md`](docs/system.md). Work that is not on main: [`docs/ops/remaining-work.md`](docs/ops/remaining-work.md).

- ADRs: [`docs/adr/`](docs/adr/) (Ops Console **005**, object store/train **006**, mgmt BFF **007**, ready-model materialize **008**, BFF jobs and limits **010**, ops projects/usage/audit **011**, Postgres ops store **012**, dataset/gallery images **013**, target services **014**, Nano Banana 3 images **025**)

**Product locals stay:** IVAP / Sentinel / Portfolio keep their engines; cutover is opt-in via `AI_CORE_*_URL` flags.

## Ops Console

Polished SPA that calls the **real** AI-core HTTP APIs (same paths products use), preferably through the management BFF:

```bash
cd apps/console
npm install
# needs mgmt on :8093 (or set VITE_USE_MGMT=false for direct :8088–8091)
npm run dev          # http://localhost:8092
```

Panels: Overview · Projects · Face · Vision · Voice / LLM · Playground · Train · Datasets · Registry · Jobs · OCR · Images · RAG · Streams · Guardrails · Adapters · Usage / GPU · Audit · Settings.  
Face, Vision, Voice / LLM, and the BFF screens copy cURL, Python, and JS from the form, aimed at `/v1/core/*`.  
Extend a future process via `apps/console/src/services/catalog.ts` + panel route + mgmt proxy map.

## Management BFF

```bash
CORE_API_KEYS=dev-key-change-me \
GATEWAY_URL=http://127.0.0.1:8088 FACE_URL=http://127.0.0.1:8089 \
VISION_URL=http://127.0.0.1:8090 REGISTRY_URL=http://127.0.0.1:8091 \
PYTHONPATH=apps/mgmt uvicorn app.main:app --host 0.0.0.0 --port 8093
```

- `GET /v1/mgmt/status` — parallel health/ready  
- `GET /v1/mgmt/catalog` — `AI_CORE_*_URL` hints  
- `/v1/core/{gateway|face|vision|registry}/…` — reverse proxy  
- `POST /v1/core/jobs` → `job_id`, poll `GET /v1/core/jobs/{job_id}` (train handoff; OCR and RAG run when the payload has work; video and stream are status only)  
- `POST /v1/core/images/generate` — Nano Banana 3 (`gemini-nano-banana-3`) via the gateway, stored as media `kind=generated`. List, download, and delete stay on `/v1/core/images`. Requires the `gateway` scope. Empty `GOOGLE_API_KEY` is 503; no placeholder image is invented. See [`docs/adr/025-nano-banana-3-images.md`](docs/adr/025-nano-banana-3-images.md)
- `POST /v1/core/ocr` and `POST /v1/core/ocr/batch` — text and digital PDF text. Batch returns `job_id`  
- `POST /v1/core/rag/documents`, `/query`, and `/ingest` — chunk, embed, rerank inside `project_id`  
- `POST /v1/core/stream/sources` — register RTSP, WebRTC, or audio, then a status job  
- `POST /v1/core/guardrails/check` and `/eval` — rules, and a failed eval can block promote  
- `GET /v1/core/inference/health` — `TRITON_URL`, `VLLM_URL`, `TGI_URL`, `LLM_MODEL_ID` show configured or not. Health is a probe. Triton stays `live: false`. Chat stays 503 until the vLLM or TGI URL answers  
- `/v1/core/*` — `X-API-Key` or Bearer bound to `project_id`, plus rate limit, token quota, and a per-project circuit breaker  
- `POST /v1/mgmt/projects` and `POST /v1/mgmt/projects/{id}/keys` — service key. The raw key is returned once; the store keeps sha256. Scopes are gateway, face, vision, registry, ocr, rag, stream, guardrails, inference  
- `GET /v1/mgmt/usage` and `GET /v1/mgmt/audit?project_id=` — requests, tokens, average latency, and the call log  
- `GET /v1/mgmt/gpu` — unavailable until `POST /v1/mgmt/gpu/report` (same honesty as train worker reports)  
- `GET/POST /v1/mgmt/media` — training images (`kind=dataset`), an ops face gallery (`kind=gallery`), and Nano Banana 3 assets (`kind=generated`) for one `project_id`. Bytes use the registry artifact path. Metadata is the ops store. This is not the product gallery.
- `OPS_STORE_BACKEND=memory` (default, pytest), `fs`, or `postgres`. The mgmt compose file starts Postgres and sets `postgres`. That database holds projects, hashed keys, usage logs, audit logs, in-process jobs, image metadata, the rate window, the spent-token counter (rebuilt from usage on startup), the circuit breaker, GPU reports, and the RAG index (`rag_documents`, `rag_chunks`). memory and fs keep the rate window, spent tokens, and circuit breaker in the BFF process. The RAG index follows the same backend (process memory, `OPS_STORE_DIR/rag.json`, or those tables). Stream sources and guardrail evals follow the same backend (memory, `ops.json`, or `stream_sources` / `guardrail_evals`)

## What is a real call

| Call | What runs |
|---|---|
| OCR text and multipart text | UTF-8 decode |
| OCR PDF with a text layer | `pypdf` text layer. Pages are not rasterized |
| OCR scanned PDF | `pypdfium2` rasterizes pages, then RapidOCR. `engine=rapidocr`, `pixel_ocr=true`, `live_model=false`. Empty recognition stays empty |
| OCR PNG and JPEG | RapidOCR (ONNX, CPU). `engine=rapidocr`, `pixel_ocr=true`, `live_model=false` |
| OCR `url` | HTTP GET, then the same reader |
| RAG hash embed, chunk, store, query | Local token hash, stored for `project_id`, cosine plus lexical overlap on that index |
| RAG `RAG_EMBED_BACKEND=gateway` | HTTP `POST` to the gateway `/v1/embeddings`. A failure is returned as-is |
| Guardrail check and eval | Email, phone, Luhn, Thai-id checksum, and injection phrases |
| Promote after a failed blocking eval | The BFF returns 409 and does not call registry |
| Inference health with a URL set | HTTP probe of that endpoint. The URL is not returned |
| `POST /v1/core/inference/llm/chat` when vLLM or TGI answers | HTTP forward to `/v1/chat/completions` |
| `POST /v1/core/images/generate` when `GOOGLE_API_KEY` is set | Gateway calls Gemini `gemini-nano-banana-3`, then the BFF stores `kind=generated` unless `store=false` |

## What stays a stub

| Surface | What it does not do |
|---|---|
| Scanned PDF when `pypdfium2` is missing | Pages are not rasterized. `engine=none`. No invented text |
| Other images (GIF, WebP, BMP) | Not read. `engine=none`. No invented text |
| OCR job with no document | Status only |
| Video job | Status only |
| Stream source and its job | No RTSP, WebRTC, or STT session. `ingest` is false |
| Hash embeddings | Not a neural model. `live_model` is false. The stored index still uses these vectors unless `RAG_EMBED_BACKEND=gateway` |
| Guardrails | Rules only. `model_invoked` is false |
| Triton adapter | Health can show a configured endpoint answered. `live` stays false. Infer returns 503 |
| vLLM/TGI with no URL, or a URL that does not answer | `available` is false. Chat is 503. No local completion is invented |
| Face and vision serving | Still the in-process engines. Detect is not routed through Triton |
| Image generate with empty `GOOGLE_API_KEY` | Gateway and BFF return 503. No placeholder image is invented |

## Quick start — registry (mock + stub train)

```bash
pip install -r requirements.txt
cd apps/registry
REGISTRY_BACKEND=mock TRAIN_BACKEND=stub CORE_API_KEYS=dev-key-change-me \
  PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8091
```

## Docker

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.vision.yml \
  -f deploy/docker-compose.registry.yml \
  -f deploy/docker-compose.mgmt.yml \
  -f deploy/docker-compose.console.yml up --build
```

Ops Console: `http://localhost:8092` · Mgmt: `http://localhost:8093` · MinIO (optional overlay): `:9001`

### Face / vision / train GPU + MinIO (production)

Default images are **mock/stub**. On an NVIDIA host, stack the GPU + MinIO overlays:

```bash
# See docs/ops/oneshot-runtime.md for the full one-shot command
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml -f deploy/docker-compose.face.gpu.yml \
  -f deploy/docker-compose.vision.yml -f deploy/docker-compose.vision.gpu.yml \
  -f deploy/docker-compose.registry.yml -f deploy/docker-compose.registry.gpu.yml \
  -f deploy/docker-compose.registry.minio.yml \
  -f deploy/docker-compose.mgmt.yml -f deploy/docker-compose.console.yml \
  up --build -d
```

| Doc | Topic |
|---|---|
| [`docs/ops/oneshot-runtime.md`](docs/ops/oneshot-runtime.md) | Bring up everything once + product `AI_CORE_*` |
| [`docs/ops/face-gpu.md`](docs/ops/face-gpu.md) | InsightFace CUDA |
| [`docs/ops/vision-gpu.md`](docs/ops/vision-gpu.md) | Ultralytics YOLO CUDA |
| [`docs/ops/registry-s3.md`](docs/ops/registry-s3.md) | MinIO artifacts + ultralytics train |

Products: `AI_CORE_MGMT_URL` (preferred) or process URLs + `AI_CORE_API_KEY`. Gateway live LLM/STT/TTS/embeddings/images needs `GOOGLE_API_KEY`.

## Auth

Send `X-API-Key` matching `CORE_API_KEYS`, or `Authorization: Bearer` with the same secret. On the BFF that secret resolves to `project_id`. Optional `X-Tenant-Id` is logged only and is not RBAC. Project keys are a JSON list in `PROJECT_API_KEYS`; the process stores sha256 hashes, not the raw secrets.

## Tests

```bash
bash scripts/test_all.sh
```

CI keeps `REGISTRY_BACKEND=mock`, `TRAIN_BACKEND=stub`, and face/vision `*_ENGINE=mock`.

## Clients

- Python: [`clients/python/ai_core_client`](clients/python/ai_core_client)
- TypeScript: [`clients/typescript`](clients/typescript)
