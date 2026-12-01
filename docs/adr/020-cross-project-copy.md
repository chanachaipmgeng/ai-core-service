# ADR-020 — Cross-project copy for operators

## Status

Accepted (2026-12-01)

## Context

Every ops row is isolated by `project_id`. An operator who had prepared training images or RAG
documents in one project (a lab, a pilot) had to upload or ingest them again in another.
`docs/ops/remaining-work.md` item 2 asked for one BFF workflow the service key can run to copy a
media row, a `datasetUri`, or a RAG document to a project the operator names, while a project key
still sees only its own rows. No SSO.

## Decision

`POST /v1/mgmt/copy`, service `X-API-Key` only (like the rest of `/v1/mgmt`):

```json
{"kind": "media" | "rag", "fromProjectId": "lab", "toProjectId": "prod", "ids": ["..."]}
```

- **media**: a new row in the target with the same kind, label, filename, content type, size,
  `sha256`, and `storageUri`. No bytes are copied; both rows point at the same
  content-addressed blob, which deleting a row never removes.
- **rag**: a new `document_id`, and chunks `{new_id}:{n}` with the same text, vectors, and engine,
  through the existing `RagStore.add`. memory, fs, and postgres need no new store method.
- The copy is independent: deleting either side leaves the other.
- All ids must exist in the source, and the target must have room (`MEDIA_CAP` images, 2000 RAG
  chunks), or nothing is copied (404 naming the missing ids, or 413). At most 100 ids per call;
  duplicates are ignored. `fromProjectId` and `toProjectId` must differ.
- Media needs both projects in the ops store, because media rows only exist there. RAG also
  accepts env-key projects (`PROJECT_API_KEYS`, `CORE_API_KEYS`), which can already use RAG.
- One audit row on the target project (`POST /v1/mgmt/copy`, 0 tokens) records the source project
  and ids.
- Ops Console: a "Copy to…" control on each row of Datasets / Gallery and RAG documents. It is
  hidden when the key cannot list projects (a project key).

## Not copied: `datasetUri`

A staged dataset is not owned by a project (ADR-019). Any key with the `registry` scope can
already train on any `datasetUri`, so a cross-project copy would change nothing. Scoping datasets
to projects is a separate decision.

## Consequences

- A project key cannot reach `/v1/mgmt/copy` (401), and on `/v1/core/*` another project's id is
  still 404.
- Capacity is checked before writing. A concurrent writer can still fill the target between the
  check and the write; then the store's own limit refuses the remaining rows.
- OpenAPI is v0.14.0.
