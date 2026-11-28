# ADR-003 — Phase 2B vision-inference boundaries

## Status

Accepted (2026-11-28)

## Context

IVAP runs Ultralytics YOLOv8 (detect / pose / seg) inside the AI worker via
`ivap_vision` adapters; Sentinel runs a dedicated people lane with YOLOv8n ONNX
(`people_yolo.py`). Both keep pipeline ROI, event filters, PPE logic, and
tenant model catalogs product-local. Phase 2 face already split GPU face off the
CPU gateway — YOLO must not land in `:8088` or `:8089` either.

## Decision

Phase 2B ships a **separate** FastAPI process `apps/vision` on port **8090**:

- Stateless HTTP: `/v1/vision/detect`, `/v1/vision/detect/batch`, `/v1/vision/models`
- Detection payload aligned with IVAP `YOLODetector.predict` rows:
  `bbox` `[x1,y1,x2,y2]`, `confidence`, `label`, `classId` (optional `trackId` reserved)
- Auth: same service `X-API-Key` (`CORE_API_KEYS`)
- Engine switch: `VISION_ENGINE=mock|ultralytics|onnx`
  - CI / default scaffold uses `mock` (no CUDA / weights / Ultralytics)
  - `ultralytics` wraps local `.pt` / Ultralytics YOLO (IVAP-shaped)
  - `onnx` wraps ONNX Runtime letterbox+NMS (Sentinel people-lane shaped)
- Optional in-process GPU queue (FIFO; no cross-request tracker state)
- Triton YOLO client is a **stub seam** only

**Out of scope for this ADR / scaffold:**

- Pipeline orchestration, ROI zones, PPE / custom_logic, event emit, ByteTrack
  across HTTP requests
- Model-registry / weight promotion / training-worker
- Consumer cutover (IVAP worker / Sentinel people lane) — document future flag
  `AI_CORE_VISION_URL` + key only
- Face endpoints (remain on `:8089`)

OpenAPI in `contracts/openapi.yaml` remains the contract SoT for gateway, face,
and vision.

## Consequences

- Three deployables: CPU gateway `:8088`, face `:8089`, vision `:8090`
  (`deploy/docker-compose.vision.yml`)
- Prod GPU overlay: `Dockerfile.vision.gpu` + `docker-compose.vision.gpu.yml`
  (`docs/ops/vision-gpu.md`); CI stays `VISION_ENGINE=mock`
- Products keep local YOLO until a later cutover PR
- Mock engine guarantees pytest without GPU or weight downloads
