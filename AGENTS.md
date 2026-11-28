# AGENTS.md — ai-core-service

Shared AI core for product repos. Phase 1 = CPU gateway. Phase 2 = face-inference.
Phase 2B = vision-inference (YOLO detect). Phase 2C = model-registry + training stub.

## Layout

| Path | Role |
|---|---|
| `apps/gateway` | FastAPI process (llm + stt/tts + text embeddings) on **:8088** |
| `apps/face` | FastAPI process (detect/embed/quality/liveness/compare) on **:8089** |
| `apps/vision` | FastAPI process (YOLO detect / batch / models) on **:8090** |
| `apps/registry` | FastAPI process (model-registry + training stub) on **:8091** |
| `contracts/openapi.yaml` | HTTP contract SoT |
| `clients/python`, `clients/typescript` | Consumer stubs |
| `docs/adr/` | Architecture decisions |
| `deploy/` | Dockerfiles + compose |

## Hard constraints

- Do **not** put product prompts, GraphRAG, Neo4j, tenant galleries, pipeline ROI/PPE,
  or tenant RBAC here
- YOLO / object detect belongs only in `apps/vision` — never in gateway or face images
- Gemini cascade / cooldown lives in `app/services/llm/cascade.py` — keep Pro / retired `2.5-*` text ids out of default fallbacks
- `EMBEDDING_PROVIDER=google` must **never** silent-fallback to local 64-d
- Face embeddings must always be length **512** (`buffalo_l`)
- Auth is service `X-API-Key` only
- Registry owns shared weight artifacts + version pointers — **not** tenant `company_id` / JWT / IVAP `AIModel` rows
- Training stub never runs Ultralytics / GPU
- Consumer cutover is a separate change in product repos
  (`AI_CORE_FACE_URL` / `AI_CORE_VISION_URL` / `AI_CORE_REGISTRY_URL` + key)
- CI uses `FACE_ENGINE=mock`, `VISION_ENGINE=mock`, `REGISTRY_BACKEND=mock` — no CUDA/weights for pytest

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

# vision (mock)
pip install -r apps/vision/requirements.txt
VISION_ENGINE=mock PYTHONPATH=apps/vision pytest apps/vision/tests -q
cd apps/vision && VISION_ENGINE=mock PYTHONPATH=. uvicorn app.main:app --port 8090

# registry (mock)
REGISTRY_BACKEND=mock PYTHONPATH=apps/registry pytest apps/registry/tests -q
cd apps/registry && REGISTRY_BACKEND=mock PYTHONPATH=. uvicorn app.main:app --port 8091

bash scripts/test_all.sh
```

Docker overlays:

```bash
docker compose -f deploy/docker-compose.yml -f deploy/docker-compose.face.yml up --build
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.vision.yml up --build
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.vision.yml \
  -f deploy/docker-compose.registry.yml up --build
```

## Porting notes

- Phase 1 logic from `AI_Portfolio` (gemini / stt / tts / embeddings)
- Phase 2 face logic from Sentinel `face_engine` / quality / liveness / GPU queue and IVAP `ivap_vision` FaceRecognizer (local InsightFace; Triton stub only)
- Phase 2B vision from IVAP `YOLODetector` / `YOLODetectionAdapter` (ultralytics) and Sentinel `people_yolo` (onnxruntime); Triton YOLO stub only
- Phase 2C registry is a shared artifact index inspired by IVAP `model_registry_schema` shapes (without tenant fields); training is stub-only
