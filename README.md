# ai-core-service

Shared AI core for MyHR / IVAP product repos.

| Process | Port | Modules |
|---|---|---|
| `apps/gateway` | **8088** | `llm-gateway`, `tts-stt`, text `embedding-service` |
| `apps/face` | **8089** | `face-inference` — detect / embed / quality / liveness / compare |
| `apps/vision` | **8090** | `vision-inference` — YOLO detect / batch / models |

OpenAPI source of truth: [`contracts/openapi.yaml`](contracts/openapi.yaml).

- Phase 1 boundaries: [`docs/adr/001-phase1-boundaries.md`](docs/adr/001-phase1-boundaries.md)
- Phase 2 face boundaries: [`docs/adr/002-phase2-face-boundaries.md`](docs/adr/002-phase2-face-boundaries.md)
- Phase 2B vision boundaries: [`docs/adr/003-phase2-vision-boundaries.md`](docs/adr/003-phase2-vision-boundaries.md)

**Not in this scaffold:** consumer cutover (IVAP / Sentinel keep local YOLO), pipeline ROI / PPE / trackers, model-registry, training-worker.

## Quick start — gateway

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set CORE_API_KEYS (+ optional GOOGLE_API_KEY)
cd apps/gateway
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8088
```

## Quick start — face (mock)

```bash
pip install -r requirements.txt -r apps/face/requirements.txt
cd apps/face
FACE_ENGINE=mock CORE_API_KEYS=dev-key-change-me PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8089
```

## Quick start — vision (mock)

```bash
pip install -r requirements.txt -r apps/vision/requirements.txt
cd apps/vision
VISION_ENGINE=mock CORE_API_KEYS=dev-key-change-me PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8090
```

```bash
curl -s http://localhost:8090/health
curl -s -H "X-API-Key: dev-key-change-me" \
  -F "file=@frame.jpg" \
  http://localhost:8090/v1/vision/detect
```

Set `VISION_ENGINE=ultralytics` (install optional Ultralytics + torch) or `onnx` (onnxruntime + `.onnx` weights under `VISION_MODELS_DIR`) for real inference.

## Docker

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml up --build
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.face.yml up --build
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.vision.yml up --build
```

## Auth

Send `X-API-Key` matching one of `CORE_API_KEYS` (comma-separated). Optional `X-Tenant-Id` is logged only.

Future consumer flags (not wired here): `AI_CORE_FACE_URL` / `AI_CORE_VISION_URL` + shared `AI_CORE_API_KEY`.

## Tests

```bash
pip install -r requirements.txt
bash scripts/test_all.sh
# or separately:
PYTHONPATH=apps/gateway pytest apps/gateway/tests -q
FACE_ENGINE=mock PYTHONPATH=apps/face pytest apps/face/tests -q
VISION_ENGINE=mock PYTHONPATH=apps/vision pytest apps/vision/tests -q
```

Vision CI uses `VISION_ENGINE=mock` — no CUDA, Ultralytics, or weight downloads required.

## Clients

- Python: [`clients/python/ai_core_client`](clients/python/ai_core_client) (`faceBaseUrl` / `visionBaseUrl`)
- TypeScript: [`clients/typescript`](clients/typescript)

## Next (out of scope here)

1. Cut over IVAP worker / Sentinel people lane behind `AI_CORE_VISION_URL`
2. Phase 2C: `model-registry` (+ optional `training-worker` stub)
