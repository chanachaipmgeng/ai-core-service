# ADR-017 — Ops Console key is pasted at runtime, never built in

## Status

Accepted (2026-12-01)

## Context

`deploy/docker-compose.console.yml` passed `VITE_API_KEY: ${CORE_API_KEYS:-dev-key-change-me}` to
the console build. Vite inlines `VITE_*` values into the static JS that nginx serves on :8092, so
the BFF service key (every key, when `CORE_API_KEYS` is a comma list) was readable by anyone who
could open the console. A service key has every scope on `/v1/core/*` and is the only key
`/v1/mgmt/*` accepts.

A second leak sat in `apps/console/src/services/settings.ts`: `import.meta.env[proc.baseUrlEnv]`
is a dynamic read, so Vite inlined the whole env object. Any `VITE_*` value present at build time
reached the bundle, whether or not code used it.

Constraints (`AGENTS.md`): the console is ops/dev only, has no tenant SSO, and should call the mgmt
BFF.

## Options

1. **Operator pastes a key at runtime (sessionStorage); remove the build arg.** The bundle holds no
   secret. Each operator proves who they are with a key they already hold. The key can be read by
   script running in that tab (XSS), and only for as long as the tab is open.
2. **nginx injects the key server-side.** The browser never sees the string, but nginx then adds a
   full service key to every request that reaches :8092. Anyone who can open the console can drive
   `/v1/core/*` and `/v1/mgmt/*` with no credential at all. That is the same authority leak as
   today, with no key to rotate out of a bundle and no record of which operator acted. It would
   also need nginx-side auth (basic auth, mTLS) to be safe, which is the SSO this repo does not do.
3. **A dedicated issued project key with minimal scopes.** An issued key is hash-stored, scoped,
   rate-limited, metered and audited, and works on `/v1/core/*`. But every `/v1/mgmt/*` route
   (status, projects, keys, usage, audit, GPU, media) depends on `require_api_key`, which accepts
   only `CORE_API_KEYS`. A project key gets 401 there, so the Ops pages stop working. Baking it into
   the bundle would also still publish a usable credential.

## Decision

Option 1, with option 3 as the recommended key for lab-only use.

- `VITE_API_KEY` is removed from `deploy/Dockerfile.console`, `deploy/docker-compose.console.yml`,
  `.env.example`, and the console source. The default key is empty.
- Settings stores the key in `sessionStorage` (`ai-core-console-key-v1`) only. Other settings stay
  in `localStorage`. A key an older build left in `localStorage` is deleted on load.
- The Settings field is a password input. The shell header says "key not set" and links to
  Settings until one is pasted.
- Operators who only use the labs and `/v1/core/*` paste an issued project key with the scopes they
  need (Projects → issue key). Operators who manage projects, keys, usage, audit, datasets, or
  status paste a `CORE_API_KEYS` service key.
- Env lookups in `settings.ts` are static, so Vite inlines only the named URL values.
- `vite.config.ts` refuses to build or test when a non-empty `VITE_*` variable whose name contains
  `KEY`, `SECRET`, `TOKEN`, `PASSWORD` or `CREDENTIAL` is set (env or `.env*` file).
- nginx still forwards the browser's `X-API-Key` to the BFF unchanged and holds no key.

## Consequences

- The bundle served on :8092 holds no credential. Rotating `CORE_API_KEYS` no longer needs a console
  rebuild.
- Each operator pastes a key once per tab. Closing the tab clears it.
- The BFF audit log shows the project of the key each operator used, not one shared console key.
- A script injected into the console origin can still read the key from that tab while it is open.
  Keep the console on a private network, and prefer a scoped project key over a service key.
- `npm run dev` with an old `.env.local` that sets `VITE_API_KEY` now fails with a message naming
  the variable. Remove the line.
