# Face process — GPU InsightFace (production)

Stateless face-inference on **:8089** (`apps/face`). Products call detect / embed /
quality / liveness / compare; **gallery / enroll / attendance stay in product repos**.
The Ops Console Datasets screen can store project-scoped face images. That list is not enroll, 1:N, or attendance, and the Face lab gallery stays in the browser.

| Mode | Image | `FACE_ENGINE` | Device | CI? |
|---|---|---|---|---|
| Mock (default) | `deploy/Dockerfile.face` | `mock` | `cpu` | Yes |
| CPU InsightFace | `Dockerfile.face` `--build-arg BUILD_ENGINE=insightface` | `insightface` | `cpu` | No |
| **GPU InsightFace** | `deploy/Dockerfile.face.gpu` | `insightface` | `cuda:0` | No |

## Host prerequisites (GPU)

1. NVIDIA driver on the host (`nvidia-smi` lists a GPU).
2. [NVIDIA Container Toolkit](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html) so Compose can reserve `driver: nvidia`.
3. Enough disk for the CUDA base + buffalo_l (~several GB). Weights are **baked** into the GPU image at build time.

## Bring up GPU face

From repo root:

```bash
cp -n .env.example .env   # set CORE_API_KEYS to a real shared key
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.face.gpu.yml up --build -d face
```

Optional with management BFF + Ops Console:

```bash
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.face.yml \
  -f deploy/docker-compose.face.gpu.yml \
  -f deploy/docker-compose.mgmt.yml \
  -f deploy/docker-compose.console.yml up --build -d
```

### Env (face container)

| Variable | Prod GPU default | Notes |
|---|---|---|
| `FACE_ENGINE` | `insightface` | Keep `mock` for CI / smoke without CUDA |
| `FACE_DEVICE` | `cuda:0` | One visible GPU per process (`CUDA_VISIBLE_DEVICES`) |
| `FACE_MODEL_NAME` | `buffalo_l` | 512-d embeddings |
| `FACE_REQUIRE_MODEL` | `true` | `/ready` → **503** until buffalo loads |
| `FACE_ALLOW_CPU_FALLBACK` | `false` | Fail load instead of silent CPU when CUDA missing |
| `FACE_GPU_WORKERS` | `2` | In-process queue workers |
| `CORE_API_KEYS` | (required) | Same value products send as `X-API-Key` / `AI_CORE_API_KEY` |

Pin a physical GPU with `CUDA_VISIBLE_DEVICES=0` (compose GPU overlay default).

### Verify

```bash
curl -s http://127.0.0.1:8089/health
# {"status":"ok","service":"face","device":"cuda:0"}

curl -s http://127.0.0.1:8089/ready
# {"ready":true,"modelLoaded":true,"device":"cuda:0","engine":"insightface","modelVersion":"buffalo_l"}
```

- `/health` — process up (always 200 once uvicorn is listening).
- `/ready` — **truthful** `modelLoaded` + `engine` + runtime `device` (after any allowed CPU fallback, `device` becomes `cpu`).
- Ops Console Face lab works against mock **or** GPU; point Settings / mgmt at `:8089` or `:8093`.

## Product runtime (no cutover code in this change)

Products already dual-path via env. Point them at GPU face (or mgmt proxy):

```bash
# Direct face process
AI_CORE_FACE_URL=http://<ai-core-host>:8089
AI_CORE_API_KEY=<same as CORE_API_KEYS>

# Or single entry via management BFF (preferred)
AI_CORE_MGMT_URL=http://<ai-core-host>:8093
AI_CORE_API_KEY=<same as CORE_API_KEYS>
# FACE_URL inside mgmt must reach the face container (compose sets FACE_URL=http://face:8089)
```

| Product | Uses face? | Fallback if unset |
|---|---|---|
| SentinelVision | Yes (enroll / WS detect·embed·quality·liveness) | Local InsightFace / Face Core |
| IVAP_CLOUD_PLATFORM | Yes (enroll extract) | Local InsightFace worker |
| AI_Portfolio / myTask | N/A | — |

Do **not** move CCTV ingest, company galleries, or attendance finalize into ai-core.

## Local non-Docker InsightFace

```bash
pip install -r requirements.txt
pip install insightface==0.7.3 onnxruntime-gpu==1.21.0 onnx   # or onnxruntime for CPU
FACE_ENGINE=insightface FACE_DEVICE=cuda:0 FACE_REQUIRE_MODEL=true \
  CORE_API_KEYS=dev-key-change-me PYTHONPATH=apps/face \
  uvicorn app.main:app --host 0.0.0.0 --port 8089
```

First run downloads buffalo_l into `~/.insightface` unless weights are pre-seeded.
Override root with `FACE_INSIGHTFACE_ROOT=/path/to/root` (models under `<root>/models`).

## CI

`scripts/test_all.sh` and `apps/face/tests` force `FACE_ENGINE=mock`. Do not enable
InsightFace or CUDA in pytest.
