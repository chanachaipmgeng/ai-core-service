# ADR-002 — Phase 2 face-inference boundaries

## Status

Accepted (2026-11-28)

## Context

SentinelVision and IVAP each run InsightFace `buffalo_l` (512-d) for detect/embed,
enrollment quality, and liveness. Gallery match, company enroll, and check-in stay
product-scoped. Phase 1 kept GPU face out of the CPU gateway image.

## Decision

Phase 2 ships a **separate** FastAPI process `apps/face` on port **8089**:

- Stateless HTTP: `/v1/vision/face/{detect,embed,quality,liveness,compare}`
- Model: InsightFace `buffalo_l`, embeddings always length **512**
- Auth: same service `X-API-Key` (`CORE_API_KEYS`) as the gateway
- Engine switch: `FACE_ENGINE=mock|insightface` — CI uses `mock` (no CUDA/weights)
- Optional in-process GPU queue (priority kinds; no company fair-RR)
- Triton client is a stub seam only; local InsightFace is the default backend

**Out of scope for this ADR / scaffold:**

- Company galleries, 1:N identify, enroll writeback, check-in, JWT, `company_id` match
- Consumer cutover (Sentinel / IVAP) — document future flag `AI_CORE_FACE_URL` + key only
- YOLO / `vision-inference` (see ADR-003), model-registry, training-worker

OpenAPI in `contracts/openapi.yaml` remains the contract SoT for both gateway and face.

## Consequences

- Two deployables: CPU gateway `:8088` and face `:8089` (`deploy/docker-compose.face.yml`)
- Production GPU path: `deploy/Dockerfile.face.gpu` + `deploy/docker-compose.face.gpu.yml`
  (`FACE_ENGINE=insightface`, `FACE_DEVICE=cuda:0`, `/ready` requires `modelLoaded`)
- Ops: [`docs/ops/face-gpu.md`](../ops/face-gpu.md) — host CUDA, product `AI_CORE_FACE_URL` / mgmt
- Products keep local InsightFace / Face Core as fallback when env unset
- Mock engine guarantees pytest without GPU
