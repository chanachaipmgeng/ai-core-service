-- 0002: time indexes so retention jobs can delete old usage and audit rows without a full scan.
CREATE INDEX IF NOT EXISTS usage_logs_created_idx ON usage_logs (created_at);
CREATE INDEX IF NOT EXISTS audit_logs_created_idx ON audit_logs (created_at);
