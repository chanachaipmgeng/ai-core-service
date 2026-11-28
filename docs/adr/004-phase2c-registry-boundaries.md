# ADR-004 — Phase 2C model-registry + training stub boundaries

## Status

Accepted (2026-11-28)

## Context

IVAP owns a tenant Postgres model registry (`ai_models` / `ai_model_versions`) and
AI Studio training promote flows. Products need a shared place for weight
artifacts (checksum, version pointer, download) without pulling tenant RBAC or
Postgres into the CPU gateway / face / vision images.

## Decision

Phase 2C ships a **separate** FastAPI process `apps/registry` on port **8091**:

- Auth: same service `X-API-Key` (`CORE_API_KEYS`)
- Model registry HTTP: list / get / register / activate / artifact download
- Storage backends: `REGISTRY_BACKEND=mock|fs`
  - `mock` — CI / default scaffold (no disk)
  - `fs` — local `REGISTRY_DATA_DIR` with JSON index + blobs keyed by sha256
- Training **stub** only: `POST/GET /v1/train/jobs` (+ cancel); in-memory status
  machine `queued → running → completed|failed|cancelled`; never runs Ultralytics
- S3 / remote object store is a documented seam only (`s3://` rejected or stubbed)

**Out of scope for this ADR / scaffold:**

- Tenant `company_id`, JWT, IVAP `AIModel` rows, promote-from-training product flows
- Consumer cutover — document future flag `AI_CORE_REGISTRY_URL` + key only
- Real GPU training worker process / dataset staging / Triton export

OpenAPI in `contracts/openapi.yaml` remains the contract SoT.

## Consequences

- Four deployables: gateway `:8088`, face `:8089`, vision `:8090`, registry `:8091`
- Products keep local registries until a later cutover PR
- Mock backend guarantees pytest without weights or disk
