# ADR-026: Provider keys managed from the Ops Console

## Status

Accepted (2026-12-22)

## Context

The gateway read one key per provider from env (`GOOGLE_API_KEY`, `OPENAI_API_KEY`, `ELEVENLABS_API_KEY`). Changing a key meant a restart, and one unpaid key (402) or quota hit (429) stopped every product. Operators want several keys from several providers, managed in one place.

## Decision

- The mgmt BFF stores provider keys in the ops store (`provider_keys` table, migration 0005; the same rows on memory and fs). A row holds Fernet ciphertext under `PROVIDER_KEYS_SECRET`, the last four characters, a label, a priority and an enabled flag. The raw key is never returned or logged. Production refuses to start without a 32+ character `PROVIDER_KEYS_SECRET`. Development falls back to a secret derived from `CORE_API_KEYS`.
- Routes `/v1/mgmt/provider-keys` (list, add, patch, delete, `/{id}/test`) need a service X-API-Key and write audit rows without key material on the service project. `GET /v1/mgmt/provider-keys/resolve` returns raw enabled keys in priority order and accepts only the BFF's upstream key (`PROXY_API_KEY`, else the first `CORE_API_KEYS`), which the gateway holds.
- The gateway pulls the keys from `PROVIDER_KEYS_URL` every `PROVIDER_KEYS_TTL_SECONDS` (default 30) and keeps the last good copy if the BFF cannot be reached. The env key stays the last candidate, so an empty store keeps the old behaviour.
- Each provider call runs over the keys in order. A response of 401, 402, 403 or 429 cools that key down (60 s for 429, 600 s otherwise) and the next key is tried. Streams fail over only before the first token. Other errors are raised as before.
- The Ops Console "Provider keys" screen adds, orders, enables, tests, replaces and deletes keys. It is write-only.

## Consequences

- Rotating `PROVIDER_KEYS_SECRET` makes stored rows unreadable; they are skipped and logged until they are re-entered.
- Google answers an invalid key with 400, which does not fail over; the Test button shows it.
- Adding a provider means an entry in `apps/mgmt/app/services/provider_keys.py` and a call site in the gateway.
