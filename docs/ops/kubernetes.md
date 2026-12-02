# Kubernetes (Helm)

Chart: `deploy/helm/ai-core`. Compose stays the local and single-host path.

## What the chart runs

| Component | Kind | Notes |
|---|---|---|
| `mgmt` (BFF :8093) | Deployment + HPA (2-6) + PDB (minAvailable 1) | the only door; spread across nodes |
| `worker` | Deployment | `python -m app.jobs.worker`, consumes the Redis job queue |
| `gateway`, `face`, `vision`, `registry` | Deployment + ClusterIP | reachable only from `mgmt` and `worker` (NetworkPolicy) |
| `console` (:8092) | Deployment + ConfigMap | nginx proxies `/v1/` to the BFF only |
| migrations | pre-install/pre-upgrade Job | only with `mgmt.migrations=hook` |

Postgres and Redis are not in the chart. Use managed services.

## Several BFF replicas

The defaults are the multi-replica settings:

- `OPS_STORE_BACKEND=postgres`: projects, keys, usage, audit, media metadata, RAG index, stream
  sources, guardrail evals (ADR-021)
- `JOB_QUEUE_BACKEND=redis` + the `worker` Deployment: any replica accepts a job, the worker runs it
- `CONTROLS_BACKEND=redis`: one rate window, quota and circuit breaker across replicas

Each pod runs `mgmt.workers` uvicorn processes (`WEB_CONCURRENCY`, default 1, about 250 req/s
each within the SLOs). More than one process needs the three settings above; the BFF refuses to
start otherwise. Postgres connections: every process has its own pool of up to
`OPS_DB_POOL_MAX` (default 10). Budget `pods x workers x OPS_DB_POOL_MAX` + the worker pods below
the database's `max_connections`, or put PgBouncer (transaction mode) in front.

With `memory` backends run one replica (`mgmt.autoscaling.enabled=false`, `mgmt.replicas=1`).

## Secret

Create it with your secret manager. Keys:

| Key | Used by |
|---|---|
| `CORE_API_KEYS` | the BFF (client and service keys) |
| `UPSTREAM_API_KEY` | the BFF's `PROXY_API_KEY` and the upstreams' `CORE_API_KEYS`. No client holds it |
| `OPS_DATABASE_URL` | BFF, worker, migration Job |
| `REDIS_URL` | BFF, worker |
| optional | `JOB_WEBHOOK_SECRET`, `GOOGLE_API_KEY`, `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`, `REGISTRY_S3_ACCESS_KEY`, `REGISTRY_S3_SECRET_KEY` |

```bash
kubectl -n ai create secret generic ai-core-secrets \
  --from-literal=CORE_API_KEYS="$(openssl rand -hex 24)" \
  --from-literal=UPSTREAM_API_KEY="$(openssl rand -hex 24)" \
  --from-literal=OPS_DATABASE_URL='postgresql://ai_core:...@db:5432/ai_core' \
  --from-literal=REDIS_URL='redis://redis:6379/0'

helm upgrade --install ai-core deploy/helm/ai-core -n ai \
  --set secrets.existingSecret=ai-core-secrets \
  --set image.registry=registry.example.com/ai-core \
  --set corsAllowOrigins=https://ai-core-console.example.com
```

`appEnv=production` (default) makes every process refuse to start on a dev key, a key under 24
characters, `CORS_ALLOW_ORIGINS=*`, a missing or shared upstream key, or a default database
password. `secrets.create` (chart-made Secret) is refused in production.

## Security defaults

- Pods run as UID 10001 (console: 101), `runAsNonRoot`, read-only root filesystem, no privilege
  escalation, all capabilities dropped, `RuntimeDefault` seccomp, no service-account token.
  Writable paths are `emptyDir` or PVC mounts (`/tmp`, `/home/app`, `/app/data`, `/data/registry`, `/models`).
- NetworkPolicy (`networkPolicy.enabled`, needs a CNI that enforces it):
  - upstreams: ingress only from `mgmt` and `worker` pods (and registry to vision for reloads)
  - `mgmt`: from `networkPolicy.bffFrom` (any source when empty) and the console
  - `worker`: ingress only from `metricsFrom` to its `metrics` port (9100); none when that is empty
  - `metricsFrom`: add your Prometheus namespace to scrape `/metrics`
- The Ingress (optional) routes `/v1/` to the BFF and returns 404 for `/metrics`.

## GPU

```yaml
face:   { image: ai-core-face-gpu,   gpu: 1, env: { FACE_ENGINE: insightface } }
vision: { image: ai-core-vision-gpu, gpu: 1, env: { VISION_ENGINE: ultralytics } }
registry: { env: { REGISTRY_BACKEND: s3, TRAIN_BACKEND: ultralytics }, gpu: 1 }
persistence: { models: { enabled: true } }   # ReadWriteMany: registry writes, vision reads
```

`gpu: N` adds `nvidia.com/gpu: N` to the limits. Add `nodeSelector` / `tolerations` for GPU nodes.

## RAG on pgvector

`mgmt.ragVectorBackend=pgvector` needs the `vector` extension available on the database (most
managed Postgres offer it; the migration runs `CREATE EXTENSION IF NOT EXISTS vector`, which needs
the privilege to do so). See ADR-022.

## Migrations

- `mgmt.migrations=startup` (default): each replica applies pending files at startup under a
  Postgres advisory lock (ADR-018).
- `mgmt.migrations=hook`: a pre-install/pre-upgrade Job runs `python -m app.ops.migrate up`, and
  replicas only check. Needs `secrets.existingSecret` (the hook runs before chart resources exist).

## Verified

`helm lint` and `helm template` run in CI for `ci/{prod,dev,full}-values.yaml`. Before merging, the
three rendered sets passed a server-side dry run on Kubernetes 1.31 (k3s), and the production
render was run container by container (same env, UID, read-only root) against Postgres and Redis:
BFF and worker ready, migrations 1-4 applied, client key refused on an upstream port, a stream
job registered on the BFF and executed by the worker, idempotent replay, OCR job on the
read-only filesystem. NetworkPolicy enforcement itself was not exercised (no pod runtime in that
sandbox); check it on your cluster:

```bash
kubectl -n ai run np-probe --rm -it --image=curlimages/curl --restart=Never -- \
  curl -s -m 3 -o /dev/null -w '%{http_code}\n' http://ai-core-gateway:8088/health   # expect a timeout
```
