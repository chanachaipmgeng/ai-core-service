# SLOs and load test

## Targets (per BFF, measured at the door)

| Path | Availability | Latency |
|---|---|---|
| `GET /health` | 99.9% | p95 < 50 ms, p99 < 150 ms |
| `/v1/core/{process}/*` proxy (CPU engines) | 99.9% non-5xx | p95 < 300 ms, p99 < 800 ms added by the door + upstream |
| `/v1/core/guardrails/check` | 99.9% | p95 < 150 ms |
| `POST /v1/core/jobs` (accept) | 99.9% | p95 < 300 ms |
| job end to end (status-only job, Redis worker) | 99% succeeded | p95 < 5 s |

GPU inference latency (face, vision, LLM) is set per model once real engines run; these targets
cover the door. 429 (rate, quota) and the per-project 503 (`circuit_open`) are the controls doing
their job and count against the project, not against availability.

Error budget: 0.1% of requests per 30 days (about 43 minutes of full outage).

## How to run

`scripts/load/bff.js` (k6). Its thresholds are the targets above, so a run that misses one exits
non-zero.

```bash
docker run --rm --network host -v "$PWD/scripts/load:/s" grafana/k6:0.55.0 run \
  -e BASE_URL=http://127.0.0.1:8093 -e API_KEY="$KEY" -e RATE=40 -e DURATION=60s /s/bff.js
```

`RATE` is requests per second for each of health, proxy and guardrails; jobs run at `RATE/4`
(total about `3.25 x RATE`). Give the key's project a rate limit and token quota above the load,
and raise `JOB_MAX_ACTIVE_PER_PROJECT`, or the door answers 429/503 by design.

## Baseline (2026-12-01)

One BFF replica (one uvicorn process) and one Redis worker in containers, production settings from
the Helm chart (`APP_ENV=production`, non-root, read-only root), Postgres 16 ops store, Redis queue
and controls, local CPU embeddings on the gateway. 4 vCPU sandbox; treat the numbers as relative.

| Total load | Result |
|---|---|
| 140 req/s | all targets met (proxy p95 20 ms, job end to end p95 31 ms) |
| 280 req/s | all targets met with the per-project in-flight cap lifted (p95 59 ms, health p95 2 ms) |
| 280 req/s, default cap `BREAKER_MAX_INFLIGHT=8` | 1.1% fast 503 `circuit_open` for that one project: load shedding, as designed |
| above ~280 req/s | one process saturates: latency climbs, no errors |

After the connection pool (2026-12-02), same setup:

| Total load | Result |
|---|---|
| 280 req/s, 1 uvicorn process | all targets met, proxy p95 15 ms (was 59 ms on one shared connection) |
| 390 req/s, 1 process | saturated: p95 > 25 s, health p95 1.3 s. The limit is now the one Python process (CPU), not Postgres |
| 390 req/s, 3 processes (`WEB_CONCURRENCY=3`) | all targets met, proxy p95 10 ms |
| 560 req/s, 3 processes | all targets met, proxy p95 22 ms, health p95 2 ms, job end to end p95 36 ms |

Capacity planning: about 250 req/s per BFF process at these targets. Add processes per pod
(`mgmt.workers`, ~1 CPU each) or pods (HPA).

What the load test found and fixed before this baseline:

1. **Redis controls lost updates and locked a project out.** A spin-lock gave up under contention,
   `finish()` ignored that, and the in-flight counter stuck at its cap: every later request got 503
   with no traffic at all. Now one atomic Lua call per admit/finish, in-flight slots are leases
   that expire (`CONTROLS_INFLIGHT_LEASE_SECONDS`), and shared times are wall-clock. At 280 req/s
   errors went from 68.8% to 0% (cap lifted). `test_redis_controls.py` covers contention across
   two replicas, lease expiry, and Python/Lua parity on random sequences.
2. **Postgres calls blocked the event loop.** The key lookup and the usage/audit writes are
   synchronous psycopg calls; they ran on the event loop, so at 280 req/s p95 was 2-12 s and even
   `/health` took ~1 s. They now run in a worker thread: p95 59 ms at the same load.

## Next capacity steps

- Done: one Postgres connection pool per process (`OPS_DB_POOL_MIN` / `OPS_DB_POOL_MAX`), shared by
  the ops store, job queue and RAG index; dead connections are replaced on checkout.
- Batch usage/audit writes (accept a small loss window on crash, or write through Redis first).
- Run the load test against a staging cluster with the HPA on and record replicas vs throughput.
