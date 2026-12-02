"""The ops store that request handlers and job executors share.

The BFF lifespan binds ``app.state.ops`` here. A process with no lifespan (the Redis
worker, ``python -m app.jobs.worker``) builds one from settings on first use, so with
``OPS_STORE_BACKEND=fs`` or ``postgres`` it reads the same rows the BFF wrote.
With ``memory`` each process has its own copy, which is why multi-replica deployments
need fs (one host) or postgres.
"""

from __future__ import annotations

import threading

from app.ops.store import OpsStoreSurface

_lock = threading.Lock()
_bound: OpsStoreSurface | None = None
_owned = False  # built here (close on reset) rather than bound by the lifespan


def bind_ops_store(store: OpsStoreSurface | None) -> None:
    global _bound, _owned
    with _lock:
        previous, previous_owned = _bound, _owned
        _bound, _owned = store, False
    if previous_owned and previous is not None and previous is not store:
        close = getattr(previous, "close", None)
        if callable(close):
            close()


def get_ops_store() -> OpsStoreSurface:
    global _bound, _owned
    with _lock:
        if _bound is None:
            from app.core.settings import get_settings
            from app.ops.store import build_ops_store

            _bound, _owned = build_ops_store(get_settings()), True
        return _bound


def reset_ops_store() -> None:
    bind_ops_store(None)
