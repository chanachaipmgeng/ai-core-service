# ADR-015 — Image OCR and a per-project RAG index

## Status

Accepted (2026-11-30). Scanned PDF rendering is decided in [ADR-016](016-gpu-cutover-settings.md).

## Context

[ADR-014](014-target-services.md) put OCR and RAG on the Mgmt BFF. Text and digital PDF text layers were real. PNG and JPEG bytes returned `engine=none` and no text. The RAG index lived only in the BFF process, so a restart dropped every project's chunks. [ADR-012](012-postgres-ops-store.md) already swaps `memory`, `fs`, and `postgres` for ops rows and rejects a vector extension.

Callers need the words in a raster image, and a query that still hits the same project's chunks after a restart. This is not a second public port, not GraphRAG, and not Neo4j.

## Decision

Both stay on `:8093` under `/v1/core/*`.

- **Image OCR.** PNG and JPEG are read with RapidOCR (`rapidocr-onnxruntime`), an ONNX model that runs on CPU. The response uses `engine=rapidocr`, `pixel_ocr=true`, and the recognized lines. `live_model` stays false: the recognizer is in-process, not Triton and not a remote server. Bytes that are not a decodable PNG or JPEG, and GIF, WebP, and BMP, return `engine=none`, empty pages, and no invented text. A PDF with a text layer is still `pypdf` only. A PDF with no text layer is rasterized on CPU (ADR-016). A missing OCR package refuses to start the BFF rather than answer with empty text. `POST /v1/core/ocr/batch` still returns `job_id`.
- **RAG index.** Documents and chunk embeddings follow `OPS_STORE_BACKEND`, keyed by `project_id`. `memory` keeps them in the process (pytest). `fs` writes `OPS_STORE_DIR/rag.json`. `postgres` writes `rag_documents` and `rag_chunks` in the ops database. The embedding column is JSON. Cosine runs in the BFF over the rows for that `project_id` only. There is no vector extension. The default embedder is still the local token hash. `RAG_EMBED_BACKEND=gateway` is still a real gateway call and does not fall back. `POST /v1/core/rag/query` reads this index. `POST /v1/core/rag/ingest` still returns `job_id`.

Stream registration stays `ingest=false`. Triton `live` stays false and Triton infer stays 503. vLLM and TGI still forward only when that URL is set and answers (ADR-016). No dynamic batching, NVIDIA smoke, annotate editor, or cross-project workflow is added.

## Consequences

- CI installs RapidOCR, Pillow, and pypdfium2. It does not need a GPU, CUDA, poppler, or a vector extension. Pytest stays on `OPS_STORE_BACKEND=memory`.
- The mgmt image installs `libgl1`, `libglib2.0-0`, and `libgomp1` so the ONNX engine imports on `python:3.12-slim`.
- A `memory` restart still drops the index. `fs` and `postgres` keep it, and the next query uses the stored embeddings.
- OpenAPI is v0.12.0.
