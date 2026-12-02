"""Redis admission shared by every BFF replica. Same admit/finish interface as the in-memory limiter.

Selected when ``CONTROLS_BACKEND=redis``. Per project, two keys:

- ``ai-core:controls:{project}``: JSON with the rate window, spent tokens, and breaker state.
- ``ai-core:controls:{project}:inflight``: a sorted set of leases (score = expiry, unix time).
  In flight = leases not yet expired. ``finish`` removes one. A request whose ``finish`` never
  runs (replica crash, cancelled task) stops counting when its lease expires, so a lost
  decrement can never lock a project out for good.

Each admit and finish is one Lua script call, so it is atomic in Redis with no lock and no retry
loop: replicas never drop an update under contention. The script mirrors ``transition_admit`` and
``transition_finish`` in ``app.core.controls``; ``test_redis_controls.py`` runs random sequences
through both and requires the same decisions and state. Times are wall-clock (``time.time()``),
because monotonic clocks are per process.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable

from app.core.controls import Decision, ProjectRuntime, _retry
from app.core.keys import KeyDirectory

# Shared Lua: load state, prune expired leases, count live ones.
_LOAD = """
local now = tonumber(ARGV[1])
redis.call('ZREMRANGEBYSCORE', KEYS[2], '-inf', now)
local raw = redis.call('GET', KEYS[1])
local s = {}
if raw then s = cjson.decode(raw) end
local st = {
  tokens_used = tonumber(s.tokens_used or 0),
  window_start = tonumber(s.window_start or -1),
  window_count = tonumber(s.window_count or 0),
  failures = tonumber(s.failures or 0),
  state = s.state or 'closed',
  opened_at = tonumber(s.opened_at or 0),
  probe = (s.probe == true),
}
local inflight = redis.call('ZCOUNT', KEYS[2], now, '+inf')
local function save()
  redis.call('SET', KEYS[1], cjson.encode(st))
end
"""

# ARGV: now, cost, observe(0/1), recovery, max_inflight, rate_limit, quota, lease_ttl, lease_id
# Returns {allowed(0/1), reason, retry_after_seconds(-1 = none), remaining_quota, remaining_rate}
_ADMIT = _LOAD + """
local cost = tonumber(ARGV[2])
local observe = ARGV[3] == '1'
local recovery = tonumber(ARGV[4])
local max_inflight = tonumber(ARGV[5])
local rate = tonumber(ARGV[6])
local quota = tonumber(ARGV[7])
local lease_ttl = tonumber(ARGV[8])
local function deny(reason, retry)
  save()
  return {0, reason, tostring(retry), 0, 0}
end
if st.state == 'open' then
  local elapsed = now - st.opened_at
  if elapsed < recovery then return deny('open', recovery - elapsed) end
  st.state = 'half_open'
  st.probe = false
end
if st.state == 'half_open' and observe then
  if st.probe then return deny('probe', recovery) end
  st.probe = true
end
if inflight >= max_inflight then
  if observe and st.state == 'half_open' then st.probe = false end
  return deny('inflight', 1)
end
if st.window_start < 0 or now - st.window_start >= 60.0 then
  st.window_start = now
  st.window_count = 0
end
if st.window_count >= rate then
  if observe and st.state == 'half_open' then st.probe = false end
  return deny('rate', 60.0 - (now - st.window_start))
end
if st.tokens_used + cost > quota then
  if observe and st.state == 'half_open' then st.probe = false end
  return deny('quota', -1)
end
st.window_count = st.window_count + 1
st.tokens_used = st.tokens_used + cost
redis.call('ZADD', KEYS[2], now + lease_ttl, ARGV[9])
redis.call('EXPIRE', KEYS[2], math.ceil(lease_ttl) + 60)
save()
return {1, 'ok', '-1', quota - st.tokens_used, math.max(0, rate - st.window_count)}
"""

# ARGV: now, ok(0/1), observe(0/1), failure_threshold
_FINISH = _LOAD + """
local ok = ARGV[2] == '1'
local observe = ARGV[3] == '1'
local threshold = tonumber(ARGV[4])
local live = redis.call('ZRANGEBYSCORE', KEYS[2], now, '+inf', 'LIMIT', 0, 1)
if live[1] then redis.call('ZREM', KEYS[2], live[1]) end
if observe then
  if st.state == 'half_open' then
    st.probe = false
    if ok then
      st.state = 'closed'
      st.failures = 0
    else
      st.state = 'open'
      st.opened_at = now
      st.failures = threshold
    end
  elseif ok then
    st.failures = 0
  else
    st.failures = st.failures + 1
    if st.failures >= threshold then
      st.state = 'open'
      st.opened_at = now
    end
  end
end
save()
return 1
"""

_DENIALS = {
    "open": ("circuit_open", 503, "Circuit open for this project so other projects keep capacity"),
    "probe": ("circuit_open", 503, "Circuit half-open for this project; a probe is already in flight"),
    "inflight": ("circuit_open", 503, "Circuit open for this project; too many requests in flight"),
    "rate": ("rate_limited", 429, "Rate limit exceeded for this project"),
    "quota": ("quota_exceeded", 429, "Token quota exceeded for this project"),
}


class RedisControls:
    def __init__(
        self,
        url: str,
        directory: KeyDirectory,
        *,
        failure_threshold: int,
        recovery_seconds: float,
        max_inflight: int,
        inflight_lease_seconds: float = 150.0,
        clock: Callable[[], float] = time.time,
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
        self._lease = max(0.1, inflight_lease_seconds)
        self._clock = clock
        self._client = None
        self._admit_script = None
        self._finish_script = None

    async def _redis(self):
        if self._client is None:
            self._client = self._aioredis.from_url(self._url, decode_responses=True)
            self._admit_script = self._client.register_script(_ADMIT)
            self._finish_script = self._client.register_script(_FINISH)
        return self._client

    async def admit(self, project_id: str, token_cost: int, *, observe: bool) -> Decision:
        policy = self._directory.policy(project_id)
        if policy is None:
            return Decision(False, code="unauthorized", status=401, message="Unknown project")
        await self._redis()
        allowed, reason, retry, quota_left, rate_left = await self._admit_script(
            keys=[_state_key(project_id), _lease_key(project_id)],
            args=[
                repr(self._clock()),
                token_cost,
                1 if observe else 0,
                repr(float(self._recovery)),
                self._max_inflight,
                policy.rate_limit_per_min,
                policy.token_quota,
                repr(float(self._lease)),
                uuid.uuid4().hex,
            ],
        )
        if int(allowed) == 1:
            return Decision(allowed=True, remaining_quota=int(quota_left), remaining_rate=int(rate_left))
        code, status, message = _DENIALS[str(reason)]
        seconds = float(retry)
        return Decision(
            allowed=False,
            code=code,
            status=status,
            message=message,
            retry_after=None if seconds < 0 else _retry(seconds),
        )

    async def finish(self, project_id: str, *, ok: bool, observe: bool) -> None:
        await self._redis()
        await self._finish_script(
            keys=[_state_key(project_id), _lease_key(project_id)],
            args=[repr(self._clock()), 1 if ok else 0, 1 if observe else 0, self._threshold],
        )

    async def snapshot(self, project_id: str) -> dict:
        """Current state for tests and diagnostics: the JSON fields plus live in-flight leases."""
        client = await self._redis()
        runtime = _decode(await client.get(_state_key(project_id)))
        runtime.inflight = int(await client.zcount(_lease_key(project_id), self._clock(), "+inf"))
        return json.loads(_encode(runtime))


def _state_key(project_id: str) -> str:
    return f"ai-core:controls:{project_id}"


def _lease_key(project_id: str) -> str:
    return f"ai-core:controls:{project_id}:inflight"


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
