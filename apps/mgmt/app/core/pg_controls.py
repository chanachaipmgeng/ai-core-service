"""Admission against ``project_controls`` in the Postgres ops store.

Selected when ``CONTROLS_BACKEND=memory`` and the ops store backend is postgres.
``CONTROLS_BACKEND=redis`` does not use this class. The clock is wall time because
``window_start`` and ``opened_at`` have to survive a process restart.
``rebuild_control_state`` has already set ``tokens_used`` from ``usage_logs``.
"""

from __future__ import annotations

import time

from app.core.controls import Decision, transition_admit, transition_finish
from app.core.keys import KeyDirectory


class PostgresControls:
    def __init__(
        self,
        store,
        directory: KeyDirectory,
        *,
        failure_threshold: int,
        recovery_seconds: float,
        max_inflight: int,
        clock=time.time,
    ) -> None:
        self._store = store
        self._directory = directory
        self._threshold = max(1, failure_threshold)
        self._recovery = recovery_seconds
        self._max_inflight = max(1, max_inflight)
        self._clock = clock
        store.rebuild_control_state()

    async def admit(self, project_id: str, token_cost: int, *, observe: bool) -> Decision:
        policy = self._directory.policy(project_id)
        if policy is None:
            return Decision(False, code="unauthorized", status=401, message="Unknown project")

        def step(runtime):
            return transition_admit(
                runtime,
                policy,
                token_cost,
                observe,
                self._clock(),
                self._recovery,
                self._max_inflight,
            )

        return self._store.mutate_control(project_id, step)

    async def finish(self, project_id: str, *, ok: bool, observe: bool) -> None:
        def step(runtime):
            updated = transition_finish(
                runtime,
                ok=ok,
                observe=observe,
                now=self._clock(),
                failure_threshold=self._threshold,
            )
            return updated, None

        self._store.mutate_control(project_id, step)
