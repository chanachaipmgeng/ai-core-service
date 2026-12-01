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

`APP_ENV=development` (default) keeps today's behavior, so pytest and local compose are unchanged.

The check lives in `app/core/security.py`. Each process keeps an identical copy (every package
is named `app`). `scripts/test_all.sh` fails when the copies differ.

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

## Token cost

The BFF decides the debit. `TOKEN_COST_RULES` maps a `/v1/core/` path prefix to a cost (longest
prefix wins, else `DEFAULT_TOKEN_COST`). `X-Token-Cost` and a job's `tokens` can raise the debit,
never lower it. A bad rule fails startup.

```env
TOKEN_COST_RULES={"/v1/core/gateway/v1/llm":20,"/v1/core/jobs":10,"/v1/core/vision":2}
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
- `JOB_WEBHOOK_ALLOWED_HOSTS=hooks.example.com` limits hosts to that name and its subdomains
- `JOB_WEBHOOK_SECRET` signs each delivery:

```text
X-AI-Core-Timestamp: 1700000000
X-AI-Core-Signature: sha256=HMAC_SHA256(secret, "1700000000." + raw_body)
```

Receivers recompute the HMAC over the raw body and reject timestamps older than a few minutes.

Remaining gap: DNS can change between the check and the connect (rebinding). For full
protection, send webhook egress through a forward proxy that enforces the same rules.

## CORS

`CORS_ALLOW_ORIGINS` is a comma-separated list. `*` never sends `Access-Control-Allow-Credentials`
(auth is a header, not a cookie). Production must list origins.

## Compose

Postgres publishes `5432` on `127.0.0.1` only (`OPS_POSTGRES_BIND` to change it). The BFF reaches
it by service name.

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

- The console image builds `VITE_API_KEY` from `CORE_API_KEYS`, so that key is readable in the
  browser bundle. Keep the console on a private network until it uses an issued, scoped key.
- Upstream ports are still published for the dual path. On Kubernetes, use NetworkPolicy so only
  the BFF reaches them.
