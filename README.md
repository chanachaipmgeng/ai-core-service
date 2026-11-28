# ai-core-service

Shared **Phase 1** AI gateway for MyHR / IVAP product repos:

| Module | Endpoints |
|---|---|
| `llm-gateway` | `POST /v1/llm/generate`, `POST /v1/llm/stream` |
| `tts-stt` | `POST /v1/stt`, `POST /v1/tts` |
| `embedding-service` | `POST /v1/embeddings` |

OpenAPI source of truth: [`contracts/openapi.yaml`](contracts/openapi.yaml). Boundaries: [`docs/adr/001-phase1-boundaries.md`](docs/adr/001-phase1-boundaries.md).

**Not in this phase:** consumer cutover (AI_Portfolio / myTask / SentinelVision still call providers directly), face/vision GPU, GraphRAG prompts, Redis semantic cache.

## Quick start

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # set CORE_API_KEYS (+ optional GOOGLE_API_KEY)
cd apps/gateway
PYTHONPATH=. uvicorn app.main:app --host 0.0.0.0 --port 8088
```

```bash
curl -s http://localhost:8088/health
curl -s -H "X-API-Key: dev-key-change-me" \
  -H "Content-Type: application/json" \
  -d '{"messages":[{"role":"user","content":"ping"}],"mode":"light"}' \
  http://localhost:8088/v1/llm/generate
```

Docker:

```bash
cp .env.example .env
docker compose -f deploy/docker-compose.yml up --build
```

## Auth

Send `X-API-Key` matching one of `CORE_API_KEYS` (comma-separated). Optional `X-Tenant-Id` is logged only.

## Tests

```bash
pip install -r requirements.txt
pytest
```

Mocks cover cascade, generate/stream, STT/TTS, and embeddings (including no silent Google→local dim fallback). Live provider keys are **not** required for CI.

## Clients

- Python: [`clients/python/ai_core_client`](clients/python/ai_core_client)
- TypeScript: [`clients/typescript`](clients/typescript) (`npm run check`)

## Next (out of scope here)

1. Wire Portfolio / myTask / SentinelVision to this gateway
2. Phase 2: `face-inference`, `vision-inference`, model-registry
