"""Per-project RAG index. Same backend swap as the ops store.

``OPS_STORE_BACKEND=memory`` keeps documents and chunk embeddings in the process.
``fs`` writes ``OPS_STORE_DIR/rag.json`` (the ops directory, not a second one).
``postgres`` writes ``rag_documents`` and ``rag_chunks`` in the ops database.
The embedding column is JSON. Cosine runs in this process. There is no vector
extension, no GraphRAG, and no Neo4j.

Every row is keyed by ``project_id``. Query reads this store.
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from app.core.settings import Settings

_MAX_CHUNKS_PER_PROJECT = 2000
_MEMORY = {"memory", "inmemory", "in-memory", "in-process", "inprocess", "local"}


class RagError(Exception):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class Chunk:
    chunk_id: str
    document_id: str
    project_id: str
    title: str
    text: str
    vector: list[float]
    engine: str


@dataclass
class DocumentRecord:
    document_id: str
    project_id: str
    title: str
    chunk_count: int
    engine: str
    created_at: str
    truncated: bool


@runtime_checkable
class RagStore(Protocol):
    backend: str

    def add(self, record: DocumentRecord, chunks: list[Chunk]) -> None: ...

    def list(self, project_id: str) -> list[DocumentRecord]: ...

    def delete(self, project_id: str, document_id: str) -> bool: ...

    def chunks_for(self, project_id: str) -> list[Chunk]: ...

    def close(self) -> None: ...


def _chunk_count(chunks: dict[str, list[Chunk]], project_id: str) -> int:
    return len(chunks.get(project_id, []))


def _reject_if_full(existing: int, incoming: int) -> None:
    if existing + incoming > _MAX_CHUNKS_PER_PROJECT:
        raise RagError(
            "This project's index is full. Delete documents before ingesting more.",
            413,
        )


class MemoryRagStore:
    def __init__(self) -> None:
        self.backend = "memory"
        self._lock = threading.Lock()
        self._docs: dict[tuple[str, str], DocumentRecord] = {}
        self._chunks: dict[str, list[Chunk]] = {}

    def add(self, record: DocumentRecord, chunks: list[Chunk]) -> None:
        with self._lock:
            _reject_if_full(_chunk_count(self._chunks, record.project_id), len(chunks))
            self._docs[(record.project_id, record.document_id)] = record
            self._chunks.setdefault(record.project_id, []).extend(chunks)

    def list(self, project_id: str) -> list[DocumentRecord]:
        with self._lock:
            rows = [row for (owner, _), row in self._docs.items() if owner == project_id]
        rows.sort(key=lambda row: row.document_id)
        return rows

    def delete(self, project_id: str, document_id: str) -> bool:
        with self._lock:
            if (project_id, document_id) not in self._docs:
                return False
            del self._docs[(project_id, document_id)]
            self._chunks[project_id] = [
                chunk for chunk in self._chunks.get(project_id, []) if chunk.document_id != document_id
            ]
            return True

    def chunks_for(self, project_id: str) -> list[Chunk]:
        with self._lock:
            return list(self._chunks.get(project_id, []))

    def close(self) -> None:
        return None


class FsRagStore:
    """JSON file in the ops directory. Query uses the rows loaded from that file."""

    def __init__(self, path: Path) -> None:
        self.backend = "fs"
        self.path = path
        self._lock = threading.Lock()
        self._docs: dict[tuple[str, str], DocumentRecord] = {}
        self._chunks: dict[str, list[Chunk]] = {}
        self._load()

    def add(self, record: DocumentRecord, chunks: list[Chunk]) -> None:
        with self._lock:
            _reject_if_full(_chunk_count(self._chunks, record.project_id), len(chunks))
            self._docs[(record.project_id, record.document_id)] = record
            self._chunks.setdefault(record.project_id, []).extend(chunks)
            try:
                self._persist()
            except Exception:
                self._docs.pop((record.project_id, record.document_id), None)
                self._chunks[record.project_id] = [
                    chunk
                    for chunk in self._chunks.get(record.project_id, [])
                    if chunk.document_id != record.document_id
                ]
                raise

    def list(self, project_id: str) -> list[DocumentRecord]:
        with self._lock:
            rows = [row for (owner, _), row in self._docs.items() if owner == project_id]
        rows.sort(key=lambda row: row.document_id)
        return rows

    def delete(self, project_id: str, document_id: str) -> bool:
        with self._lock:
            if (project_id, document_id) not in self._docs:
                return False
            removed_doc = self._docs.pop((project_id, document_id))
            kept = [chunk for chunk in self._chunks.get(project_id, []) if chunk.document_id != document_id]
            removed_chunks = self._chunks.get(project_id, [])
            self._chunks[project_id] = kept
            try:
                self._persist()
            except Exception:
                self._docs[(project_id, document_id)] = removed_doc
                self._chunks[project_id] = removed_chunks
                raise
            return True

    def chunks_for(self, project_id: str) -> list[Chunk]:
        with self._lock:
            return list(self._chunks.get(project_id, []))

    def close(self) -> None:
        return None

    def _load(self) -> None:
        if not self.path.is_file():
            return
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise RuntimeError(f"RAG index {self.path} must be a JSON object")
        documents = data.get("documents") or []
        chunks = data.get("chunks") or []
        if not isinstance(documents, list) or not isinstance(chunks, list):
            raise RuntimeError(f"RAG index {self.path} is missing documents/chunks lists")
        loaded_docs: dict[tuple[str, str], DocumentRecord] = {}
        for item in documents:
            record = _record_from_json(item)
            loaded_docs[(record.project_id, record.document_id)] = record
        loaded_chunks: dict[str, list[Chunk]] = {}
        for item in chunks:
            chunk = _chunk_from_json(item)
            loaded_chunks.setdefault(chunk.project_id, []).append(chunk)
        self._docs = loaded_docs
        self._chunks = loaded_chunks

    def _persist(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "documents": [_record_json(row) for row in self._docs.values()],
            "chunks": [_chunk_json(chunk) for rows in self._chunks.values() for chunk in rows],
        }
        blob = json.dumps(payload, indent=2, sort_keys=True)
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(blob, encoding="utf-8")
        os.replace(tmp, self.path)


class PostgresRagStore:
    """Rows in the ops database. Embeddings are JSON. Query reads these rows."""

    def __init__(self, url: str) -> None:
        from app.ops.pg import connect
        from app.ops.schema import ensure_schema

        self.backend = "postgres"
        self._lock = threading.Lock()
        self._conn = connect(url)
        try:
            ensure_schema(self._conn)
        except Exception:
            self._conn.close()
            raise

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None

    def _run(self, fn):
        with self._lock:
            if self._conn is None:
                raise RuntimeError("Postgres RAG index is closed")
            try:
                result = fn(self._conn)
                self._conn.commit()
                return result
            except Exception:
                self._conn.rollback()
                raise

    def add(self, record: DocumentRecord, chunks: list[Chunk]) -> None:
        from app.ops.pg import jsonb, parse_ts

        def write(conn) -> None:
            row = conn.execute(
                "SELECT COUNT(*) AS n FROM rag_chunks WHERE project_id = %s",
                (record.project_id,),
            ).fetchone()
            _reject_if_full(int(row["n"]), len(chunks))
            conn.execute(
                """
                INSERT INTO rag_documents (
                    document_id, project_id, title, chunk_count, engine, truncated, created_at
                ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                (
                    record.document_id,
                    record.project_id,
                    record.title,
                    record.chunk_count,
                    record.engine,
                    record.truncated,
                    parse_ts(record.created_at),
                ),
            )
            for chunk in chunks:
                conn.execute(
                    """
                    INSERT INTO rag_chunks (
                        chunk_id, document_id, project_id, title, chunk_text, embedding, engine
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        chunk.chunk_id,
                        chunk.document_id,
                        chunk.project_id,
                        chunk.title,
                        chunk.text,
                        jsonb([float(value) for value in chunk.vector]),
                        chunk.engine,
                    ),
                )

        self._run(write)

    def list(self, project_id: str) -> list[DocumentRecord]:
        def read(conn) -> list[DocumentRecord]:
            rows = conn.execute(
                """
                SELECT document_id, project_id, title, chunk_count, engine, truncated, created_at
                FROM rag_documents
                WHERE project_id = %s
                ORDER BY document_id
                """,
                (project_id,),
            ).fetchall()
            return [_record_from_row(row) for row in rows]

        return self._run(read)

    def delete(self, project_id: str, document_id: str) -> bool:
        def write(conn) -> bool:
            row = conn.execute(
                """
                DELETE FROM rag_documents
                WHERE project_id = %s AND document_id = %s
                RETURNING document_id
                """,
                (project_id, document_id),
            ).fetchone()
            return row is not None

        return self._run(write)

    def chunks_for(self, project_id: str) -> list[Chunk]:
        def read(conn) -> list[Chunk]:
            rows = conn.execute(
                """
                SELECT chunk_id, document_id, project_id, title, chunk_text, embedding, engine
                FROM rag_chunks
                WHERE project_id = %s
                """,
                (project_id,),
            ).fetchall()
            return [_chunk_from_row(row) for row in rows]

        return self._run(read)


_store: RagStore | None = None
_store_lock = threading.Lock()


def bind_rag_store(store: RagStore | None) -> None:
    global _store
    with _store_lock:
        previous = _store
        _store = store
    if previous is not None and previous is not store:
        previous.close()


def get_rag_store() -> RagStore:
    global _store
    with _store_lock:
        if _store is None:
            _store = build_rag_store(_settings())
        return _store


def reset_rag_store() -> None:
    bind_rag_store(None)


def _settings() -> Settings:
    from app.core.settings import get_settings

    return get_settings()


def build_rag_store(settings: Settings) -> RagStore:
    from app.ops.store import postgres_selected, require_database_url

    backend = (settings.ops_store_backend or "memory").strip().lower()
    if backend in _MEMORY:
        return MemoryRagStore()
    if backend == "fs":
        root = Path(settings.ops_store_dir or "./data/ops")
        return FsRagStore(root / "rag.json")
    if postgres_selected(settings):
        return PostgresRagStore(require_database_url(settings))
    raise RuntimeError(
        f"Unknown OPS_STORE_BACKEND={backend!r}. Use memory (default), fs, or postgres. "
        "The RAG index uses that store, not a second directory."
    )


def _record_json(row: DocumentRecord) -> dict[str, Any]:
    return {
        "document_id": row.document_id,
        "project_id": row.project_id,
        "title": row.title,
        "chunk_count": row.chunk_count,
        "engine": row.engine,
        "created_at": row.created_at,
        "truncated": row.truncated,
    }


def _chunk_json(chunk: Chunk) -> dict[str, Any]:
    return {
        "chunk_id": chunk.chunk_id,
        "document_id": chunk.document_id,
        "project_id": chunk.project_id,
        "title": chunk.title,
        "text": chunk.text,
        "vector": [float(value) for value in chunk.vector],
        "engine": chunk.engine,
    }


def _record_from_json(item: Any) -> DocumentRecord:
    if not isinstance(item, dict) or not item.get("project_id") or not item.get("document_id"):
        raise RuntimeError("RAG document row is missing project_id")
    return DocumentRecord(
        document_id=str(item["document_id"]),
        project_id=str(item["project_id"]),
        title=str(item.get("title") or ""),
        chunk_count=int(item.get("chunk_count") or 0),
        engine=str(item.get("engine") or ""),
        created_at=str(item.get("created_at") or ""),
        truncated=bool(item.get("truncated")),
    )


def _chunk_from_json(item: Any) -> Chunk:
    if not isinstance(item, dict) or not item.get("project_id"):
        raise RuntimeError("RAG chunk row is missing project_id")
    vector = item.get("vector")
    if not isinstance(vector, list):
        raise RuntimeError("RAG chunk row is missing its embedding")
    return Chunk(
        chunk_id=str(item.get("chunk_id") or ""),
        document_id=str(item.get("document_id") or ""),
        project_id=str(item["project_id"]),
        title=str(item.get("title") or ""),
        text=str(item.get("text") or ""),
        vector=[float(value) for value in vector],
        engine=str(item.get("engine") or ""),
    )


def _as_floats(value: Any) -> list[float]:
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list):
        return []
    return [float(item) for item in value]


def _record_from_row(row: dict) -> DocumentRecord:
    from app.ops.pg import isoformat_z

    return DocumentRecord(
        document_id=str(row["document_id"]),
        project_id=str(row["project_id"]),
        title=str(row["title"] or ""),
        chunk_count=int(row["chunk_count"]),
        engine=str(row["engine"] or ""),
        created_at=isoformat_z(row["created_at"]) or "",
        truncated=bool(row["truncated"]),
    )


def _chunk_from_row(row: dict) -> Chunk:
    return Chunk(
        chunk_id=str(row["chunk_id"]),
        document_id=str(row["document_id"]),
        project_id=str(row["project_id"]),
        title=str(row["title"] or ""),
        text=str(row["chunk_text"] or ""),
        vector=_as_floats(row["embedding"]),
        engine=str(row["engine"] or ""),
    )
