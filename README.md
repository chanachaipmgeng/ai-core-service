# ai-core-service

Shared AI core for MyHR / IVAP product repos.

| Process | Port | Modules |
|---|---|---|
| `apps/gateway` | **8088** | `llm-gateway`, `tts-stt`, text `embedding-service` |
| `apps/face` | **8089** | `face-inference` — detect / embed / quality / liveness / compare |
| `apps/vision` | **8090** | `vision-inference` — YOLO detect / batch / models |
| `apps/registry` | **8091** | `model-registry` + train (`stub` \| `ultralytics`) + store (`mock` \| `fs` \| `s3`) |
| `apps/console` | **8092** | Ops Console (Vite/React) — smoke-test every process |

OpenAPI source of truth: [`contracts/openapi.yaml`](contracts/openapi.yaml) (v0.5.0).

- Phase 1–2C ADRs: [`docs/adr/`](docs/adr/)
- Ops Console: [`docs/adr/005-ops-console-boundaries.md`](docs/adr/005-ops-console-boundaries.md)
- Object store + train: [`docs/adr/006-object-store-and-train.md`](docs/adr/006-object-store-and-train.md)

**Product locals stay:** IVAP / Sentinel / Portfolio keep their engines; cutover is opt-in via `AI_CORE_*_URL` flags.

## Ops Console

```bash
cd apps/console
npm install
npm run dev          # http://localhost:8092  (Vite proxies /proxy/* → core ports)
# optional: VITE_USE_PROXY=true
```

Panels: Overview · Gateway · Face · Vision · Registry/Train · Settings.  
Extend a future process by editing `apps/console/src/services/catalog.ts` + adding a panel route.

## Quick start — registry (mock + stub train)

```bash
pip install -r requirements.txt
cd apps/registry
REGISTRY_BACKEND=mock TRAIN_BACKEND=stub CORE_API_KEYS=dev-key-change-me \
  PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8091
```

S3 (MinIO) / ultralytics:

```bash
# optional deps
pip install boto3 ultralytics
REGISTRY_BACKEND=s3 \
  REGISTRY_S3_ENDPOINT=http://127.0.0.1:9000 \
  REGISTRY_S3_BUCKET=ai-core-registry \
  REGISTRY_S3_ACCESS_KEY=minioadmin \
  REGISTRY_S3_SECRET_KEY=minioadmin \
  TRAIN_BACKEND=ultralytics \
  PYTHONPATH=apps/registry uvicorn app.main:app --port 8091
```

## Docker

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.vision.yml \
  -f deploy/docker-compose.registry.yml \
  -f deploy/docker-compose.console.yml up --build
```

MinIO console: `http://localhost:9001` · Ops Console: `http://localhost:8092`

## Auth

Send `X-API-Key` matching `CORE_API_KEYS`. Optional `X-Tenant-Id` is logged only.

## Tests

```bash
bash scripts/test_all.sh
cd apps/console && npm test
```

CI keeps `REGISTRY_BACKEND=mock` and `TRAIN_BACKEND=stub`.

## Clients

- Python: [`clients/python/ai_core_client`](clients/python/ai_core_client)
- TypeScript: [`clients/typescript`](clients/typescript)
