-- 0003: stream registrations and guardrail eval results leave BFF process memory, so every
-- BFF replica and the Redis worker see the same rows (P2 multi-replica).
CREATE TABLE IF NOT EXISTS stream_sources (
    source_id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    url TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS stream_sources_project_idx ON stream_sources (project_id, created_at);

CREATE TABLE IF NOT EXISTS guardrail_evals (
    project_id TEXT NOT NULL,
    model_key TEXT NOT NULL,
    version TEXT NOT NULL,
    record JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (project_id, model_key, version)
);
