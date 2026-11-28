# ai-core-service

Shared AI core for MyHR / IVAP product repos.

| Process | Port | Modules |
|---|---|---|
| `apps/gateway` | **8088** | `llm-gateway`, `tts-stt`, text `embedding-service` |
| `apps/face` | **8089** | `face-inference` — detect / embed / quality / liveness / compare |

OpenAPI source of truth: [`contracts/openapi.yaml`](contracts/openapi.yaml).

- Phase 1 boundaries: [`docs/adr/001-phase1-boundaries.md`](docs/adr/001-phase1-boundaries.md)
- Phase 2 face boundaries: [`docs/adr/002-phase2-face-boundaries.md`](docs/adr/002-phase2-face-boundaries.md)

**Not in this scaffold:** consumer cutover (Sentinel / IVAP keep local InsightFace / Face Core), company galleries / 1:N identify, YOLO vision-inference, model-registry.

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

```bash
curl -s http://localhost:8089/health
curl -s -H "X-API-Key: dev-key-change-me" \
  -F "file=@frame.jpg" \
  http://localhost:8089/v1/vision/face/detect
```

Set `FACE_ENGINE=insightface` (and install optional `[face]` extras) for real `buffalo_l` weights.

## Docker

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml up --build
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.face.yml up --build
```

## Auth

Send `X-API-Key` matching one of `CORE_API_KEYS` (comma-separated). Optional `X-Tenant-Id` is logged only.

Future consumer flag (not wired here): `AI_CORE_FACE_URL` + shared `AI_CORE_API_KEY`.

## Tests

```bash
pip install -r requirements.txt
bash scripts/test_all.sh
# or separately:
PYTHONPATH=apps/gateway pytest apps/gateway/tests -q
FACE_ENGINE=mock PYTHONPATH=apps/face pytest apps/face/tests -q
```

Face CI uses `FACE_ENGINE=mock` — no CUDA or InsightFace weights required.

## Clients

- Python: [`clients/python/ai_core_client`](clients/python/ai_core_client) (`faceBaseUrl` / `face_*` methods)
- TypeScript: [`clients/typescript`](clients/typescript) (`faceBaseUrl` option)

## Next (out of scope here)

1. Cut over Sentinel / IVAP face extract behind `AI_CORE_FACE_URL`
2. Phase 2B: `vision-inference` (YOLO / Triton)
