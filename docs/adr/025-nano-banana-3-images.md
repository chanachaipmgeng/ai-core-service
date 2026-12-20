# ADR-025 — Nano Banana 3 image generation and project store

## Status

Accepted (2026-12-20)

## Context

Product repos need generated assets (icons, empty states, mockups) while they are built. Google’s Nano Banana 3 model (`gemini-nano-banana-3`) is the image generator described at [Nano Banana 3 in Google Antigravity](https://antigravity.google/blog/nano-banana-3/). The gateway already holds `GOOGLE_API_KEY` for Gemini text, STT, TTS, embeddings, and now images. ADR-013 stores ops image bytes on the registry artifact path. This slice does not add a new process or a second object store.

## Decision

- Gateway `POST /v1/images/generate` calls Gemini `generateContent` with model `GEMINI_IMAGE_MODEL` (default `gemini-nano-banana-3`). An empty `GOOGLE_API_KEY` is 503. No placeholder image is invented.
- BFF `POST /v1/core/images/generate` forwards that call, then stores the bytes as media `kind=generated` for the caller’s `project_id` when `store` is true (default). List, content, and delete stay on `/v1/core/images` and are isolated by project. The same rows appear on `/v1/mgmt/media?kind=generated`.
- The route requires the `gateway` scope. Bytes use `REGISTRY_BACKEND` `blobs/{sha256}`. Metadata stays in the ops store.
- The Ops Console Images screen is ops/dev only. Products call `POST /v1/core/images/generate` with a project key scoped to `gateway`. Default `imageSize` is `1K`. `background=transparent` asks for an RGBA PNG.
- Gateway settings: `GEMINI_IMAGE_MODEL` (default `gemini-nano-banana-3`) and `IMAGE_GEN_TIMEOUT_SECONDS` (default 90).

## Consequences

- CI mocks Gemini HTTP. Pytest does not need a live key.
- Default `1K` output is meant to fit `MEDIA_MAX_BYTES` (8 MB). Larger sizes may need `store=false`.
- Generated images are development assets, not the product gallery or enroll store.
