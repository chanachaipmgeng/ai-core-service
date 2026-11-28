# AGENTS.md — ai-core-service

Shared AI core for product repos. Phase 1 = CPU gateway. Phase 2 = face-inference process.

## Layout

| Path | Role |
|---|---|
| `apps/gateway` | FastAPI process (llm + stt/tts + text embeddings) on **:8088** |
| `apps/face` | FastAPI process (detect/embed/quality/liveness/compare) on **:8089** |
| `contracts/openapi.yaml` | HTTP contract SoT |
| `clients/python`, `clients/typescript` | Consumer stubs |
| `docs/adr/` | Architecture decisions |
| `deploy/` | Dockerfiles + compose |

## Hard constraints

- Do **not** put product prompts, GraphRAG, Neo4j, YOLO, tenant galleries, or tenant RBAC here
- Gemini cascade / cooldown lives in `app/services/llm/cascade.py` — keep Pro / retired `2.5-*` text ids out of default fallbacks
- `EMBEDDING_PROVIDER=google` must **never** silent-fallback to local 64-d
- Face embeddings must always be length **512** (`buffalo_l`)
- Auth is service `X-API-Key` only
- Consumer cutover is a separate change in product repos (future `AI_CORE_FACE_URL` + key)
- CI uses `FACE_ENGINE=mock` — do not require CUDA/weights for pytest

## Commands

```bash
pip install -r requirements.txt
# gateway
PYTHONPATH=apps/gateway pytest apps/gateway/tests -q
cd apps/gateway && PYTHONPATH=. uvicorn app.main:app --port 8088

# face (mock)
pip install -r apps/face/requirements.txt   # numpy/opencv; insightface optional
FACE_ENGINE=mock PYTHONPATH=apps/face pytest apps/face/tests -q
cd apps/face && FACE_ENGINE=mock PYTHONPATH=. uvicorn app.main:app --port 8089

bash scripts/test_all.sh
```

Docker face overlay:

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.face.yml up --build
```

## Porting notes

- Phase 1 logic from `AI_Portfolio` (gemini / stt / tts / embeddings)
- Phase 2 face logic from Sentinel `face_engine` / quality / liveness / GPU queue and IVAP `ivap_vision` FaceRecognizer (local InsightFace; Triton stub only)
