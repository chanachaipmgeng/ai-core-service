# ADR-013 — Ops dataset and gallery images

## Status

Accepted (2026-11-29). Media kind `generated` is [ADR-025](025-nano-banana-3-images.md).

## Context

PR #14 added projects, keys, usage, and audit, and left the Ops Console dataset and gallery manager out. Operators need to upload and list training images and a face gallery per `project_id`. The Face lab already keeps a compare list in browser `localStorage`. That list must not become the product enroll database. Product galleries, 1:N, and attendance stay in the product repos. Image bytes already have a home: the registry artifact path (`REGISTRY_BACKEND=mock|fs|s3`, `blobs/{sha256}`). [ADR-012](012-postgres-ops-store.md) made the ops store `memory|fs|postgres` for metadata. On postgres the rate window, spent-token counter, and circuit breaker live in `project_controls`. memory and fs keep those counters in the process. This change does not alter `CONTROLS_BACKEND`.

## Decision

`GET/POST/DELETE /v1/mgmt/media` on the Mgmt BFF, service `X-API-Key`, same door as the other ops screens. `kind` is `dataset` (training images) or `gallery` (ops face images). Every row and every byte read requires `project_id`. A row from another project is a 404.

Bytes are written with the registry artifact layout and are not a second object store:

- `mock` (pytest default): `mock://blobs/{sha256}` in process memory. No boto3.
- `fs`: `{REGISTRY_DATA_DIR}/blobs/{sha256}`. The model `index.json` is not modified.
- `s3`: `s3://{bucket}/blobs/{sha256}`.

Metadata (id, project, kind, label, filename, content type, sha256, storage URI, size) lives in the ops store: the JSON document for `fs`, and `media_images` for `postgres`. There is no `bytea` column. Deleting a row does not delete the blob, because the same sha256 may be a model weight.

The console Datasets screen calls these routes. The Face lab gallery key stays `ai-core-face-gallery-v1` and is not uploaded. Copy on that screen says it is not the product source of truth.

No OCR engine, RAG index, Triton client, or change to `CONTROLS_BACKEND`. No `POST /v1/galleries`.

## Consequences

- CI stays on `OPS_STORE_BACKEND=memory` and `REGISTRY_BACKEND=mock`.
- A mock artifact store loses bytes on restart. Postgres still has the metadata row; content then 404s until the file is uploaded again. `fs` and `s3` keep the bytes.
- The ops face gallery is not enroll, 1:N, or attendance. Products keep that source of truth.
- `boto3` is required only when `REGISTRY_BACKEND=s3`, same as the registry process. Pytest does not import it.
