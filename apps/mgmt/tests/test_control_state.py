"""Control-row mapping and limiter selection. These do not need Postgres."""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest

from app.core.controls import InMemoryControls, ProjectRuntime, build_controls
from app.core.keys import KeyDirectory
from app.core.pg_controls import PostgresControls
from app.core.settings import get_settings
from app.ops.control_state import control_values, runtime_from_row


def test_absent_row_is_a_fresh_runtime():
    assert runtime_from_row(None) == ProjectRuntime()


def test_window_and_breaker_round_trip():
    runtime = ProjectRuntime(
        tokens_used=4,
        window_start=1_700_000_000.0,
        window_count=3,
        inflight=2,
        failures=5,
        state="open",
        opened_at=1_700_000_030.0,
        probe=False,
    )
    values = control_values(runtime)
    loaded = runtime_from_row(values)
    assert loaded.tokens_used == 4
    assert loaded.window_count == 3
    assert loaded.inflight == 2
    assert loaded.failures == 5
    assert loaded.state == "open"
    assert loaded.probe is False
    assert loaded.window_start == pytest.approx(runtime.window_start)
    assert loaded.opened_at == pytest.approx(runtime.opened_at)


def test_unset_window_and_breaker_are_null():
    values = control_values(ProjectRuntime())
    assert values["window_start"] is None
    assert values["opened_at"] is None
    assert values["tokens_used"] == 0
    loaded = runtime_from_row(
        {
            "tokens_used": 0,
            "window_start": None,
            "window_count": 0,
            "inflight": 0,
            "failures": 0,
            "state": "closed",
            "opened_at": None,
            "probe": False,
        }
    )
    assert loaded == ProjectRuntime()


def test_half_open_probe_round_trips():
    moment = datetime.fromtimestamp(1_700_000_100.0, tz=timezone.utc)
    loaded = runtime_from_row(
        {
            "tokens_used": 1,
            "window_start": moment,
            "window_count": 1,
            "inflight": 0,
            "failures": 2,
            "state": "half_open",
            "opened_at": moment,
            "probe": True,
        }
    )
    assert loaded.state == "half_open"
    assert loaded.probe is True
    assert loaded.window_start == pytest.approx(moment.timestamp())


def test_postgres_store_uses_the_same_memory_limiter(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("CONTROLS_BACKEND", "memory")
    monkeypatch.setenv("OPS_STORE_BACKEND", "postgres")
    get_settings.cache_clear()
    store = MagicMock()
    store.backend = "postgres"
    controls = build_controls(get_settings(), KeyDirectory(), store)
    assert isinstance(controls, PostgresControls)
    store.rebuild_control_state.assert_called_once()


def test_memory_store_does_not_rebuild_spent_quota(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("CONTROLS_BACKEND", "memory")
    monkeypatch.setenv("OPS_STORE_BACKEND", "memory")
    get_settings.cache_clear()
    store = MagicMock()
    store.backend = "memory"
    controls = build_controls(get_settings(), KeyDirectory(), store)
    assert isinstance(controls, InMemoryControls)
    store.rebuild_control_state.assert_not_called()


def test_redis_controls_do_not_also_write_project_controls(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("CORE_API_KEYS", "test-mgmt-key")
    monkeypatch.setenv("CONTROLS_BACKEND", "redis")
    monkeypatch.setenv("REDIS_URL", "")
    get_settings.cache_clear()
    store = MagicMock()
    store.backend = "postgres"
    with pytest.raises(RuntimeError, match="REDIS_URL"):
        build_controls(get_settings(), KeyDirectory(), store)
    store.rebuild_control_state.assert_not_called()
