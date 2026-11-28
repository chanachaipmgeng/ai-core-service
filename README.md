# ai-core-service

Shared AI core for MyHR / IVAP product repos.

| Process | Port | Modules |
|---|---|---|
| `apps/gateway` | **8088** | `llm-gateway`, `tts-stt`, text `embedding-service` |
| `apps/face` | **8089** | `face-inference` — detect / embed / quality / liveness / compare |
| `apps/vision` | **8090** | `vision-inference` — YOLO detect / batch / models |
| `apps/registry` | **8091** | `model-registry` + train (`stub` \| `ultralytics`) + store (`mock` \| `fs` \| `s3`) |
| `apps/console` | **8092** | Ops Console (Vite/React) — exercises every process |
| `apps/mgmt` | **8093** | Management BFF — aggregate status + `/v1/core/{process}` proxy |

OpenAPI source of truth: [`contracts/openapi.yaml`](contracts/openapi.yaml) (v0.5.0).

- ADRs: [`docs/adr/`](docs/adr/) (Ops Console **005**, object store/train **006**, mgmt BFF **007**)

**Product locals stay:** IVAP / Sentinel / Portfolio keep their engines; cutover is opt-in via `AI_CORE_*_URL` flags.

## Ops Console

Polished SPA that calls the **real** AI-core HTTP APIs (same paths products use), preferably through the management BFF:

```bash
cd apps/console
npm install
# needs mgmt on :8093 (or set VITE_USE_MGMT=false for direct :8088–8091)
npm run dev          # http://localhost:8092
```

Panels: Overview · Gateway · Face · Vision · Registry/Train · Settings.  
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
- `/v1/core/{gateway|face|vision|registry}/…` — reverse proxy with `X-API-Key`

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

### Face GPU (production InsightFace)

Default face image is **mock**. For CUDA buffalo_l on a GPU host:

```bash
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.face.gpu.yml up --build -d face
```

See [`docs/ops/face-gpu.md`](docs/ops/face-gpu.md). Products: `AI_CORE_FACE_URL` or `AI_CORE_MGMT_URL` + `AI_CORE_API_KEY`.

## Auth

Send `X-API-Key` matching `CORE_API_KEYS`. Optional `X-Tenant-Id` is logged only.

## Tests

```bash
bash scripts/test_all.sh
```

CI keeps `REGISTRY_BACKEND=mock` and `TRAIN_BACKEND=stub`.

## Clients

- Python: [`clients/python/ai_core_client`](clients/python/ai_core_client)
- TypeScript: [`clients/typescript`](clients/typescript)
