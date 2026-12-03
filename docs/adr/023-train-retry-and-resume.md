# ADR-023 — Train retry, restart recovery, and resume from last.pt

## Status

Accepted (2026-12-04). Extends [ADR-006](006-object-store-and-train.md) (train backends).

## Context

A train job had one attempt. A CUDA out-of-memory error, a driver reset, or a lost worker ended it
as `failed`, and the epochs it had finished were thrown away. Worse, when the registry process
stopped while a job was `queued` or `running`, `jobs.json` kept that status. After a restart nothing
ran the job and nothing marked it, so it stayed `running` forever, and the BFF train executor kept
polling it.

Each Ultralytics attempt also trained in a fresh temporary directory, so even a manual re-run
could not find the previous `last.pt`.

## Decision

In `apps/registry` only. No new status, so the BFF executor and the console keep their status maps.

- **Attempts.** A job carries `attempts` (1 for the first run), `maxAttempts`, and `resumedFrom`.
- **Automatic retry.** A run that raises is queued again after
  `TRAIN_RETRY_BACKOFF_SECONDS × 2^(attempt-1)` (capped at 300 s) until `attempts` reaches
  `TRAIN_MAX_ATTEMPTS` (default 3). Errors a retry cannot fix fail at once: `ValueError`,
  `FileNotFoundError`, `NotADirectoryError`, `PermissionError`, `ImportError` (a missing dataset, a
  bad yaml, or ultralytics not installed). Cancel during the backoff stops the job.
- **Stable work directory.** An Ultralytics job trains in `TRAIN_WORK_DIR/jobs/{jobId}`, so every
  attempt writes the same `runs/{jobId}/weights/last.pt`. When it exists, a later attempt calls
  `YOLO(last.pt).train(resume=True)`, which restores epochs, data, and device from the checkpoint.
  The job records the path in `resumedFrom`.
- **Restart recovery.** At startup the registry settles every job a stopped process left `queued`
  or `running`. With `TRAIN_AUTO_RESUME=true` (default) and attempts left, it is queued again as a
  new attempt. Otherwise it is `failed` with an `interrupted:` error. Nothing stays `running`.
- **Manual resume.** `POST /v1/train/jobs/{jobId}/resume` re-queues a `failed` or `cancelled` job as
  a new attempt (400 for `queued`, `running`, or `completed`). It may go past `maxAttempts`, because
  an operator chose it.

Contract 0.16.0 adds the three fields and the route.

## Rejected

- **A new `interrupted` or `retrying` status.** The BFF executor, the console, and products map
  the five existing statuses. `queued` plus a log line says the same thing without breaking them.
- **Retrying every error.** A missing dataset fails the same way three times and delays the
  real error by minutes of backoff.
- **A separate scheduler or queue for train.** The registry already owns its jobs. Recovery runs in
  the same process that writes `jobs.json`.

## Consequences

- Restart recovery needs persisted jobs: `REGISTRY_BACKEND=fs|s3`, or any non-stub train backend
  (which already persists under `REGISTRY_DATA_DIR`). The mock and stub CI path has no `jobs.json`,
  so a restart there still forgets the jobs.
- Ultralytics run directories now stay under `TRAIN_WORK_DIR/jobs/` instead of a random temp
  directory. Clean old ones the same way as before. Best weights are still copied to `artifacts/`.
- A resumed attempt continues the original epoch count from the checkpoint. A changed `epochs` in a
  new request is a new job, not a resume.
- The stub runner ignores `resumeFrom`. The real resume path is unit-tested with a fake `YOLO` and
  still needs a GPU run to verify end to end.
