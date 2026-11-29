# ADR-009 — Shared ops promote, playground history, train monitor

## Status

Accepted (2026-11-29)

## Context

Registry promote/smoke lived in the Ops Console, but a bad production artifact
had no rollback. Face, vision, and gateway labs could run checks without a
saved comparison log. Train lab listed jobs without epoch history, logs, or an
honest worker/GPU status. Those four surfaces are shared ops, not tenant CMS.

## Decision

1. **Rollback** — `POST /v1/models/{modelKey}/rollback` re-activates
   `previousProductionVersion` (or an explicit version), materializes when
   `REGISTRY_MATERIALIZE_DIR` is set, and notifies `VISION_RELOAD_URL`. Versions
   carry `stage: staging | production`. The console Promote & smoke and Rollback
   actions both finish with vision reload + detect. A second rollback swaps back.
2. **Playground history** — `GET/POST/DELETE /v1/ops/history` stores short
   request/response previews for gateway, face, and vision labs. Persisted under
   the registry data dir for fs/s3; in-memory for mock. Not a tenant gallery,
   dataset, or prompt CMS.
3. **Train monitor** — jobs include `logs` and `history` (`epoch`, `loss`,
   `accuracy`). Stub fills a synthetic curve. Ultralytics reads `results.csv`
   when present. `GET /v1/train/workers` always shows the local queue.
   `available` is true only after `POST /v1/train/workers/report` includes GPU
   fields. Hosts without NVIDIA stay unavailable.
4. **Face lab** — quality and liveness stay the engine checks already on
   `/v1/vision/face/quality` and `/liveness`. The console shows pass/fail and
   scores. Browser gallery remains lab-only. No enroll or attendance product UX.

## Consequences

- OpenAPI **v0.7.0**
- Triton stays stub-only. Dataset annotate, tenant galleries, GraphRAG, and
  ROI/PPE stay in products.
- CI does not require CUDA. GPU numbers are empty until a worker reports.
