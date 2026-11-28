# ADR-001 — Phase 1 boundaries for ai-core-service

## Status

Accepted (2026-11-28)

## Context

Portfolio, myTask, and SentinelVision each call Gemini (and related STT/TTS/embeddings)
directly with duplicated cascade, cooldown, and provider stickiness logic. We need a shared
HTTP core so keys, model fallbacks, and error shapes are fixed once.

## Decision

Phase 1 ships a single FastAPI process exposing:

- `llm-gateway` — generate + SSE stream with shared Gemini cascade/cooldown
- `tts-stt` — Gemini/Whisper STT and Gemini/ElevenLabs TTS
- `embedding-service` — text embeddings (`gemini-embedding-001` 768-d; local 64-d only when allowed)

Auth is service-level `X-API-Key` plus optional `X-Tenant-Id` for logging. Product prompts,
GraphRAG, face/vision GPU, Redis semantic cache, and tenant RBAC stay in product repos.

Consumer cutover (Portfolio / myTask / SentinelVision pointing at this gateway) is **out of
scope** for Phase 1.

## Consequences

- One deployable CPU service; GPU face/vision deferred to Phase 2
- OpenAPI in `contracts/openapi.yaml` is the source of truth
- Clients get Python + TypeScript stubs; products keep local fallbacks until cutover