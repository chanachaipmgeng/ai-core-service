# ADR-005 — Ops Console boundaries

## Status

Accepted (2026-11-29)

## Context

Operators need a single UI to smoke-test gateway / face / vision / registry before
product cutovers. Products must keep their own chrome; ai-core needs a lightweight
dev/ops surface that can grow when new core processes appear.

## Decision

Ship `apps/console` — Vite + React + TypeScript SPA on port **8092**:

- Auth: `X-API-Key` pasted at runtime, kept in `sessionStorage`, never built into the bundle
  (ADR-017); no tenant JWT / SSO
- Talks to OpenAPI processes only (8088–8091); settings persisted in `localStorage`
- Service **catalog** (`src/services/catalog.ts`) lists processes + panels; adding a
  future core process = catalog entry + panel route
- Dev proxy / compose nginx proxy avoid browser CORS in local stacks

**Out of scope:** product GraphRAG grounding, pipeline ROI/PPE, tenant RBAC, replacing
product UIs.

## Consequences

- Five local surfaces: gateway, face, vision, registry, console
- Console is optional in production compose (ops overlay)
- OpenAPI remains the contract SoT; console is a consumer like any product client
