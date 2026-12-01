"""Security baseline shared by every core process.

Each app keeps an identical copy (all packages are named ``app``);
``scripts/test_all.sh`` fails when the copies drift.

- ``key_matches``: constant-time service key check.
- ``cors_options``: CORS from ``CORS_ALLOW_ORIGINS``. ``*`` never sends credentials.
- ``production_problems`` / ``enforce_production``: with ``APP_ENV=production`` a process
  refuses to start on the dev key, short keys, or wildcard CORS.
"""

from __future__ import annotations

import hmac
from collections.abc import Iterable
from typing import Any

DEV_DEFAULT_KEYS = frozenset({"dev-key-change-me", "changeme", "change-me", "test", "secret"})
MIN_KEY_LENGTH = 24
PRODUCTION_ENVS = frozenset({"prod", "production"})


def key_matches(presented: str | None, keys: Iterable[str]) -> bool:
    """True when ``presented`` equals one of ``keys``. Compares every key in constant time."""
    if not presented:
        return False
    candidate = presented.strip().encode("utf-8")
    if not candidate:
        return False
    matched = False
    for key in keys:
        if hmac.compare_digest(candidate, key.encode("utf-8")):
            matched = True
    return matched


def parse_origins(raw: str | None) -> list[str]:
    return [item.strip().rstrip("/") for item in (raw or "").split(",") if item.strip()]


def cors_options(raw_origins: str | None) -> dict[str, Any]:
    """Keyword arguments for ``CORSMiddleware``.

    Auth is a header (``X-API-Key`` / ``Authorization``), not a cookie, so the
    wildcard origin never allows credentials. An explicit list does.
    """
    origins = parse_origins(raw_origins) or ["*"]
    wildcard = "*" in origins
    return {
        "allow_origins": ["*"] if wildcard else origins,
        "allow_credentials": not wildcard,
        "allow_methods": ["*"],
        "allow_headers": ["*"],
        # A cross-origin browser (console in dev, or direct URLs) cannot read other
        # non-safelisted response headers. The dataset export needs these two.
        "expose_headers": ["Content-Disposition", "X-Dataset-Revision"],
    }


def is_production(app_env: str | None) -> bool:
    return (app_env or "").strip().lower() in PRODUCTION_ENVS


def production_problems(
    *,
    app_env: str | None,
    api_keys: Iterable[str],
    cors_allow_origins: str | None,
) -> list[str]:
    """Reasons this process is unsafe to run in production. Empty when safe or not production."""
    if not is_production(app_env):
        return []
    problems: list[str] = []
    keys = [key for key in api_keys if key]
    if not keys:
        problems.append("CORE_API_KEYS is empty")
    for key in keys:
        if key.lower() in DEV_DEFAULT_KEYS:
            problems.append("CORE_API_KEYS contains a development default key")
            break
    if any(len(key) < MIN_KEY_LENGTH for key in keys):
        problems.append(f"every CORE_API_KEYS entry must be at least {MIN_KEY_LENGTH} characters")
    origins = parse_origins(cors_allow_origins)
    if not origins or "*" in origins:
        problems.append("CORS_ALLOW_ORIGINS must list explicit origins in production (not '*')")
    return problems


def enforce_production(problems: list[str], process: str) -> None:
    """Raise so the process does not start. The message names settings, never values."""
    if problems:
        joined = "; ".join(problems)
        raise RuntimeError(f"{process}: refusing to start with APP_ENV=production: {joined}")
