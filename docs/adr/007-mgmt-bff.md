# ADR-007 — Management BFF for Ops Console

## Status

Accepted (2026-11-28)

## Context

Products call ai-core via `AI_CORE_*_URL` + `X-API-Key` against each process.
The Ops Console needs the same contract without forcing the browser to juggle four
origins, plus an aggregate health view for operators.

## Decision

Add `apps/mgmt` on **:8093**:

- `GET /v1/mgmt/catalog` — process URLs + `AI_CORE_*` env hints
- `GET /v1/mgmt/status` — parallel `/health` + `/ready`
- `/v1/core/{process}/{path}` — authenticated reverse proxy to gateway/face/vision/registry

Console defaults to mgmt mode (same-origin via nginx `/v1/` → mgmt). Direct URLs
remain available in Settings for debugging. Product-local engines stay; cutover stays opt-in.

## Consequences

- One more compose service; CI tests mgmt with mocked httpx
- Console Docker build sets `VITE_MGMT_SAME_ORIGIN=true`
