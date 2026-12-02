# ADR-021 — Stream sources and guardrail evals in the ops store

## Status

Accepted (2026-12-01). Changes [ADR-014](014-target-services.md) and [ADR-012](012-postgres-ops-store.md),
which kept both in the BFF process.

## Context

Stream registrations and guardrail eval results were module-level dicts in the BFF. That breaks
as soon as there is more than one process:

- A second BFF replica does not see a source registered on the first, and returns 404.
- The promote gate (a failed eval with `block_promote`) holds only on the replica that ran the
  eval. A promote routed to another replica goes through. That is a governance gap.
- The Redis worker (`python -m app.jobs.worker`) is a separate process. A `stream` job there
  fails with "Unknown source_id" even on the single-replica setup.
- A restart loses every registration and every eval.

## Decision

Both become ops-store records, on the same `OPS_STORE_BACKEND` as projects and the RAG index:

| Backend | Where |
|---|---|
| `memory` | the process (pytest default; one process only) |
| `fs` | `OPS_STORE_DIR/ops.json` keys `streams` and `guardrailEvals` |
| `postgres` | `stream_sources`, `guardrail_evals` (migration `0003`) |

`app/ops/binding.py` holds the store: the BFF lifespan binds `app.state.ops`; a process with no
lifespan (the Redis worker) builds one from settings on first use, as the RAG store already did.
The HTTP contract does not change.

## Consequences

Multiple BFF replicas need `OPS_STORE_BACKEND=postgres` (or `fs` on one host). The tests in
`apps/mgmt/tests/test_shared_state.py` run a second replica after clearing process state, and the
worker path in a separate OS process, on both fs and postgres.

Still per process: the in-flight count and half-open probe of the circuit breaker on
`CONTROLS_BACKEND=memory` (use `redis` for several replicas).
