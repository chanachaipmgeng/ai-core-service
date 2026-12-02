-- 1001 (pgvector track, only with RAG_VECTOR_BACKEND=pgvector): a vector column next to the
-- JSON embedding, backfilled from it. The JSON column stays, so turning pgvector off loses nothing.
CREATE EXTENSION IF NOT EXISTS vector;
ALTER TABLE rag_chunks ADD COLUMN IF NOT EXISTS embedding_vec vector;
ALTER TABLE rag_chunks ADD COLUMN IF NOT EXISTS dims INTEGER;
UPDATE rag_chunks
SET embedding_vec = (embedding::text)::vector,
    dims = jsonb_array_length(embedding)
WHERE embedding_vec IS NULL;
-- Exact cosine search runs inside one project's chunks of one engine and size.
CREATE INDEX IF NOT EXISTS rag_chunks_project_engine_dims_idx ON rag_chunks (project_id, engine, dims);
