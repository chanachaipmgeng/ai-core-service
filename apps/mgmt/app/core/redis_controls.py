"""Redis admission. Same admit/finish interface as the in-memory limiter.

Selected only when ``CONTROLS_BACKEND=redis``. CI does not install redis and does
not run this backend. State transitions are ``transition_admit`` / ``transition_finish``.
"""

from __future__ import annotations

import asyncio
import json
import time

from app.core.controls import Decision, ProjectRuntime, transition_admit, transition_finish
from app.core.keys import KeyDirectory


class RedisControls:
    def __init__(
        self,
        url: str,
        directory: KeyDirectory,
        *,
        failure_threshold: int,
        recovery_seconds: float,
        max_inflight: int,
    ) -> None:
        if not (url or "").strip():
            raise RuntimeError(
                "REDIS_URL is required when CONTROLS_BACKEND=redis. "
                "Leave CONTROLS_BACKEND=memory to keep limits in-process."
            )
        try:
            import redis.asyncio as aioredis
        except ImportError as exc:
            raise RuntimeError(
                "CONTROLS_BACKEND=redis requires the optional redis package, which CI does not install. "
                "Use CONTROLS_BACKEND=memory."
            ) from exc
        self._url = url.strip()
        self._aioredis = aioredis
        self._directory = directory
        self._threshold = max(1, failure_threshold)
        self._recovery = recovery_seconds
        self._max_inflight = max(1, max_inflight)
        self._client = None

    async def _redis(self):
        if self._client is None:
            self._client = self._aioredis.from_url(self._url, decode_responses=True)
        return self._client

    async def admit(self, project_id: str, token_cost: int, *, observe: bool) -> Decision:
        policy = self._directory.policy(project_id)
        if policy is None:
            return Decision(False, code="unauthorized", status=401, message="Unknown project")

        def step(runtime: ProjectRuntime):
            return transition_admit(
                runtime,
                policy,
                token_cost,
                observe,
                time.monotonic(),
                self._recovery,
                self._max_inflight,
            )

        _runtime, decision = await self._update(project_id, step)
        return decision

    async def finish(self, project_id: str, *, ok: bool, observe: bool) -> None:
        def step(runtime: ProjectRuntime):
            updated = transition_finish(
                runtime,
                ok=ok,
                observe=observe,
                now=time.monotonic(),
                failure_threshold=self._threshold,
            )
            return updated, None

        await self._update(project_id, step)

    async def _update(self, project_id: str, step):
        client = await self._redis()
        lock = f"ai-core:lock:controls:{project_id}"
        key = f"ai-core:controls:{project_id}"
        for _ in range(25):
            owned = await client.set(lock, "1", nx=True, ex=2)
            if not owned:
                await asyncio.sleep(0.01)
                continue
            try:
                raw = await client.get(key)
                runtime = _decode(raw)
                updated, decision = step(runtime)
                await client.set(key, _encode(updated))
                return updated, decision
            finally:
                await client.delete(lock)
        return ProjectRuntime(), Decision(
            False,
            code="circuit_open",
            status=503,
            message="Project controls are busy; retry shortly",
            retry_after=1,
        )


def _encode(runtime: ProjectRuntime) -> str:
    return json.dumps(
        {
            "tokens_used": runtime.tokens_used,
            "window_start": runtime.window_start,
            "window_count": runtime.window_count,
            "inflight": runtime.inflight,
            "failures": runtime.failures,
            "state": runtime.state,
            "opened_at": runtime.opened_at,
            "probe": runtime.probe,
        }
    )


def _decode(raw: str | None) -> ProjectRuntime:
    if not raw:
        return ProjectRuntime()
    data = json.loads(raw)
    return ProjectRuntime(
        tokens_used=int(data.get("tokens_used", 0)),
        window_start=float(data.get("window_start", -1)),
        window_count=int(data.get("window_count", 0)),
        inflight=int(data.get("inflight", 0)),
        failures=int(data.get("failures", 0)),
        state=str(data.get("state") or "closed"),
        opened_at=float(data.get("opened_at", 0)),
        probe=bool(data.get("probe", False)),
    )
