"""Per-project rate limit, token quota, and circuit breaker.

``build_controls`` is the swap point. ``CONTROLS_BACKEND=memory`` (default) keeps
counters in the BFF process, unless the ops store is Postgres: those rows then
live in ``project_controls``, and spent tokens are rebuilt from ``usage_logs``
on startup. ``CONTROLS_BACKEND=redis`` uses the same admit/finish methods against
Redis and does not also write ``project_controls``. There is no second limiter.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass, replace
from typing import Protocol

from app.core.keys import KeyDirectory, ProjectPolicy
from app.core.settings import Settings


@dataclass(frozen=True)
class Decision:
    allowed: bool
    code: str | None = None
    status: int = 200
    message: str = ""
    retry_after: int | None = None
    remaining_quota: int | None = None
    remaining_rate: int | None = None


@dataclass
class ProjectRuntime:
    tokens_used: int = 0
    window_start: float = -1.0
    window_count: int = 0
    inflight: int = 0
    failures: int = 0
    state: str = "closed"  # closed | open | half_open
    opened_at: float = 0.0
    probe: bool = False


class Admission(Protocol):
    async def admit(self, project_id: str, token_cost: int, *, observe: bool) -> Decision: ...

    async def finish(self, project_id: str, *, ok: bool, observe: bool) -> None: ...


def transition_admit(
    runtime: ProjectRuntime,
    policy: ProjectPolicy,
    token_cost: int,
    observe: bool,
    now: float,
    recovery_seconds: float,
    max_inflight: int,
) -> tuple[ProjectRuntime, Decision]:
    """Pure state step. Memory and Redis both call this so the rules stay one place."""
    rt = replace(runtime)
    if rt.state == "open":
        elapsed = now - rt.opened_at
        if elapsed < recovery_seconds:
            return rt, _deny(
                "circuit_open",
                503,
                "Circuit open for this project so other projects keep capacity",
                retry_after=_retry(recovery_seconds - elapsed),
            )
        rt.state = "half_open"
        rt.probe = False

    if rt.state == "half_open" and observe:
        if rt.probe:
            return rt, _deny(
                "circuit_open",
                503,
                "Circuit half-open for this project; a probe is already in flight",
                retry_after=_retry(recovery_seconds),
            )
        rt.probe = True

    if rt.inflight >= max_inflight:
        if observe and rt.state == "half_open":
            rt.probe = False
        return rt, _deny(
            "circuit_open",
            503,
            "Circuit open for this project; too many requests in flight",
            retry_after=1,
        )

    if rt.window_start < 0 or now - rt.window_start >= 60.0:
        rt.window_start = now
        rt.window_count = 0
    if rt.window_count >= policy.rate_limit_per_min:
        if observe and rt.state == "half_open":
            rt.probe = False
        return rt, _deny(
            "rate_limited",
            429,
            "Rate limit exceeded for this project",
            retry_after=_retry(60.0 - (now - rt.window_start)),
        )

    if rt.tokens_used + token_cost > policy.token_quota:
        if observe and rt.state == "half_open":
            rt.probe = False
        return rt, _deny(
            "quota_exceeded",
            429,
            "Token quota exceeded for this project",
            retry_after=None,
        )

    rt.window_count += 1
    rt.tokens_used += token_cost
    rt.inflight += 1
    return rt, Decision(
        allowed=True,
        remaining_quota=policy.token_quota - rt.tokens_used,
        remaining_rate=max(0, policy.rate_limit_per_min - rt.window_count),
    )


def transition_finish(
    runtime: ProjectRuntime,
    *,
    ok: bool,
    observe: bool,
    now: float,
    failure_threshold: int,
) -> ProjectRuntime:
    rt = replace(runtime)
    if rt.inflight > 0:
        rt.inflight -= 1
    if not observe:
        return rt
    if rt.state == "half_open":
        rt.probe = False
        if ok:
            rt.state = "closed"
            rt.failures = 0
        else:
            rt.state = "open"
            rt.opened_at = now
            rt.failures = failure_threshold
        return rt
    if ok:
        rt.failures = 0
        return rt
    rt.failures += 1
    if rt.failures >= failure_threshold:
        rt.state = "open"
        rt.opened_at = now
    return rt


class InMemoryControls:
    def __init__(
        self,
        directory: KeyDirectory,
        *,
        failure_threshold: int,
        recovery_seconds: float,
        max_inflight: int,
        clock=time.monotonic,
    ) -> None:
        self._directory = directory
        self._threshold = max(1, failure_threshold)
        self._recovery = recovery_seconds
        self._max_inflight = max(1, max_inflight)
        self._clock = clock
        self._runtime: dict[str, ProjectRuntime] = {}
        self._lock = threading.Lock()

    async def admit(self, project_id: str, token_cost: int, *, observe: bool) -> Decision:
        with self._lock:
            policy = self._directory.policy(project_id)
            if policy is None:
                return _deny("unauthorized", 401, "Unknown project")
            current = self._runtime.get(project_id) or ProjectRuntime()
            updated, decision = transition_admit(
                current,
                policy,
                token_cost,
                observe,
                self._clock(),
                self._recovery,
                self._max_inflight,
            )
            self._runtime[project_id] = updated
            return decision

    async def finish(self, project_id: str, *, ok: bool, observe: bool) -> None:
        with self._lock:
            current = self._runtime.get(project_id) or ProjectRuntime()
            self._runtime[project_id] = transition_finish(
                current,
                ok=ok,
                observe=observe,
                now=self._clock(),
                failure_threshold=self._threshold,
            )


def build_controls(settings: Settings, directory: KeyDirectory, store=None) -> Admission:
    """Select the limiter. Memory is the default; Redis is the only alternate.

    A Postgres ops store keeps the memory limiter's rows in ``project_controls``.
    That is the same limiter, not a third backend.
    """
    backend = (settings.controls_backend or "memory").strip().lower()
    if backend in {"memory", "inmemory", "in-memory", "local"}:
        if store is not None and getattr(store, "backend", None) == "postgres":
            from app.core.pg_controls import PostgresControls

            return PostgresControls(
                store,
                directory,
                failure_threshold=settings.breaker_failure_threshold,
                recovery_seconds=settings.breaker_recovery_seconds,
                max_inflight=settings.breaker_max_inflight,
            )
        return InMemoryControls(
            directory,
            failure_threshold=settings.breaker_failure_threshold,
            recovery_seconds=settings.breaker_recovery_seconds,
            max_inflight=settings.breaker_max_inflight,
        )
    if backend == "redis":
        from app.core.redis_controls import RedisControls

        return RedisControls(
            settings.redis_url,
            directory,
            failure_threshold=settings.breaker_failure_threshold,
            recovery_seconds=settings.breaker_recovery_seconds,
            max_inflight=settings.breaker_max_inflight,
            inflight_lease_seconds=settings.controls_inflight_lease_seconds,
        )
    raise RuntimeError(
        f"Unknown CONTROLS_BACKEND={backend!r}. Use memory (default) or redis — not a second limiter."
    )


def _deny(code: str, status: int, message: str, retry_after: int | None = None) -> Decision:
    return Decision(allowed=False, code=code, status=status, message=message, retry_after=retry_after)


def _retry(seconds: float) -> int:
    if seconds <= 1:
        return 1
    return int(seconds + 0.999)
