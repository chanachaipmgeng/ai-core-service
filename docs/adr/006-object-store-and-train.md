# ADR-006 — Object store + real training backends

## Status

Accepted (2026-11-29)

## Context

Phase 2C registry used `mock|fs` and an in-memory train stub. Operators and future
product dual-writes need durable blob storage and an optional real YOLO train path
without pulling tenant RBAC into ai-core.

## Decision

### Object store

`REGISTRY_BACKEND` becomes `mock|fs|s3`:

- `mock` — CI / no disk
- `fs` — local `REGISTRY_DATA_DIR` + sha256 blobs
- `s3` — blobs in S3-compatible bucket (MinIO locally); metadata index remains under
  `REGISTRY_DATA_DIR/index.json` for list/activate

Env: `REGISTRY_S3_ENDPOINT`, `REGISTRY_S3_BUCKET`, `REGISTRY_S3_ACCESS_KEY`,
`REGISTRY_S3_SECRET_KEY`, `REGISTRY_S3_REGION`.

### Training

`TRAIN_BACKEND=stub|ultralytics` (default `stub` for CI):

- HTTP stays on registry `/v1/train/jobs*`
- `stub` — timed status machine (existing)
- `ultralytics` — pull dataset URI (file:// or s3:// via `REGISTRY_S3_*`), run YOLO train
  on `TRAIN_DEVICE` in a worker thread, register resulting weights into the registry store
- Job records persist to `REGISTRY_DATA_DIR/jobs.json` when a data dir is configured
- Prod GPU image: `deploy/Dockerfile.registry.gpu` + `docker-compose.registry.gpu.yml`

Products remain SoT for tenant catalogs; ai-core holds shared artifacts only.
IVAP training worker stays product SoT until products opt into `/v1/train/*`.

## Consequences

- Optional `boto3` / `ultralytics` deps for registry (not required for mock CI)
- Compose overlays: MinIO (`docker-compose.registry.minio.yml`), train GPU, Ops Console
- `/ready` reports `storeOk` / `trainOk`; `REGISTRY_REQUIRE_STORE` /
  `TRAIN_REQUIRE_ENGINE` gate 503 in production profiles
- One-shot NVIDIA recipe: `docs/ops/oneshot-runtime.md`
