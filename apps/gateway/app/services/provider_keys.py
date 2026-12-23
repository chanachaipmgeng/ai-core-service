"""Provider API keys: managed keys from the mgmt BFF first, then the env key, with failover.

The mgmt BFF owns the encrypted key store (``/v1/mgmt/provider-keys``, ADR-026). The gateway
pulls the ordered, enabled keys from ``{PROVIDER_KEYS_URL}/v1/mgmt/provider-keys/resolve``
with its own service key and caches them for ``PROVIDER_KEYS_TTL_SECONDS``. The env key
(``GOOGLE_API_KEY`` / ``OPENAI_API_KEY`` / ``ELEVENLABS_API_KEY``) stays the last candidate,
so an empty store or an unreachable BFF keeps today's behaviour.

A call runs through :func:`run_with_keys` (or :func:`stream_with_keys`). Call sites report
the provider HTTP status with :func:`note_status`; when an attempt fails after a 401, 402,
403 or 429, that key cools down and the next key is tried. Any other failure is raised as is.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextvars import ContextVar
from typing import TypeVar

import httpx

from app.core.http_client import get_http_client
from app.core.settings import get_settings

logger = logging.getLogger(__name__)

T = TypeVar("T")

PROVIDERS = ("google", "openai", "elevenlabs")
KEY_FAILURE_STATUSES = frozenset({401, 402, 403, 429})
COOLDOWN_RATE_LIMITED_S = 60.0
COOLDOWN_REJECTED_S = 600.0

_managed: dict[str, list[str]] = {}
_fetched_at: float = 0.0
_fetch_lock = asyncio.Lock()
_cooling: dict[str, float] = {}
_statuses: ContextVar[list[int] | None] = ContextVar("provider_key_statuses", default=None)
_current: ContextVar[dict[str, str] | None] = ContextVar("provider_key_current", default=None)


def _env_key(provider: str) -> str:
    settings = get_settings()
    value = {
        "google": settings.google_api_key,
        "openai": settings.openai_api_key,
        "elevenlabs": settings.elevenlabs_api_key,
    }.get(provider, "")
    return (value or "").strip()


def _fingerprint(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def reset_provider_keys() -> None:
    """Test helper: forget managed keys, cooldowns, and the fetch time."""
    global _fetched_at
    _managed.clear()
    _cooling.clear()
    _fetched_at = 0.0


def set_managed_keys(keys: dict[str, list[str]]) -> None:
    """Test helper and fetch sink: replace the cached managed keys."""
    global _fetched_at
    _managed.clear()
    for provider, values in keys.items():
        cleaned = [v.strip() for v in values if isinstance(v, str) and v.strip()]
        if cleaned:
            _managed[provider] = cleaned
    _fetched_at = time.monotonic()


async def refresh(force: bool = False) -> None:
    """Pull managed keys from the BFF when the cache is stale. Keeps the last good copy on error."""
    global _fetched_at
    settings = get_settings()
    base = (settings.provider_keys_url or "").strip().rstrip("/")
    if not base:
        return
    ttl = max(float(settings.provider_keys_ttl_seconds), 1.0)
    if not force and _fetched_at and time.monotonic() - _fetched_at < ttl:
        return
    async with _fetch_lock:
        if not force and _fetched_at and time.monotonic() - _fetched_at < ttl:
            return
        service_key = (settings.provider_keys_api_key or "").strip() or next(iter(sorted(settings.api_keys())), "")
        try:
            res = await get_http_client().get(
                f"{base}/v1/mgmt/provider-keys/resolve",
                headers={"X-API-Key": service_key},
                timeout=5.0,
            )
            res.raise_for_status()
            body = res.json()
        except (httpx.HTTPError, ValueError):
            # Back off for one TTL so an unreachable BFF does not slow every request.
            _fetched_at = time.monotonic()
            logger.warning("Provider key refresh failed; keeping cached keys", exc_info=True)
            return
        keys = body.get("keys") if isinstance(body, dict) else None
        if isinstance(keys, dict):
            set_managed_keys({str(p): list(v) for p, v in keys.items() if isinstance(v, list)})


def _ordered(provider: str) -> list[str]:
    ordered: list[str] = []
    for key in [*_managed.get(provider, []), _env_key(provider)]:
        if key and key not in ordered:
            ordered.append(key)
    now = time.monotonic()
    for fp, until in list(_cooling.items()):
        if until <= now:
            _cooling.pop(fp, None)
    healthy = [k for k in ordered if _fingerprint(k) not in _cooling]
    return healthy + [k for k in ordered if _fingerprint(k) in _cooling]


def current_key(provider: str) -> str:
    """Key for the attempt in progress (set by the decorators), else the first candidate."""
    picked = _current.get()
    if picked is not None and provider in picked:
        return picked[provider]
    ordered = _ordered(provider)
    return ordered[0] if ordered else ""


def _pin(provider: str, key: str) -> None:
    picked = dict(_current.get() or {})
    picked[provider] = key
    _current.set(picked)


async def record_response_status(response: httpx.Response) -> None:
    """httpx response hook on the shared client: every provider call reports its status."""
    note_status(response.status_code)


def has_key(provider: str) -> bool:
    """Synchronous 'is this provider configured' from the cached store plus env."""
    return bool(_ordered(provider))


async def candidates(provider: str) -> list[str]:
    await refresh()
    return _ordered(provider)


def note_status(code: int) -> None:
    """Record a provider HTTP status for the attempt in progress (no-op outside one)."""
    bucket = _statuses.get()
    if bucket is not None:
        bucket.append(int(code))


def cooldown(key: str, seconds: float) -> None:
    if key and seconds > 0:
        _cooling[_fingerprint(key)] = time.monotonic() + seconds


def _key_failure(codes: list[int], exc: BaseException | None) -> int | None:
    if isinstance(exc, httpx.HTTPStatusError) and exc.response.status_code in KEY_FAILURE_STATUSES:
        return exc.response.status_code
    hits = [c for c in codes if c in KEY_FAILURE_STATUSES]
    return hits[-1] if hits else None


def _cool_for(key: str, status: int) -> None:
    cooldown(key, COOLDOWN_RATE_LIMITED_S if status == 429 else COOLDOWN_REJECTED_S)
    logger.warning(
        "Provider key cooling down",
        extra={"key_fingerprint": _fingerprint(key), "status": status},
    )


async def run_with_keys(provider: str, attempt: Callable[[str], Awaitable[T]]) -> T:
    """Run ``attempt(api_key)`` over the provider's keys until one succeeds.

    With no key at all, ``attempt("")`` runs once so the call site raises its own
    'not configured' error.
    """
    keys = await candidates(provider)
    if not keys:
        return await attempt("")
    last: BaseException | None = None
    for index, key in enumerate(keys):
        token = _statuses.set([])
        pinned = _current.set({**(_current.get() or {}), provider: key})
        try:
            result = await attempt(key)
            # TTS helpers return None instead of raising: a key failure still fails over.
            status = _key_failure(_statuses.get() or [], None) if result is None else None
            if status is None or index == len(keys) - 1:
                return result
            _cool_for(key, status)
            continue
        except Exception as exc:  # noqa: BLE001
            status = _key_failure(_statuses.get() or [], exc)
            if status is None:
                raise
            _cool_for(key, status)
            last = exc
            if index == len(keys) - 1:
                raise
        finally:
            _statuses.reset(token)
            _current.reset(pinned)
    assert last is not None  # pragma: no cover
    raise last


async def stream_with_keys(
    provider: str,
    attempt: Callable[[str], AsyncIterator[str]],
    *,
    is_error_chunk: Callable[[str], bool],
) -> AsyncIterator[str]:
    """Stream ``attempt(api_key)``; before the first real chunk, a key failure tries the next key."""
    keys = await candidates(provider)
    if not keys:
        async for chunk in attempt(""):
            yield chunk
        return
    for index, key in enumerate(keys):
        last_key = index == len(keys) - 1
        bucket: list[int] = []
        # No token reset here: an async generator can resume in another Context.
        _statuses.set(bucket)
        _pin(provider, key)
        started = False
        retry = False
        try:
            async for chunk in attempt(key):
                if not started and is_error_chunk(chunk) and not last_key:
                    status = _key_failure(bucket, None)
                    if status is not None:
                        _cool_for(key, status)
                        retry = True
                        break
                started = True
                yield chunk
        finally:
            _statuses.set(None)
        if not retry:
            if not started:
                status = _key_failure(bucket, None)
                if status is not None:
                    _cool_for(key, status)
            return


def uses_keys(provider: str):
    """Decorate an async function so each attempt sees ``current_key(provider)`` = one key."""

    def wrap(fn):
        import functools

        @functools.wraps(fn)
        async def inner(*args, **kwargs):
            return await run_with_keys(provider, lambda _key: fn(*args, **kwargs))

        return inner

    return wrap


def streams_keys(provider: str, *, is_error_chunk: Callable[[str], bool]):
    """Decorate an async generator of SSE strings with key failover before the first chunk."""

    def wrap(fn):
        import functools

        @functools.wraps(fn)
        async def inner(*args, **kwargs):
            async for chunk in stream_with_keys(
                provider, lambda _key: fn(*args, **kwargs), is_error_chunk=is_error_chunk
            ):
                yield chunk

        return inner

    return wrap
