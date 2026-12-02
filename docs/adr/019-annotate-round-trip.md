# ADR-019 — Annotate round trip through an external editor

## Status

Accepted (2026-12-01)

## Context

`POST /v1/datasets/stage` turns a zip into a `datasetUri` for train jobs, but nothing could take
that dataset out to be labeled or bring the labels back. Operators had to stage a new zip after
labeling, which gave a new `datasetUri` and broke any job or note that pointed at the old one.

`docs/ops/remaining-work.md` item 1 asked for a round trip to an external editor (CVAT or Label
Studio) that keeps the same `datasetUri`, with no editor, version CMS, or RBAC inside core.

## Decision

Three registry routes, behind the BFF as `/v1/core/registry/v1/datasets/...` (scope `registry`):

| Route | Does |
|---|---|
| `GET /v1/datasets/{datasetId}` | `datasetUri`, `revision`, `files`, `bytes`, `source` (`stage`/`import`), `editorUrl` |
| `GET /v1/datasets/{datasetId}/export` | zip of the tree the URI points at; `X-Dataset-Revision` header |
| `POST /v1/datasets/{datasetId}/import` | multipart `file` (labeled zip) and optional `expectedRevision` |

- Each stage writes `{datasetId}/stage.json`. Datasets staged before that still work: metadata is
  rebuilt from the tree on first read.
- Import unpacks into a sibling directory, then swaps it in with two renames. The URI does not
  change. Files missing from the labeled zip are removed. The original upload is deleted because it
  no longer matches. `revision` goes up by one. No history is kept.
- `expectedRevision` (the export's `X-Dataset-Revision`) makes an import 409 if someone else
  imported first, instead of silently overwriting their labels.
- `datasetId` must be 12 lowercase hex characters, the stager's own format, so a path cannot
  reach outside the stage root. `DATASET_MAX_EXTRACT_BYTES` (2 GiB default) caps what a zip may
  unpack to, for stage and import.
- A raw single-file stage has no tree to export or replace: both routes return 409.
- `ANNOTATE_EDITOR_URL` (http/https only) is returned as `editorUrl` and shown as a link. Core never
  calls the editor.
- The Ops Console Train page has an "Annotate round trip" card: Download zip for editor, Open
  editor, Upload labeled zip.
- CORS exposes `Content-Disposition` and `X-Dataset-Revision`, so a cross-origin console (dev
  mode, direct URLs) can read the export's name and revision.

The operator moves the zip: import it into the editor, label, export YOLO, upload. Core does not
check which editor produced it or validate label files.

## Rejected

- **Push to the CVAT / Label Studio API from core.** Needs editor credentials, project and task
  mapping, and per-editor format conversion. That is an editor integration, not a thin round trip.
  It can be added later behind the same routes.
- **Keep every revision.** That is the version CMS the plan rules out. Train job records already
  name the URI they used; re-export before importing if you need a copy.

## Consequences

- A train job that starts during the swap can see the old tree or the new one, not a mix, except
  for the instant between the two renames.
- Through the BFF an import is also capped by `CORE_MAX_BODY_BYTES` (16 MiB default). Raise it, or
  call the registry directly on a private network, for larger datasets. The BFF buffers the export
  response in memory.
- Datasets are not scoped by `project_id`. Any key with the `registry` scope can read and replace
  any staged dataset, as it could already stage and train.
- OpenAPI is v0.13.0.
