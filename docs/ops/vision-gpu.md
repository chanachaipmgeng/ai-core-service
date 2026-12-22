# Vision process — GPU Ultralytics (production)

Stateless YOLO detect on **:8090** (`apps/vision`). Products call detect / batch / models;
**pipeline ROI, PPE logic, and tenant catalogs stay in product repos**.

| Mode | Image | `VISION_ENGINE` | Device | CI? |
|---|---|---|---|---|
| Mock (default) | `deploy/Dockerfile.vision` | `mock` | `cpu` | Yes |
| **GPU Ultralytics** | `deploy/Dockerfile.vision.gpu` | `ultralytics` | `cuda:0` | No |

## Bring up

```bash
docker compose -f deploy/docker-compose.yml \
  -f deploy/docker-compose.vision.yml \
  -f deploy/docker-compose.vision.gpu.yml up --build -d vision
```

Full stack: see [`oneshot-runtime.md`](./oneshot-runtime.md).

### Env (vision container)

| Variable | Prod GPU default | Notes |
|---|---|---|
| `VISION_ENGINE` | `ultralytics` | Keep `mock` for CI |
| `VISION_DEVICE` | `cuda:0` | |
| `VISION_DEFAULT_MODEL` | `yolov8n` | Baked into GPU image under `/models` |
| `VISION_MODELS_DIR` | `/models` | Mount extra `.pt` / PPE weights here; registry activate/deploy materializes `{modelKey}.pt` + `.meta.json` into this dir (shared volume) |
| (product) `modelId` | = registry `modelKey` | After materialize, detect with the registry key |

`POST /v1/vision/reload` drops the cached engine after materialize. Triton YOLO remains a **stub** (`VISION_TRITON_URL` set → no-op fallthrough to local engine).
| `VISION_REQUIRE_MODEL` | `true` | `/ready` → **503** until load succeeds |
| `VISION_MAX_LOADED_MODELS` | `3` | Models kept loaded at once. A cascade that alternates two models needs at least 2, or every switch reads weights again. The least recently used is evicted; lower it if GPU memory runs out |
| `VISION_ALLOW_CPU_FALLBACK` | `false` | Fail instead of silent CPU |
| `CORE_API_KEYS` | (required) | Same as products `AI_CORE_API_KEY` |

### Verify

```bash
curl -s http://127.0.0.1:8090/ready
# {"ready":true,"modelLoaded":true,"device":"cuda:0","engine":"ultralytics","modelId":"yolov8n"}
```

## Product runtime

```bash
AI_CORE_VISION_URL=http://<host>:8090
# or AI_CORE_MGMT_URL=http://<host>:8093
AI_CORE_API_KEY=<same as CORE_API_KEYS>
```

Custom PPE / people weights: copy `.pt` into the `vision_models` volume (or bind-mount) and set `VISION_DEFAULT_MODEL` to the stem.
