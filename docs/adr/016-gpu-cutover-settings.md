# ADR-016 — GPU cutover settings and scanned PDF OCR

## Status

Accepted (2026-11-30)

## Context

A GPU host should pick up serving by pulling `main` and filling a few environment variables. Those names were split across comments, missing from the mgmt compose file, and absent from the Ops Console. The console also offered a chat form that looked like a try button while Triton infer is still refused.

PNG and JPEG OCR already runs on CPU with RapidOCR. A PDF with no text layer still returned the empty `pypdf` layer. Rasterizing that PDF does not need a GPU.

Triton, vLLM, and TGI are not processes in this repository. Face and vision detect stay on their in-process engines.

## Decision

One set of names, in `.env.example`, `deploy/docker-compose.mgmt.yml`, the BFF settings, and the Ops Console:

| Name | Role |
|---|---|
| `TRITON_URL` | Health probe for vision and face. `live` stays false. Infer stays 503 |
| `VLLM_URL` | vLLM base URL. Chat forwards only after this URL answers |
| `TGI_URL` | TGI base URL. Same rule |
| `LLM_MODEL_ID` | Fills `model` on a chat body that omits it. Does not invent a completion |

`GET /v1/core/inference/health` returns each name with `configured` true or false, and does not echo the URL. The note is: health is a probe, and chat and infer stay off until that URL answers. A Triton probe does not set `live`. When `TRITON_URL` is empty, `TRITON_VISION_URL` and `TRITON_FACE_URL` still select that target. Those two names are not on the console checklist.

An empty URL is not called. Chat is 503 `llm_unavailable` until the selected URL answers `/health` or its info route. A URL that answers is a real `POST /v1/chat/completions`. If both `VLLM_URL` and `TGI_URL` are set, `LLM_SERVING_BACKEND` must be `vllm` or `tgi`. One URL selects that backend. The console shows configured versus not and does not send chat or infer.

A PDF with a text layer stays `pypdf` and `pixel_ocr=false`. A PDF with no text layer is rasterized with `pypdfium2` (PDFium wheel, CPU, no poppler), at most 8 pages, then read with RapidOCR. The response is `engine=rapidocr`, `pixel_ocr=true`, `live_model=false`. Recognized text is the model output. A blank page stays blank. If `pypdfium2` cannot be imported, the response is `engine=none` and says the pages were not rasterized.

## Consequences

- CI installs `pypdfium2` with the existing RapidOCR and Pillow dependencies. Pytest does not call a Triton, vLLM, or TGI server.
- Compose passes the four variables into the mgmt container and does not start those servers.
- Face GPU, vision GPU, and train GPU still need an NVIDIA host and the existing GPU overlays. Routing detect through Triton does not happen in this change.
- Live RTSP, WebRTC, CCTV ingest, dynamic batching, NVIDIA smoke, annotate editors, cross-project workflows, GraphRAG, and Neo4j stay out.
