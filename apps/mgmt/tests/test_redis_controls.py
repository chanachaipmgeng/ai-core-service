"""RedisControls against a real Redis: shared by several BFF replicas.

Regression for the load test that left a project at 503 forever: under contention the old
spin-lock dropped finish() updates, so the in-flight counter never came back down.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import socket
import subprocess
import time
from typing import Iterator

import pytest

from app.core.keys import KeyDirectory, ProjectPolicy
from app.core.redis_controls import RedisControls


@pytest.fixture()
def redis_url() -> Iterator[str]:
    pytest.importorskip("redis")
    if os.environ.get("REDIS_TEST_URL"):
        yield os.environ["REDIS_TEST_URL"]
        return
    binary = shutil.which("redis-server")
    if binary is None:
        pytest.skip("redis-server is not installed and REDIS_TEST_URL is not set")
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    proc = subprocess.Popen(
        [binary, "--port", str(port), "--save", "", "--appendonly", "no"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            with socket.socket() as probe:
                if probe.connect_ex(("127.0.0.1", port)) == 0:
                    break
            time.sleep(0.05)
        yield f"redis://127.0.0.1:{port}/0"
    finally:
        proc.terminate()
        proc.wait(timeout=5)


def _directory(rate: int = 1_000_000, quota: int = 1_000_000_000) -> KeyDirectory:
    directory = KeyDirectory()
    directory.upsert_policy(ProjectPolicy(project_id="alpha", rate_limit_per_min=rate, token_quota=quota))
    return directory


def _controls(url: str, directory: KeyDirectory, **extra) -> RedisControls:
    values = dict(failure_threshold=5, recovery_seconds=30.0, max_inflight=8)
    values.update(extra)
    return RedisControls(url, directory, **values)


async def _flush(url: str) -> None:
    import redis.asyncio as aioredis

    client = aioredis.from_url(url)
    await client.flushdb()
    await client.aclose()


def test_no_lost_finish_under_contention_across_replicas(redis_url):
    """Two replicas, 400 concurrent requests each: in-flight must return to zero."""

    async def scenario() -> None:
        await _flush(redis_url)
        directory = _directory()
        replicas = [_controls(redis_url, directory, max_inflight=10_000) for _ in range(2)]

        async def one(controls: RedisControls) -> bool:
            decision = await controls.admit("alpha", 1, observe=False)
            if not decision.allowed:
                return False
            await asyncio.sleep(0)
            await controls.finish("alpha", ok=True, observe=False)
            return True

        results = await asyncio.gather(*(one(replicas[i % 2]) for i in range(800)))
        assert all(results), f"{results.count(False)} admits were refused by lock contention"
        snapshot = await replicas[0].snapshot("alpha")
        assert snapshot["inflight"] == 0
        assert snapshot["window_count"] == 800
        assert snapshot["tokens_used"] == 800

    asyncio.run(scenario())


def test_lost_finish_self_heals_when_the_lease_expires(redis_url):
    """A request whose finish() never runs (crashed replica, cancelled task) stops counting."""

    async def scenario() -> None:
        await _flush(redis_url)
        controls = _controls(redis_url, _directory(), max_inflight=2, inflight_lease_seconds=0.5)
        assert (await controls.admit("alpha", 1, observe=False)).allowed
        assert (await controls.admit("alpha", 1, observe=False)).allowed
        refused = await controls.admit("alpha", 1, observe=False)
        assert not refused.allowed and refused.code == "circuit_open"
        await asyncio.sleep(0.7)
        assert (await controls.admit("alpha", 1, observe=False)).allowed

    asyncio.run(scenario())


def test_rate_window_and_breaker_are_shared_across_replicas(redis_url):
    async def scenario() -> None:
        await _flush(redis_url)
        directory = _directory(rate=3)
        first, second = _controls(redis_url, directory), _controls(redis_url, directory)
        for controls in (first, second, first):
            decision = await controls.admit("alpha", 1, observe=False)
            assert decision.allowed
            await controls.finish("alpha", ok=True, observe=False)
        limited = await second.admit("alpha", 1, observe=False)
        assert limited.status == 429 and limited.code == "rate_limited"
        assert 0 < (limited.retry_after or 0) <= 60

        await _flush(redis_url)
        breaker = [_controls(redis_url, _directory(), failure_threshold=2, recovery_seconds=0.5) for _ in range(2)]
        for controls in breaker:
            assert (await controls.admit("alpha", 1, observe=True)).allowed
            await controls.finish("alpha", ok=False, observe=True)
        opened = await breaker[1].admit("alpha", 1, observe=True)
        assert opened.code == "circuit_open" and opened.status == 503
        await asyncio.sleep(0.6)
        probe = await breaker[0].admit("alpha", 1, observe=True)
        assert probe.allowed  # half-open probe, decided on wall-clock time both replicas share
        await breaker[0].finish("alpha", ok=True, observe=True)
        assert (await breaker[1].snapshot("alpha"))["state"] == "closed"

    asyncio.run(scenario())


@pytest.mark.parametrize("seed", [1, 2, 3, 4, 5])
def test_lua_script_matches_the_python_transitions(redis_url, seed):
    """Random admit/finish sequences through Redis and through transition_admit/finish agree."""
    import random

    from app.core.controls import ProjectRuntime, transition_admit, transition_finish

    rng = random.Random(seed)
    policy = ProjectPolicy(project_id="alpha", rate_limit_per_min=7, token_quota=60)
    directory = KeyDirectory()
    directory.upsert_policy(policy)
    clock = {"now": 1_700_000_000.0}
    settings = dict(failure_threshold=3, recovery_seconds=5.0, max_inflight=4)

    async def scenario() -> None:
        await _flush(redis_url)
        controls = _controls(
            redis_url, directory, inflight_lease_seconds=10_000.0, clock=lambda: clock["now"], **settings
        )
        ref = ProjectRuntime()
        for step in range(400):
            clock["now"] += rng.choice([0.0, 0.1, 0.5, 1.0, 3.0, 7.0, 20.0])
            observe = rng.random() < 0.6
            if rng.random() < 0.55:
                cost = rng.choice([1, 1, 2, 5])
                ref, expected = transition_admit(
                    ref, policy, cost, observe, clock["now"], settings["recovery_seconds"], settings["max_inflight"]
                )
                got = await controls.admit("alpha", cost, observe=observe)
                assert (got.allowed, got.code, got.status, got.retry_after) == (
                    expected.allowed,
                    expected.code,
                    expected.status,
                    expected.retry_after,
                ), f"step {step}"
                if expected.allowed:
                    assert (got.remaining_quota, got.remaining_rate) == (
                        expected.remaining_quota,
                        expected.remaining_rate,
                    ), f"step {step}"
            else:
                ok = rng.random() < 0.6
                ref = transition_finish(
                    ref, ok=ok, observe=observe, now=clock["now"], failure_threshold=settings["failure_threshold"]
                )
                await controls.finish("alpha", ok=ok, observe=observe)
            snap = await controls.snapshot("alpha")
            for field in ("tokens_used", "window_count", "inflight", "failures", "state", "probe"):
                assert snap[field] == getattr(ref, field), f"step {step} {field}"
            assert snap["window_start"] == pytest.approx(ref.window_start)
            assert snap["opened_at"] == pytest.approx(ref.opened_at)

    asyncio.run(scenario())
