# AGENTS.md — ai-core-service

Shared AI core for product repos. Phase 1 = CPU gateway only.

## Layout

| Path | Role |
|---|---|
| `apps/gateway` | FastAPI process (llm + stt/tts + embeddings) |
| `contracts/openapi.yaml` | HTTP contract SoT |
| `clients/python`, `clients/typescript` | Consumer stubs |
| `docs/adr/` | Architecture decisions |
| `deploy/` | Dockerfile + compose |

## Hard constraints

- Do **not** put product prompts, GraphRAG, Neo4j, face/YOLO, or tenant RBAC here
- Gemini cascade / cooldown lives in `app/services/llm/cascade.py` — keep Pro / retired `2.5-*` text ids out of default fallbacks
- `EMBEDDING_PROVIDER=google` must **never** silent-fallback to local 64-d
- Auth is service `X-API-Key` only in Phase 1
- Consumer cutover is a separate change in product repos

## Commands

```bash
pip install -r requirements.txt
pytest
cd apps/gateway && PYTHONPATH=. uvicorn app.main:app --port 8088
```

## Porting notes

Logic was extracted from `AI_Portfolio` (`gemini_models`, `services/stt`, `services/tts`, `services/embeddings`). Keep API shapes stable; bump OpenAPI when changing contracts.