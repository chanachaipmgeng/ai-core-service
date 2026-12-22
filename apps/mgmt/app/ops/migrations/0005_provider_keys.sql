-- 0005: upstream provider keys (Google, OpenAI, ElevenLabs, ...) managed from the Ops Console
-- (ADR-026). ciphertext is Fernet under PROVIDER_KEYS_SECRET; the raw key is never stored.
CREATE TABLE IF NOT EXISTS provider_keys (
    key_id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    label TEXT NOT NULL,
    ciphertext TEXT NOT NULL,
    last4 TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 100,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    last_test_status INTEGER,
    last_test_ok BOOLEAN,
    last_tested_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS provider_keys_order_idx ON provider_keys (provider, priority, created_at);
