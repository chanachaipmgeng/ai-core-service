# Observability / การติดตามระบบ

Every process (gateway, face, vision, registry, mgmt) has the same three signals. The code is
`libs/ai_core_common/observability.py`, one module every app imports (`PYTHONPATH` and each image
include `libs/`).

## Request id

- A caller's `X-Request-Id` is kept when it is 1–128 characters of `A-Z a-z 0-9 . _ : -`.
  Anything else is replaced with a new id.
- The id is on `request.state.request_id`, in every error body (`requestId`), in every log line,
  and on the response `X-Request-Id`.
- The BFF proxy forwards `X-Request-Id` and `traceparent` to the upstream process, so one id
  follows a call from the product through the BFF into face, vision, gateway, or registry.

## Logs

| Setting | Values |
|---|---|
| `LOG_FORMAT` | `text` (default) or `json` |
| `LOG_LEVEL` | `INFO` (default), `DEBUG`, `WARNING`, ... |

`json` writes one object per line:

```json
{"ts":"2026-12-01T16:29:42.097+00:00","level":"info","service":"mgmt","logger":"ai_core.access","msg":"request","request_id":"996f...","method":"GET","route":"/v1/core/jobs/{job_id}","status":404,"duration_ms":38.47}
```

The middleware writes the access line itself (with route template and request id), so the uvicorn
access logger is turned off. Bodies, keys, and query strings are never logged.

## Metrics

`GET /metrics` (Prometheus text format, no extra dependency). `METRICS_ENABLED=false` returns 404.
Scrape it on the internal network; do not route `/metrics` through the public ingress.

| Metric | Type | Labels |
|---|---|---|
| `ai_core_http_requests_total` | counter | `service`, `method`, `route`, `status` |
| `ai_core_http_request_duration_seconds` | histogram | `service`, `method`, `route` |
| `ai_core_http_requests_in_flight` | gauge | `service` |
| `ai_core_process_start_time_seconds` | gauge | `service` |

`route` is the matched template (`/v1/models/{key}`), never the raw path. A path that matches no
route is `unmatched`. On the BFF, every proxied call is `/v1/core/{process}/{path:path}`; a call the
door refuses before routing (401, 403, 413, 429) is `unmatched` with its status.

Each replica keeps its own counters (Prometheus sums them). They reset on restart.

Starter alerts:

```promql
# 5xx ratio above 2% for 10 minutes
sum by (service) (rate(ai_core_http_requests_total{status=~"5.."}[5m]))
  / sum by (service) (rate(ai_core_http_requests_total[5m])) > 0.02

# p95 latency per route
histogram_quantile(0.95, sum by (service, route, le) (rate(ai_core_http_request_duration_seconds_bucket[5m])))
```

## Not yet

- OpenTelemetry spans (the `traceparent` header already passes through the BFF)
- Queue depth, job outcome, GPU utilisation, and per-project quota metrics
