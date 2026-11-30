# ADR-014 — OCR, RAG, stream status, guardrails, and inference adapters

## Status

Accepted (2026-11-29). Image OCR and the RAG index are superseded by [ADR-015](015-image-ocr-and-vector-rag.md). Scanned PDF pages and the GPU serving env names are [ADR-016](016-gpu-cutover-settings.md). Stream and guardrails are unchanged.

## Context

The Mgmt BFF already accepts jobs, binds `X-API-Key` or Bearer to `project_id`, and stores ops rows. Callers still had no document, retrieval, stream, or guardrail surface, and no honest place to ask whether Triton or vLLM is configured. ADR-008 keeps Triton as a stub. ADR-012 persists projects, key hashes, usage, audit, in-process jobs, project controls, and GPU reports. ADR-013 persists ops dataset and gallery metadata. This slice does not add another database, a vector extension, or a new public port.

## Decision

All five surfaces are routes on the existing BFF (`:8093`), behind `/v1/core/*` and the same project key.

- **OCR.** `POST /v1/core/ocr` accepts text, base64, or multipart, and fetches an `http(s)` URL. UTF-8 text is decoded. A digital PDF text layer is read with `pypdf`. A PDF with no text layer is rasterized and read with RapidOCR (ADR-016). PNG and JPEG pixels are read with RapidOCR (ADR-015). `POST /v1/core/ocr/batch` returns `job_id`. An OCR job with no document stays status-only.
- **RAG.** Chunk, embed, and cosine-plus-lexical rerank for one `project_id`. The index follows `OPS_STORE_BACKEND` (ADR-015). The default embedder is the same token hash the gateway uses offline (`engine=hash`, `live_model=false`). `RAG_EMBED_BACKEND=gateway` is a real `POST` to the gateway embeddings route and does not fall back. `POST /v1/core/rag/ingest` returns `job_id` and requires the `rag` scope. This is not GraphRAG and not Neo4j.
- **Stream.** `POST /v1/core/stream/sources` registers `rtsp`, `webrtc`, or `audio`. A follow-up job records status with `ingest=false` and `engine=null`. The process does not open the URL.
- **Guardrails.** PII and prompt-injection checks are rules (`engine=rules`, `model_invoked=false`). `POST /v1/core/guardrails/eval` stores a pass or fail for `(project_id, model_key, version)`. A failed eval with `block_promote` makes the BFF return 409 on that project's registry activate or deploy and does not forward it. Another project is unaffected. No eval means promote still proxies.
- **Inference adapters.** `GET /v1/core/inference/health` reports Triton and vLLM/TGI. An empty URL is not probed and stays `available=false`. A configured Triton URL may be probed, and `live` stays false. `POST /v1/core/inference/triton/{vision|face}` is always 503. vLLM or TGI chat is a real forward only when that URL is set and answers (ADR-016). Face and vision detect stay on their in-process engines.

Issued-key scopes gain `ocr`, `rag`, `stream`, `guardrails`, and `inference`. Environment keys keep every scope. Video jobs and OCR jobs on `POST /v1/core/jobs` stay unscoped, matching ADR-010. RAG jobs require `rag`.

Stream registrations and guardrail evals stay in-process. The RAG index does not (ADR-015).

## Consequences

- CI stays on the hash embedder, empty inference URLs, and `OPS_STORE_BACKEND=memory`. `pypdf` is a pure-Python dependency. RapidOCR is an ONNX CPU dependency (ADR-015). Scanned PDF pages use `pypdfium2` (ADR-016). CUDA, a vector extension, and a Triton server are not required.
- Live CCTV ingest, GraphRAG, and GPU serving are still absent. The responses say so.
- A memory-backend restart drops the RAG index, stream sources, and eval results. `fs` and `postgres` keep the RAG index. That is the same limit as the memory ops store for everything else.
- OpenAPI is v0.12.0 and documents these routes as they behave, including `live: false` for Triton.
