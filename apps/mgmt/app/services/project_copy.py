"""Copy media rows and RAG documents from one project to another (ADR-020).

Service-key work on ``/v1/mgmt/copy``. A copy is new rows owned by the target project:
media rows point at the same ``sha256`` blob (no bytes are copied), and RAG documents get
new ``document_id`` / ``chunk_id`` values with the same text and vectors. The source is not
changed, and the two projects share nothing after the copy.

Every id is checked before anything is written, and so is the target's capacity, so a
request either copies all ids or none (barring a concurrent writer filling the target).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timezone

from app.ops.store import MEDIA_CAP, OpsStoreSurface
from app.services.rag_store import Chunk, DocumentRecord, RagStore, _max_chunks

COPY_KINDS = ("media", "rag")
MAX_COPY_IDS = 100


class CopyError(Exception):
    def __init__(self, message: str, status_code: int = 400, code: str = "bad_request") -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.code = code


@dataclass
class CopyPlan:
    kind: str
    from_project: str
    to_project: str
    ids: list[str]


def plan_copy(body: object) -> CopyPlan:
    if not isinstance(body, dict):
        raise CopyError("Body must be a JSON object")
    kind = str(body.get("kind") or "").strip().lower()
    if kind not in COPY_KINDS:
        raise CopyError("kind must be media or rag")
    source = str(body.get("fromProjectId") or "").strip()
    target = str(body.get("toProjectId") or "").strip()
    if not source or not target:
        raise CopyError("fromProjectId and toProjectId are required")
    if source == target:
        raise CopyError("fromProjectId and toProjectId must differ")
    raw = body.get("ids")
    if not isinstance(raw, list) or not raw:
        raise CopyError("ids must be a non-empty list")
    ids: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise CopyError("ids must be strings")
        if item.strip() not in ids:
            ids.append(item.strip())
    if len(ids) > MAX_COPY_IDS:
        raise CopyError(f"At most {MAX_COPY_IDS} ids per copy")
    return CopyPlan(kind=kind, from_project=source, to_project=target, ids=ids)


def _missing(ids: list[str], found: set[str]) -> None:
    missing = [item for item in ids if item not in found]
    if missing:
        raise CopyError(
            f"Not in the source project: {', '.join(missing)}",
            status_code=404,
            code="not_found",
        )


def copy_media(store: OpsStoreSurface, plan: CopyPlan) -> list[dict]:
    rows = []
    for image_id in plan.ids:
        row = store.get_image(image_id, plan.from_project)
        if row is not None:
            rows.append(row)
    _missing(plan.ids, {row["imageId"] for row in rows})
    owned = len(store.list_images(plan.to_project, None))
    if owned + len(rows) > MEDIA_CAP:
        raise CopyError(f"Project {plan.to_project} would exceed {MEDIA_CAP} images", 413, "payload_too_large")
    out = []
    for row in rows:
        copied = store.add_image(
            project_id=plan.to_project,
            kind=row["kind"],
            label=row.get("label") or "",
            filename=row.get("filename") or "image",
            content_type=row["contentType"],
            sha256=row["sha256"],
            storage_uri=row["storageUri"],
            size=int(row.get("bytes") or 0),
        )
        out.append({"sourceId": row["imageId"], "id": copied["imageId"], "sha256": row["sha256"]})
    return out


def _chunk_order(chunk: Chunk) -> int:
    tail = chunk.chunk_id.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def copy_rag(index: RagStore, plan: CopyPlan) -> list[dict]:
    documents = {row.document_id: row for row in index.list(plan.from_project)}
    _missing(plan.ids, set(documents))
    by_doc: dict[str, list[Chunk]] = {doc_id: [] for doc_id in plan.ids}
    for chunk in index.chunks_for(plan.from_project):
        if chunk.document_id in by_doc:
            by_doc[chunk.document_id].append(chunk)
    incoming = sum(len(chunks) for chunks in by_doc.values())
    cap = _max_chunks()  # RAG_MAX_CHUNKS_PER_PROJECT, the same cap ingest uses
    if len(index.chunks_for(plan.to_project)) + incoming > cap:
        raise CopyError(
            f"Project {plan.to_project}'s index would exceed {cap} chunks",
            413,
            "payload_too_large",
        )
    created = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    out = []
    for doc_id in plan.ids:
        source = documents[doc_id]
        new_id = str(uuid.uuid4())
        chunks = [
            replace(chunk, chunk_id=f"{new_id}:{index}", document_id=new_id, project_id=plan.to_project)
            for index, chunk in enumerate(sorted(by_doc[doc_id], key=_chunk_order))
        ]
        record = DocumentRecord(
            document_id=new_id,
            project_id=plan.to_project,
            title=source.title,
            chunk_count=len(chunks),
            engine=source.engine,
            created_at=created,
            truncated=source.truncated,
        )
        index.add(record, chunks)
        out.append({"sourceId": doc_id, "id": new_id, "chunks": len(chunks)})
    return out
