# ADR-022 — Optional pgvector retrieval for the RAG index

## Status

Accepted (2026-12-02). Amends [ADR-012](012-postgres-ops-store.md) and [ADR-015](015-image-ocr-and-vector-rag.md),
which kept the ops store free of a vector extension.

## Context

On Postgres, a RAG query read every chunk of the project (text and JSON embedding) into the BFF
and ranked them in Python. The per-project cap of 2,000 chunks kept that workable, but each query
still moved every embedding over the wire, and the cap could not grow.

## Decision

`RAG_VECTOR_BACKEND=json|pgvector`, default `json` (nothing changes, no extension needed).

With `pgvector` (only on `OPS_STORE_BACKEND=postgres`; any other store refuses to start):

- A separate migration track, `apps/mgmt/app/ops/migrations_pgvector` (versions 1001+), runs only
  when enabled: `CREATE EXTENSION IF NOT EXISTS vector`, a `vector` column and `dims` next to the
  JSON embedding, backfilled from it, and an index on `(project_id, engine, dims)`.
- The ledger knows both tracks, so turning pgvector off again still starts (1001 is not taken for a
  newer schema). The JSON column stays, so nothing is lost either way.
- A query asks Postgres for the nearest `max(50, 10 x top_k)` chunks of the same project, engine
  and size by cosine distance (`<=>`), then the BFF applies the same cosine + lexical rerank.
  Responses add `retrieval: scan | pgvector`; `index` stays `postgres` (it is an enum in the contract).
- `RAG_MAX_CHUNKS_PER_PROJECT` (default 2000) is now a setting.

Exact search inside one project is fast at these sizes. No HNSW index yet: an approximate index
with a per-project filter needs care (filtering after the index scan drops recall). Revisit when a
project needs hundreds of thousands of chunks.

## Consequences

The pgvector path can drop a chunk that ranks low by cosine but high on lexical overlap, when it
falls outside the candidate set; with the default sizes the candidate set covers whole projects.
`test_rag_pgvector.py` checks: same ranking as the scan, nearest candidates under a small limit,
backfill on enable, safe disable, project and engine isolation, and the startup refusal. CI runs
Postgres from the `pgvector/pgvector:pg16` image; the extension is installed only in the databases
those tests create.
