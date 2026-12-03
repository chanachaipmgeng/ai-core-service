# ADR-024 — Offline compare and the promote gate

## Status

Accepted (2026-12-04). Extends [ADR-009](009-ops-promote-rollback-playground.md) (promote, smoke, rollback) and
[ADR-023](023-train-retry-and-resume.md) (train auto-activate).

## Context

Promote & smoke (ADR-009) checks that the new weight loads and detects something. It does not check
that it detects better than the weight it replaces. A train run with a bad dataset, or a fine-tune
that forgot classes, could be activated (by hand or with `TRAIN_AUTO_ACTIVATE=true`) and only be
noticed by a product. The BFF guardrail eval gate (ADR-014) is per project and about text safety,
not detection quality.

Live shadow traffic (send each frame to both models) needs request mirroring in vision and a store
of paired predictions. That is a larger change, and frames belong to products. An offline
comparison on a validation set the operator chooses answers the main question first.

## Decision

In `apps/registry` only. No new process and no vision change.

- **Compare.** `POST /v1/models/{modelKey}/compare` `{candidate, baseline?, datasetUri?, metric,
  tolerance, imgsz}` returns 202 and a `ModelComparison`. The baseline defaults to the current
  production version. Both versions must exist and differ. A background task scores both on the same
  data and sets `candidateScore`, `baselineScore`, `delta`, and `passed`
  (`candidateScore >= baselineScore - tolerance`). `GET .../compare` lists them, newest first;
  `GET .../compare/{compareId}` polls one.
- **Evaluators.** `TRAIN_BACKEND=ultralytics` writes each artifact to `TRAIN_WORK_DIR/compare/...`
  and runs `YOLO(weights).val(data=datasetUri, imgsz, device=TRAIN_DEVICE)`; `mAP50-95` is
  `box.map`, `mAP50` is `box.map50`. A missing `datasetUri` or artifact fails the comparison. The
  stub (CI) reads the metric from each version's stored metrics, else a hash of the version, and
  marks the row `synthetic: true` so nobody mistakes it for a measurement.
- **Gate.** `REGISTRY_PROMOTE_GATE=off|compare` (default `off`; any other value stops startup).
  With `compare`, activate, deploy with `activate`, and register with `activate` of a version other
  than the current production return 409 `promote_gated` unless the latest completed comparison of
  that version against the current production passed. A comparison against an older production
  does not count. The first version of a key, re-activating production, and rollback are not gated:
  rollback is the way out of a bad promote and must never be blocked. Train auto-activate under the
  gate registers the weight as staging and records `metrics.autoActivateSkipped`.
- **Storage.** Comparisons are kept in process with mock storage and in
  `REGISTRY_DATA_DIR/compare.json` otherwise (last 500). A comparison running when the process
  stopped is marked failed at startup.

## Consequences

- An operator can see a number before promoting, and a deployment can require it.
- The gate is registry-wide, not per project. Per-project policy stays in the BFF (ADR-014).
- Scores are only as good as the validation set; core does not choose or version it (dataset
  lineage is a separate decision).
- Live shadow A/B on real traffic is still open.
