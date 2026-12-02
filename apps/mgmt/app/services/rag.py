"""Per-project RAG: chunk, embed, and rerank inside one project_id.

The index follows ``OPS_STORE_BACKEND`` (memory, fs, or postgres). Query reads
that store. Embeddings are a local hash, or a real HTTP call to the gateway
when ``RAG_EMBED_BACKEND=gateway``. This is not GraphRAG and not Neo4j.
"""

from __future__ import annotations

import hashlib
import math
import re
import uuid
from typing import Any

import httpx

from app.core.http_client import get_http_client
from app.core.settings import Settings
from app.jobs.models import Execution, Job
from app.services.rag_store import (
    Chunk,
    DocumentRecord,
    RagError,
    get_rag_store,
    reset_rag_store,
)

_TOKEN_RE = re.compile(r"[a-z0-9]+", re.IGNORECASE)
_HASH_DIMS = 64
# Nearest chunks fetched for the rerank when the index can search (pgvector).
_CANDIDATES = 50
_MAX_CHUNKS_PER_DOC = 200
_SYNC_TEXT_CHARS = 50_000
_JOB_TEXT_CHARS = 200_000


def get_rag_index():
    return get_rag_store()


def reset_rag_index() -> None:
    reset_rag_store()


def chunk_text(text: str, size: int, overlap: int) -> list[str]:
    body = (text or "").strip()
    if not body:
        return []
    size = max(80, size)
    overlap = min(max(0, overlap), size // 2)
    if len(body) <= size:
        return [body]
    chunks: list[str] = []
    start = 0
    while start < len(body):
        end = min(len(body), start + size)
        if end < len(body):
            split = body.rfind(" ", start + size // 2, end)
            if split != -1:
                end = split
        piece = body[start:end].strip()
        if piece:
            chunks.append(piece)
        if end >= len(body):
            break
        next_start = end - overlap
        if next_start <= start:
            next_start = end
        start = next_start
    return chunks


def embed_hash(text: str, dimensions: int = _HASH_DIMS) -> list[float]:
    """Same token hash as the gateway's local embedder. Not a neural model."""
    vector = [0.0] * dimensions
    tokens = _TOKEN_RE.findall(text.lower())
    if not tokens:
        return vector
    for token in tokens:
        digest = hashlib.sha256(token.encode("utf-8")).digest()
        index = int.from_bytes(digest[:4], "big") % dimensions
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vector[index] += sign
    return _normalize(vector)


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    dot = 0.0
    left_norm = 0.0
    right_norm = 0.0
    for x_val, y_val in zip(left, right, strict=True):
        dot += x_val * y_val
        left_norm += x_val * x_val
        right_norm += y_val * y_val
    if left_norm <= 0.0 or right_norm <= 0.0:
        return 0.0
    return float(dot / (math.sqrt(left_norm) * math.sqrt(right_norm)))


def lexical_overlap(query: str, text: str) -> float:
    query_tokens = set(_TOKEN_RE.findall(query.lower()))
    text_tokens = set(_TOKEN_RE.findall(text.lower()))
    if not query_tokens or not text_tokens:
        return 0.0
    return len(query_tokens & text_tokens) / len(query_tokens)


async def embed_texts(
    texts: list[str],
    settings: Settings,
    *,
    project_id: str,
    task_type: str,
) -> dict[str, Any]:
    backend = (settings.rag_embed_backend or "hash").strip().lower()
    if backend in {"hash", "local", "memory"}:
        return {
            "engine": "hash",
            "model": None,
            "provider": "local",
            "dims": _HASH_DIMS,
            "live_model": False,
            "vectors": [embed_hash(text) for text in texts],
        }
    if backend == "gateway":
        return await _embed_gateway(texts, settings, project_id=project_id, task_type=task_type)
    raise RagError(f"Unknown RAG_EMBED_BACKEND={backend!r}. Use hash or gateway.", 500)


async def ingest_document(
    *,
    project_id: str,
    text: str,
    title: str,
    settings: Settings,
    max_chars: int,
) -> dict[str, Any]:
    cleaned = (text or "").strip()
    if not cleaned:
        raise RagError("text is empty")
    if len(cleaned) > max_chars:
        raise RagError(f"text exceeds {max_chars} characters", 413)
    label = (title or "").strip()[:120]
    size, overlap = _chunk_settings(settings)
    pieces = chunk_text(cleaned, size, overlap)
    truncated = False
    if len(pieces) > _MAX_CHUNKS_PER_DOC:
        pieces = pieces[:_MAX_CHUNKS_PER_DOC]
        truncated = True
    embedded = await embed_texts(pieces, settings, project_id=project_id, task_type="RETRIEVAL_DOCUMENT")
    vectors = embedded["vectors"]
    if len(vectors) != len(pieces):
        raise RagError("Embedding count did not match the chunks", 502)
    from datetime import datetime, timezone

    document_id = str(uuid.uuid4())
    created = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    chunks = [
        Chunk(
            chunk_id=f"{document_id}:{index}",
            document_id=document_id,
            project_id=project_id,
            title=label,
            text=piece,
            vector=list(vector),
            engine=str(embedded["engine"]),
        )
        for index, (piece, vector) in enumerate(zip(pieces, vectors, strict=True))
    ]
    record = DocumentRecord(
        document_id=document_id,
        project_id=project_id,
        title=label,
        chunk_count=len(chunks),
        engine=str(embedded["engine"]),
        created_at=created,
        truncated=truncated,
    )
    store = get_rag_index()
    store.add(record, chunks)
    return {
        "document_id": document_id,
        "project_id": project_id,
        "title": label,
        "chunks": len(chunks),
        "truncated": truncated,
        "index": store.backend,
        "embed": _public_embed(embedded),
    }


async def query_index(
    *,
    project_id: str,
    query: str,
    top_k: int,
    settings: Settings,
) -> dict[str, Any]:
    text = (query or "").strip()
    if not text:
        raise RagError("query is empty")
    if len(text) > _SYNC_TEXT_CHARS:
        raise RagError("query is too long", 413)
    limit = min(20, max(1, top_k))
    embedded = await embed_texts([text], settings, project_id=project_id, task_type="RETRIEVAL_QUERY")
    vector = list(embedded["vectors"][0])
    # pgvector returns the nearest chunks from Postgres; other backends return every comparable chunk.
    # Either way the cosine + lexical rerank below decides the order.
    comparable, skipped = get_rag_index().candidates(
        project_id, embedded["engine"], vector, max(_CANDIDATES, limit * 10)
    )
    ranked = []
    for chunk in comparable:
        semantic = cosine(vector, chunk.vector)
        lexical = lexical_overlap(text, chunk.text)
        score = (0.75 * semantic) + (0.25 * lexical)
        ranked.append((score, chunk))
    ranked.sort(key=lambda item: item[0], reverse=True)
    matches = [
        {
            "document_id": chunk.document_id,
            "chunk_id": chunk.chunk_id,
            "title": chunk.title,
            "text": chunk.text,
            "score": round(score, 6),
            "project_id": project_id,
        }
        for score, chunk in ranked[:limit]
        if score > 0
    ]
    warning = None
    if skipped:
        warning = "Some chunks were skipped because their embedding engine does not match this query."
    body: dict[str, Any] = {
        "project_id": project_id,
        "index": get_rag_index().backend,
        "embed": _public_embed(embedded),
        "retrieval": getattr(get_rag_index(), "retrieval", "scan"),
        "reranker": "cosine_lexical",
        "reranker_model": None,
        "matches": matches,
    }
    if warning:
        body["warning"] = warning
    return body


async def execute_rag_job(job: Job, settings: Settings) -> Execution:
    index = get_rag_index().backend
    documents = (job.payload or {}).get("documents")
    if not isinstance(documents, list) or not documents:
        return Execution(
            status="failed",
            result={"executor": "rag", "engine": None, "project_id": job.project_id, "index": index},
            error="documents must be a non-empty list",
        )
    stored: list[dict[str, Any]] = []
    try:
        for item in documents:
            if not isinstance(item, dict):
                raise RagError("Each document must be an object")
            stored.append(
                await ingest_document(
                    project_id=job.project_id,
                    text=str(item.get("text") or ""),
                    title=str(item.get("title") or ""),
                    settings=settings,
                    max_chars=_JOB_TEXT_CHARS,
                )
            )
    except RagError as exc:
        return Execution(
            status="failed",
            result={
                "executor": "rag",
                "engine": None,
                "project_id": job.project_id,
                "index": index,
                "documents": stored,
            },
            error=exc.message,
        )
    engine = stored[-1]["embed"]["engine"] if stored else None
    return Execution(
        status="succeeded",
        result={
            "executor": "rag",
            "engine": engine,
            "live_model": bool(stored and stored[-1]["embed"]["live_model"]),
            "project_id": job.project_id,
            "index": index,
            "documents": stored,
        },
    )


def _chunk_settings(settings: Settings) -> tuple[int, int]:
    size = max(80, int(settings.rag_chunk_size or 480))
    overlap = min(max(0, int(settings.rag_chunk_overlap or 0)), size // 2)
    return size, overlap


def _public_embed(embedded: dict[str, Any]) -> dict[str, Any]:
    return {
        "engine": embedded["engine"],
        "model": embedded["model"],
        "provider": embedded["provider"],
        "dims": embedded["dims"],
        "live_model": embedded["live_model"],
    }


def _normalize(vector: list[float]) -> list[float]:
    norm = math.sqrt(sum(value * value for value in vector))
    if norm == 0:
        return vector
    return [value / norm for value in vector]


async def _embed_gateway(
    texts: list[str],
    settings: Settings,
    *,
    project_id: str,
    task_type: str,
) -> dict[str, Any]:
    client = get_http_client()
    url = settings.gateway_url.rstrip("/") + "/v1/embeddings"
    headers = {"X-API-Key": settings.outbound_key(), "X-Project-Id": project_id}
    try:
        response = await client.post(
            url,
            json={"texts": texts, "taskType": task_type},
            headers=headers,
            timeout=30.0,
        )
    except httpx.HTTPError as exc:
        raise RagError(f"Gateway embeddings failed: {exc}", 502) from exc
    if response.status_code >= 400:
        detail = (response.text or "")[:300]
        raise RagError(f"Gateway embeddings returned {response.status_code}: {detail}", 502)
    try:
        body = response.json()
    except Exception as exc:
        raise RagError("Gateway embeddings returned a non-JSON body", 502) from exc
    vectors = body.get("vectors") if isinstance(body, dict) else None
    if not isinstance(vectors, list) or len(vectors) != len(texts):
        raise RagError("Gateway embeddings returned an unexpected vector list", 502)
    provider = str(body.get("provider") or "")
    return {
        "engine": "gateway",
        "model": body.get("model"),
        "provider": provider or None,
        "dims": int(body.get("dims") or (len(vectors[0]) if vectors and isinstance(vectors[0], list) else 0)),
        "live_model": provider == "google",
        "vectors": vectors,
    }
