# Security baseline / ค่าความปลอดภัยพื้นฐาน

What every process enforces, and what an operator sets before `APP_ENV=production`.

## Production guard

`APP_ENV=production` makes a process refuse to start (it raises at startup and names the
setting, never its value) when:

| Process | Refuses when |
|---|---|
| all | `CORE_API_KEYS` is empty, holds a dev default (`dev-key-change-me`, ...), or has a key shorter than 24 characters |
| all | `CORS_ALLOW_ORIGINS` is empty or `*` |
| mgmt | `PROXY_API_KEY` is empty, or equals a `CORE_API_KEYS` / `PROJECT_API_KEYS` key |
| mgmt | `OPS_STORE_BACKEND=postgres` and `OPS_DATABASE_URL` uses a default password |
| mgmt | `JOB_WEBHOOK_ALLOW_PRIVATE=true` |
| mgmt | `GATEWAY_URL`, `FACE_URL`, `VISION_URL` or `REGISTRY_URL` points at `host.docker.internal` |

`APP_ENV=development` (default) keeps today's behavior, so pytest and local compose are unchanged.

The check lives in `libs/ai_core_common/security.py`, one module every process imports.

## Keys: clients cannot reach the upstream ports

The BFF is the only door that meters, scopes, and audits. Give the upstream processes a key no
client holds:

```env
CORE_API_KEYS=<client or service keys for the BFF>
PROXY_API_KEY=<upstream key>
UPSTREAM_API_KEYS=<same upstream key>   # compose passes it to gateway/face/vision/registry
```

Without `UPSTREAM_API_KEYS`, compose falls back to `CORE_API_KEYS` (today's behavior). A product
that calls an upstream directly (`AI_CORE_GATEWAY_URL`, ...) then needs the upstream key, which
skips quota and audit. Prefer `AI_CORE_MGMT_URL`.

Service keys are compared with `hmac.compare_digest`.

## Network: only the BFF reaches the upstreams

Compose publishes gateway, face, vision and registry (`8088`–`8091`) on `UPSTREAM_BIND`, which
defaults to `0.0.0.0` so products that call an upstream directly keep working. In production, keep
those ports on loopback and point the BFF at the compose service names:

```env
UPSTREAM_BIND=127.0.0.1
GATEWAY_URL=http://gateway:8088
FACE_URL=http://face:8089
VISION_URL=http://vision:8090
REGISTRY_URL=http://registry:8091
```

The BFF (`8093`) and the console (`8092`) stay published. Products use `AI_CORE_MGMT_URL`. An
operator on the host can still `curl 127.0.0.1:8088/health`.

`APP_ENV=production` refuses upstream URLs on `host.docker.internal`. That name reaches the
upstreams through the host's published ports, which only works when they are bound beyond
loopback. The console's legacy `/proxy/*` paths use the same route, so they stop answering. The
default mgmt path (`/v1/`) is unaffected.

`scripts/test_all.sh` fails if a compose file publishes `8088`–`8091` without `UPSTREAM_BIND`.

On Kubernetes, do not expose the upstream Services outside the cluster, and allow ingress to them
only from the BFF:

```yaml
apiVersion: networking.k8s.io/v1
kind: NetworkPolicy
metadata:
  name: ai-core-upstreams-from-bff
spec:
  podSelector:
    matchExpressions:
      - { key: app, operator: In, values: [gateway, face, vision, registry] }
  policyTypes: [Ingress]
  ingress:
    - from:
        - podSelector:
            matchLabels: { app: mgmt }
    # registry calls vision /v1/vision/reload after activate
    - from:
        - podSelector:
            matchLabels: { app: registry }
      ports:
        - { port: 8090 }
```

Adjust the labels to your manifests. A NetworkPolicy only applies when the cluster's network
plugin enforces it.

## Token cost

The BFF decides the debit. `TOKEN_COST_RULES` maps a `/v1/core/` path prefix to a cost (longest
prefix wins, else `DEFAULT_TOKEN_COST`). `X-Token-Cost` and a job's `tokens` can raise the debit,
never lower it. A bad rule fails startup.

```env
TOKEN_COST_RULES={"/v1/core/gateway/v1/llm":20,"/v1/core/jobs":10,"/v1/core/vision":2,"/v1/core/images":40}
```

## Request size

`CORE_MAX_BODY_BYTES` (16 MiB default) caps every `/v1/core/*` body. `Content-Length` is checked
before reading. A chunked body is counted while it streams. Above the cap the answer is `413
payload_too_large`. The key is checked first, so an unauthenticated caller never makes the BFF
read a body. Also set a matching limit at the ingress (for nginx, `client_max_body_size`).

## Webhooks

- http(s) only, no `user:pass@`, at most 500 characters, no redirects
- refused: private, loopback, link-local (including `169.254.169.254`), multicast, reserved,
  unspecified, IPv4-mapped forms of those, and `localhost`
- checked at submit (literal addresses) and again before delivery (after DNS)
- delivery connects to an address from that checked DNS answer, never to a second lookup
  (DNS rebinding). The request keeps the original `Host` header; HTTPS keeps the original name
  for SNI and certificate checks. If one answer is refused, the next checked one is tried
- `JOB_WEBHOOK_ALLOWED_HOSTS=hooks.example.com` limits hosts to that name and its subdomains
- `JOB_WEBHOOK_SECRET` signs each delivery:

```text
X-AI-Core-Timestamp: 1700000000
X-AI-Core-Signature: sha256=HMAC_SHA256(secret, "1700000000." + raw_body)
```

Receivers recompute the HMAC over the raw body and reject timestamps older than a few minutes.

Pinned delivery connects directly and ignores `HTTPS_PROXY` / `HTTP_PROXY` (a proxy tunnel
would do TLS against the IP instead of the original name). An egress firewall that blocks
private ranges is still a good second layer.

## CORS

`CORS_ALLOW_ORIGINS` is a comma-separated list. `*` never sends `Access-Control-Allow-Credentials`
(auth is a header, not a cookie). Production must list origins.

Exposed response headers are `Content-Disposition` and `X-Dataset-Revision` only (the dataset
export, ADR-019). Add a header there only when a browser must read it.

## Compose

Postgres publishes `5432` on `127.0.0.1` only (`OPS_POSTGRES_BIND` to change it). The BFF reaches
it by service name.

## Ops Console key

The console bundle holds no key (ADR-017). The image has no key build arg, and `vite.config.ts`
refuses to build when a `VITE_*` variable named like a credential (`KEY`, `SECRET`, `TOKEN`,
`PASSWORD`, `CREDENTIAL`) is set. nginx forwards the browser's `X-API-Key` and adds none.

Each operator pastes a key in Settings. It is kept in `sessionStorage` for that tab only and
cleared when the tab closes. Use an issued project key with the scopes the labs need. The Projects,
Keys, Usage, Audit, Datasets and status pages (`/v1/mgmt/*`) need a `CORE_API_KEYS` service key. A
script injected into the console origin could read the key while the tab is open, so keep the
console on a private network.

## Containers run as non-root

Every image runs as a non-root user: the Python images as UID/GID `10001` (the same as the GPU
images, so a shared `/models` or `/data/registry` volume keeps one owner), the console as nginx's
UID `101` (`nginx-unprivileged`, still on port 8092). Application code is root-owned and read-only
to the process. Only `/app/data`, `/data/registry`, and `/models` are writable. Each image has a
`HEALTHCHECK` on `/health` (the console on `/`).

Upgrading a host whose volumes were created by the old root containers: give them to UID 10001 once.

```bash
for v in deploy_registry_data deploy_vision_models; do
  docker run --rm -v "$v":/v alpine chown -R 10001:10001 /v
done
```

(Volume names carry the compose project prefix; `docker volume ls` shows them.)

## Not covered yet

No known gaps. Report new ones here.
