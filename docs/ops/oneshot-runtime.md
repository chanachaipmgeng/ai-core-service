# One-shot production bring-up (NVIDIA host)

Single recipe to stand up **gateway + face.gpu + vision.gpu + registry(+MinIO) + train GPU + mgmt + console** on a GPU host. CI and this Cloud VM stay on **mock/stub** — do not require CUDA here.

Also see: [`face-gpu.md`](./face-gpu.md) · [`vision-gpu.md`](./vision-gpu.md) · [`registry-s3.md`](./registry-s3.md)

## Host prerequisites

| Need | Who |
|---|---|
| NVIDIA driver + `nvidia-smi` | face.gpu, vision.gpu, registry.gpu (train) |
| [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) | same |
| Disk for CUDA images + weights | ~tens of GB first build |
| `GOOGLE_API_KEY` (optional OpenAI / ElevenLabs) | **gateway** LLM / STT / TTS / embeddings / Nano Banana 3 images only |
| Shared API key | `CORE_API_KEYS` on core = `AI_CORE_API_KEY` on products |

**CPU-only OK:** gateway, mgmt, console, MinIO, registry with `mock|fs` + `TRAIN_BACKEND=stub`, face/vision mock images.

**NVIDIA required:** face InsightFace CUDA, vision Ultralytics CUDA, registry ultralytics train CUDA.

## One compose command

From repo root (after `cp -n .env.example .env` and setting `CORE_API_KEYS` + `GOOGLE_API_KEY`):

```bash
docker compose \
  -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.face.gpu.yml \
  -f deploy/docker-compose.vision.yml \
  -f deploy/docker-compose.vision.gpu.yml \
  -f deploy/docker-compose.registry.yml \
  -f deploy/docker-compose.registry.gpu.yml \
  -f deploy/docker-compose.registry.minio.yml \
  -f deploy/docker-compose.mgmt.yml \
  -f deploy/docker-compose.console.yml \
  up --build -d
```

| Service | Port | Overlay role |
|---|---|---|
| gateway | **8088** | CPU; needs provider keys for live LLM/STT/TTS/embeddings/images |
| face | **8089** | `face.gpu` → InsightFace `cuda:0` |
| vision | **8090** | `vision.gpu` → Ultralytics `cuda:0` |
| registry | **8091** | `registry.gpu` train + `registry.minio` S3 blobs |
| minio | **9000** / console **9001** | durable artifacts |
| console | **8092** | Ops SPA |
| mgmt | **8093** | BFF status, `/v1/core/*` proxy, jobs, per-project limits |
| postgres | **5432** | mgmt overlay; projects, key hashes, usage, audit, in-process jobs, controls, GPU reports |

The mgmt overlay's Postgres is the ops database (dev login `ai_core` / `ai_core`). It keeps the rate window, spent tokens (rebuilt from usage on startup), the circuit breaker, and GPU reports. A memory ops store drops those on restart.

Omit GPU overlays (and MinIO) for a CPU mock stack — use only the base `docker-compose.*.yml` files without `*.gpu.yml` / `*.minio.yml`.

### Multi-GPU note

Default overlays pin `CUDA_VISIBLE_DEVICES=0` / `NVIDIA_VISIBLE_DEVICES=0`. To split GPUs (e.g. face on 0, vision on 1), override per service in a local compose override or env before `up`.

## Product env (after core is healthy)

Prefer **one** mgmt entry:

```bash
AI_CORE_MGMT_URL=http://<ai-core-host>:8093
AI_CORE_API_KEY=<same as CORE_API_KEYS>
```

Optional direct URLs (override mgmt resolve). They skip BFF quota and audit, and they stop
answering from other hosts when `UPSTREAM_BIND=127.0.0.1` (`docs/ops/security-baseline.md`):

```bash
AI_CORE_URL=http://<ai-core-host>:8088          # or AI_CORE_GATEWAY_URL
AI_CORE_FACE_URL=http://<ai-core-host>:8089
AI_CORE_VISION_URL=http://<ai-core-host>:8090
AI_CORE_REGISTRY_URL=http://<ai-core-host>:8091
```

| Product | Typical needs |
|---|---|
| SentinelVision | mgmt or face+vision+gateway |
| IVAP_CLOUD_PLATFORM | mgmt or face+vision+registry (train stays product SoT until you point env) |
| AI_Portfolio | mgmt or gateway (+ `GOOGLE_API_KEY` on gateway) |
| myTask | mgmt or gateway |

**Ready-model loop:** registry activate/deploy writes `{modelKey}.pt` into the shared
`vision_models` volume (`REGISTRY_MATERIALIZE_DIR=/models`). Product vision
`modelId` must equal registry `modelKey`. Stage datasets via
`POST /v1/datasets/stage` → `datasetUri` for `/v1/train/jobs`. Ops Console
Registry panel: **Promote & smoke** and **Rollback** (previous production
artifact, materialize, vision reload, detect smoke). Train lab shows the job
queue, loss/accuracy, logs, and worker status (`available: false` until a
worker POSTs GPU metrics).

Optional IVAP train dual-path (no product PR required for core): keep Postgres as
job/catalog SoT; when ready, point jobs at mgmt/registry
`POST /v1/core/registry/v1/train/jobs` (or `AI_CORE_REGISTRY_URL`) with a staged URI.
Triton clients in core remain stubs — detect stays on the in-process engines. On the GPU host, fill the mgmt BFF settings below. This compose file does not start Triton, vLLM, or TGI.

### Serving URLs (mgmt BFF)

Same names in `.env.example`, `deploy/docker-compose.mgmt.yml`, BFF settings, and the Ops Console Adapters and Settings screens. Health is a probe. Chat and infer stay off until that URL answers. A Triton probe does not set `live`, and Triton infer stays 503.

```bash
TRITON_URL=http://<triton-host>:8000
VLLM_URL=http://<vllm-host>:8000
TGI_URL=
LLM_MODEL_ID=<model id on that server>
# When both VLLM_URL and TGI_URL are set:
# LLM_SERVING_BACKEND=vllm
```

Leave a URL empty if that server is not up. An empty URL is not called. The console shows configured versus not and does not send a chat or infer request.

**Still needs the card:** the Triton, vLLM, or TGI process itself; face InsightFace CUDA; vision Ultralytics CUDA; registry train CUDA. This repository does not route vision or face detect through Triton.

Do **not** move CCTV / attendance / PPE ROI / galleries / GraphRAG into ai-core.

## Verify

```bash
curl -s http://127.0.0.1:8088/health
curl -s http://127.0.0.1:8089/ready   # engine=insightface modelLoaded=true device=cuda:0
curl -s http://127.0.0.1:8090/ready   # engine=ultralytics modelLoaded=true device=cuda:0
curl -s http://127.0.0.1:8091/ready   # backend=s3 trainBackend=ultralytics storeOk/trainOk true
curl -s -H "X-API-Key: $CORE_API_KEYS" http://127.0.0.1:8093/v1/mgmt/status
```

Ops Console: `http://<host>:8092` (Settings → key + mgmt same-origin).

## What needs which secret

| Secret / flag | Required for |
|---|---|
| `CORE_API_KEYS` | All HTTP processes + products |
| `GOOGLE_API_KEY` | Gateway Gemini LLM / STT / TTS / embeddings / Nano Banana 3 images |
| `OPENAI_API_KEY` | Optional Whisper STT |
| `ELEVENLABS_API_KEY` | Optional ElevenLabs TTS |
| MinIO root / `REGISTRY_S3_*` | Registry S3 overlay (defaults `minioadmin`) |

Without `GOOGLE_API_KEY`, gateway `/health` stays 200 but LLM/STT/TTS/image routes return **503**.

## CI

`bash scripts/test_all.sh` forces mock/stub. Never enable InsightFace, Ultralytics CUDA, or MinIO in pytest.
