# ADR-008 — Ready-to-use model loop (materialize + dataset stage)

## Status

Accepted (2026-11-28)

## Context

Registry activate only updated the current pointer. Vision continued to load from
`VISION_MODELS_DIR` / baked weights by `modelId`, so register → activate → infer
was incomplete. Train required a pre-staged `datasetUri` with no thin upload helper.
Rich model cards, GraphRAG, galleries, and AI Studio annotate stay in products.

## Decision

1. **Materialize on activate / deploy** — when `REGISTRY_MATERIALIZE_DIR` is set
   (compose shares `vision_models` with vision), write `{modelKey}.pt` plus
   `{modelKey}.meta.json` (`classList`, `metrics`, `framework`, `task`, version).
   Optional `VISION_RELOAD_URL` → `POST /v1/vision/reload`. Product detect
   `modelId` **must equal** registry `modelKey`.
2. **Thin dataset stage** — `POST /v1/datasets/stage` (zip or file tree) returns
   `datasetUri` for `/v1/train/jobs`. No annotate / RBAC / versions UI in core.
3. **Metadata hardening** — normalize `classList` / `metrics`; optional
   `framework` / `task`; vision echoes sidecar metadata on detect / models list.
4. **Console** — Registry “Promote & smoke” (deploy + vision detect); Train lab
   stages zip → URI.
5. **IVAP train dual-path** — docs/env only (`AI_CORE_MGMT_URL` /
   `AI_CORE_REGISTRY_URL`); Postgres remains job/catalog SoT. No AI Studio domain
   in core.
6. **Triton** — remains stub seams in face/vision; deferred (IVAP keeps local
   Triton until products drop it).

## Consequences

- OpenAPI **v0.6.0**; oneshot compose mounts shared `/models` on registry + vision
- CI keeps `REGISTRY_MATERIALIZE_DIR` empty (activate pointer-only) unless tests set a tmp dir
- GraphRAG / face galleries / tenant playground stay out of ai-core
