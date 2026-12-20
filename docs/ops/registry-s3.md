# Registry — S3/MinIO artifacts + Ultralytics train

Model-registry + train HTTP on **:8091** (`apps/registry`).

| Mode | Compose | Backend | CI? |
|---|---|---|---|
| Mock + stub train | `docker-compose.registry.yml` | `mock` / `stub` | Yes |
| FS artifacts | same + `REGISTRY_BACKEND=fs` | local disk | Dev |
| **MinIO durable** | `+ docker-compose.registry.minio.yml` | `s3` | No |
| **GPU train** | `+ docker-compose.registry.gpu.yml` | `TRAIN_BACKEND=ultralytics` | No |

## MinIO overlay

```bash
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.registry.yml \
  -f deploy/docker-compose.registry.minio.yml up --build -d
```

- API `:9000` · Console `:9001` (default `minioadmin` / `minioadmin`)
- Registry env: `REGISTRY_BACKEND=s3`, `REGISTRY_S3_ENDPOINT=http://minio:9000`, `REGISTRY_REQUIRE_STORE=true`
- Metadata index stays under `REGISTRY_DATA_DIR/index.json`; blobs at `s3://$BUCKET/blobs/{sha256}`
- Ops dataset, gallery, and generated images use that same `blobs/{sha256}` key. The BFF reads `REGISTRY_BACKEND` and `REGISTRY_S3_*`. Image metadata is the ops store, not `index.json`. Set `REGISTRY_BACKEND=s3` in the environment so mgmt and registry agree (the minio overlay default applies to the registry service).

## GPU train overlay

```bash
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.registry.yml \
  -f deploy/docker-compose.registry.gpu.yml \
  -f deploy/docker-compose.registry.minio.yml up --build -d
```

| Variable | Prod GPU default | Notes |
|---|---|---|
| `TRAIN_BACKEND` | `ultralytics` | CI keeps `stub` |
| `TRAIN_DEVICE` | `0` | Ultralytics device id / `cuda:0` |
| base weights | `/models/yolov8n.pt` | A bare name such as `yolov8n.pt` resolves to the image file under `/models` before Ultralytics tries to download |
| `TRAIN_REQUIRE_ENGINE` | `true` | `/ready` 503 if ultralytics missing |
| `TRAIN_AUTO_REGISTER` | `true` | Writes weights into the store |
| `TRAIN_MAX_ATTEMPTS` | `3` | Total attempts per job. A failed run is retried; config errors (missing dataset, bad yaml) are not (ADR-023) |
| `TRAIN_RETRY_BACKOFF_SECONDS` | `30` | Wait before a retry, doubled each time, capped at 300 s |
| `TRAIN_AUTO_RESUME` | `true` | At startup, re-queue jobs a stopped registry left queued or running; `false` marks them failed |

A retry, a restart recovery, and `POST /v1/train/jobs/{jobId}/resume` (failed or cancelled jobs)
all continue from the job's `TRAIN_WORK_DIR/jobs/{jobId}/runs/{jobId}/weights/last.pt` when
Ultralytics wrote one. The job shows `attempts`, `maxAttempts`, and `resumedFrom`.

### Offline compare and the promote gate (ADR-024)

`POST /v1/models/{key}/compare` with `{"candidate": "v2", "datasetUri": "...", "metric": "mAP50-95", "tolerance": 0.01}`
scores the candidate and the production version (or `baseline`) with `YOLO.val` on the same data
(`TRAIN_DEVICE`), in the background. Poll `GET /v1/models/{key}/compare/{compareId}`. The stub
backend reads `mAP50-95` / `mAP50` from each version's stored metrics and marks the result `synthetic`.

| Var | Value | Notes |
|---|---|---|
| `REGISTRY_PROMOTE_GATE` | `off` | `compare`: activate, deploy with activate, register with activate, and train auto-activate of a version other than production return 409 `promote_gated` until that version's latest comparison against the current production passed. The first version of a key and rollback are not gated |

### Dataset URIs

- `file:///path/to/data.yaml` (or dataset dir with `data.yaml`)
- `s3://bucket/prefix/` — pulled with the same `REGISTRY_S3_*` credentials (MinIO OK)

IVAP training worker remains product SoT until products point jobs at `/v1/train/*`
(optional dual-path via `AI_CORE_MGMT_URL` / `AI_CORE_REGISTRY_URL`; Postgres stays catalog SoT).

Thin dataset stage: `POST /v1/datasets/stage` → `datasetUri`. Activate/deploy materializes
into `REGISTRY_MATERIALIZE_DIR` (shared with vision); see ADR-008.

### Verify

```bash
curl -s http://127.0.0.1:8091/ready
# storeOk / trainOk true when REQUIRE_* flags set and probes pass
```
