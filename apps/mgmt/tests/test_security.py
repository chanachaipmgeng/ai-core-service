"""P0 security baseline: token cost floor, body limit, webhook egress, CORS, production guard."""

from __future__ import annotations

import asyncio
import json
import socket
from contextlib import contextmanager
from typing import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_core_common.security import cors_options, key_matches, production_problems
from app.core.settings import get_settings
from app.jobs.models import Job, utcnow
from app.jobs.webhook import (
    WebhookRejected,
    check_webhook_target,
    check_webhook_url,
    deliver_webhook,
    sign_body,
)
from app.main import app

ALPHA = {"X-API-Key": "alpha-secret"}
STRONG_CLIENT_KEY = "client-key-0123456789abcdef0123"
STRONG_PROXY_KEY = "proxy-key-0123456789abcdef01234"


def _keys(quota: int = 1000) -> str:
    return json.dumps(
        [{"project_id": "alpha", "key": "alpha-secret", "rate_limit_per_min": 1000, "token_quota": quota}]
    )


@contextmanager
def mgmt_client(monkeypatch: pytest.MonkeyPatch, **env: str) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_TRAIN_EXECUTOR": "stub",
        "JOB_QUEUE_BACKEND": "memory",
        "CONTROLS_BACKEND": "memory",
        "OPS_STORE_BACKEND": "memory",
        "PROJECT_API_KEYS": _keys(),
    }
    values.update(env)
    for key, value in values.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    try:
        with TestClient(app) as client:
            yield client
    finally:
        get_settings.cache_clear()


def _code(response) -> str:
    body = response.json()
    detail = body.get("detail", body)
    return detail.get("error", detail)["code"]


# --- token cost -------------------------------------------------------------------------


def test_caller_cannot_declare_a_cost_below_the_route_rule(monkeypatch: pytest.MonkeyPatch):
    rules = json.dumps({"/v1/core/jobs": 50})
    with mgmt_client(monkeypatch, TOKEN_COST_RULES=rules) as client:
        cheap = client.post(
            "/v1/core/jobs", headers={**ALPHA, "X-Token-Cost": "1"}, json={"type": "video", "tokens": 1}
        )
        assert cheap.status_code == 202, cheap.text
        assert cheap.headers["X-Quota-Remaining"] == "950"

        larger = client.post(
            "/v1/core/jobs", headers={**ALPHA, "X-Token-Cost": "70"}, json={"type": "video"}
        )
        assert larger.status_code == 202, larger.text
        assert larger.headers["X-Quota-Remaining"] == "880"


def test_longest_prefix_rule_wins_and_default_applies_elsewhere(monkeypatch: pytest.MonkeyPatch):
    from app.core.guard import route_token_cost

    rules = {"/v1/core/gateway": 5, "/v1/core/gateway/v1/llm": 40}
    assert route_token_cost("/v1/core/gateway/v1/llm/generate", rules, 1) == 40
    assert route_token_cost("/v1/core/gateway/v1/embeddings", rules, 1) == 5
    assert route_token_cost("/v1/core/gatewayx/a", rules, 1) == 1
    assert route_token_cost("/v1/core/face/v1/face/detect", rules, 3) == 3


@pytest.mark.parametrize(
    "raw",
    ['[1, 2]', '{"/v1/mgmt/x": 3}', '{"/v1/core/jobs": 0}', '{"/v1/core/jobs": "5"}', "{bad"],
)
def test_bad_token_cost_rules_fail_startup(monkeypatch: pytest.MonkeyPatch, raw: str):
    with pytest.raises(ValueError):
        with mgmt_client(monkeypatch, TOKEN_COST_RULES=raw):
            pass


# --- body limit -------------------------------------------------------------------------


def test_body_over_limit_is_413_before_the_handler(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, CORE_MAX_BODY_BYTES="200") as client:
        big = client.post(
            "/v1/core/jobs", headers=ALPHA, json={"type": "video", "payload": {"x": "a" * 500}}
        )
        assert big.status_code == 413
        assert _code(big) == "payload_too_large"

        def chunks():
            for _ in range(10):
                yield b"a" * 50

        chunked = client.post(
            "/v1/core/jobs",
            headers={**ALPHA, "Content-Type": "application/json"},
            content=chunks(),
        )
        assert chunked.status_code == 413

        small = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "video"})
        assert small.status_code == 202, small.text


def test_unauthenticated_large_body_is_401_not_read(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, CORE_MAX_BODY_BYTES="200") as client:
        response = client.post("/v1/core/jobs", content=b"a" * 1000)
        assert response.status_code == 401


# --- webhook egress ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:8091/v1/models",
        "http://localhost:8093/hook",
        "http://10.1.2.3/hook",
        "http://192.168.1.10/hook",
        "http://[::1]/hook",
        "http://[::ffff:127.0.0.1]/hook",
        "http://0.0.0.0/hook",
        "http://user:pw@example.test/hook",
        "ftp://example.test/hook",
    ],
)
def test_submit_rejects_private_and_malformed_webhooks(monkeypatch: pytest.MonkeyPatch, url: str):
    with mgmt_client(monkeypatch) as client:
        response = client.post("/v1/core/jobs", headers=ALPHA, json={"type": "video", "webhook_url": url})
        assert response.status_code == 400, url


def test_allowlist_limits_webhook_hosts(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, JOB_WEBHOOK_ALLOWED_HOSTS="hooks.example.com") as client:
        ok = client.post(
            "/v1/core/jobs",
            headers=ALPHA,
            json={"type": "video", "webhook_url": "https://a.hooks.example.com/job"},
        )
        assert ok.status_code == 202, ok.text
        other = client.post(
            "/v1/core/jobs",
            headers=ALPHA,
            json={"type": "video", "webhook_url": "https://evil.example.org/job"},
        )
        assert other.status_code == 400


def _fake_dns(address: str):
    def resolver(host, port, *args, **kwargs):
        family = socket.AF_INET6 if ":" in address else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (address, port))]

    return resolver


def test_delivery_rechecks_dns_and_blocks_a_private_answer(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JOB_WEBHOOK_ALLOW_PRIVATE", "false")
    get_settings.cache_clear()
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("10.0.0.7"))
    settings = get_settings()
    # Static check passes (a name), DNS points inside the network.
    assert check_webhook_url("https://rebind.example.test/hook", settings) == "rebind.example.test"
    with pytest.raises(WebhookRejected):
        asyncio.run(check_webhook_target("https://rebind.example.test/hook", settings))

    job = Job(
        job_id="j1",
        project_id="alpha",
        type="video",
        status="succeeded",
        payload={},
        webhook_url="https://rebind.example.test/hook",
        result=None,
        error=None,
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    with pytest.raises(WebhookRejected):
        asyncio.run(deliver_webhook(job))
    get_settings.cache_clear()


def test_public_dns_answer_passes(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
    asyncio.run(check_webhook_target("https://hooks.example.com/job", get_settings()))


def _hook_job(url: str) -> Job:
    return Job(
        job_id="j2",
        project_id="alpha",
        type="video",
        status="succeeded",
        payload={},
        webhook_url=url,
        result=None,
        error=None,
        created_at=utcnow(),
        updated_at=utcnow(),
    )


def test_delivery_connects_to_the_checked_address_not_a_second_lookup(monkeypatch: pytest.MonkeyPatch):
    """DNS rebinding: the first answer is public, any later answer is private."""
    monkeypatch.setenv("JOB_WEBHOOK_ALLOW_PRIVATE", "false")
    get_settings.cache_clear()
    answers = iter(["93.184.216.34", "127.0.0.1", "127.0.0.1"])

    def rebinding_dns(host, port, *args, **kwargs):
        return _fake_dns(next(answers))(host, port)

    monkeypatch.setattr(socket, "getaddrinfo", rebinding_dns)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(204)

    job = _hook_job("https://hooks.example.com:8443/job?x=1")
    asyncio.run(deliver_webhook(job, transport=httpx.MockTransport(handler)))
    assert len(seen) == 1
    sent = seen[0]
    assert sent.url.host == "93.184.216.34"
    assert sent.url.port == 8443
    assert sent.url.raw_path == b"/job?x=1"
    assert sent.headers["host"] == "hooks.example.com:8443"
    assert sent.extensions["sni_hostname"] == "hooks.example.com"
    get_settings.cache_clear()


def test_pinned_delivery_ignores_proxy_env(monkeypatch: pytest.MonkeyPatch):
    """A proxy tunnel would verify TLS against the pinned IP, so pinned delivery goes direct.

    httpx skips env proxies whenever a transport is passed, so check the client options instead.
    """
    get_settings.cache_clear()
    monkeypatch.setattr(socket, "getaddrinfo", _fake_dns("93.184.216.34"))
    real_client = httpx.AsyncClient
    options: list[dict] = []

    def recording_client(**kwargs):
        options.append(kwargs)
        kwargs["transport"] = httpx.MockTransport(lambda request: httpx.Response(204))
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", recording_client)
    asyncio.run(deliver_webhook(_hook_job("https://hooks.example.com/job")))
    assert options and options[0]["trust_env"] is False
    get_settings.cache_clear()


def test_delivery_tries_the_next_checked_address(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()

    def two_answers(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.35", port)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", two_answers)
    tried: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        tried.append(request.url.host)
        if len(tried) == 1:
            raise httpx.ConnectError("refused", request=request)
        return httpx.Response(200)

    asyncio.run(deliver_webhook(_hook_job("http://hooks.example.com/job"), transport=httpx.MockTransport(handler)))
    assert tried == ["93.184.216.34", "93.184.216.35"]
    get_settings.cache_clear()


def test_one_private_answer_blocks_delivery_before_any_connect(monkeypatch: pytest.MonkeyPatch):
    get_settings.cache_clear()

    def mixed(host, port, *args, **kwargs):
        return [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", port)),
        ]

    monkeypatch.setattr(socket, "getaddrinfo", mixed)

    def handler(request: httpx.Request) -> httpx.Response:  # pragma: no cover - must not run
        raise AssertionError("connected despite a private answer")

    with pytest.raises(WebhookRejected):
        asyncio.run(deliver_webhook(_hook_job("https://hooks.example.com/job"), transport=httpx.MockTransport(handler)))
    get_settings.cache_clear()


def test_allow_private_is_a_dev_escape_hatch(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("JOB_WEBHOOK_ALLOW_PRIVATE", "true")
    get_settings.cache_clear()
    asyncio.run(check_webhook_target("http://127.0.0.1:9000/hook", get_settings()))
    get_settings.cache_clear()


def test_signature_is_hmac_of_timestamp_and_body():
    import hashlib
    import hmac

    body = b'{"job_id":"j1"}'
    expected = hmac.new(b"s3cret", b"1700000000." + body, hashlib.sha256).hexdigest()
    assert sign_body("s3cret", "1700000000", body) == f"sha256={expected}"


# --- CORS and keys ----------------------------------------------------------------------


def test_cors_wildcard_never_allows_credentials():
    assert cors_options("*")["allow_credentials"] is False
    assert cors_options("")["allow_origins"] == ["*"]
    explicit = cors_options("https://console.example.com, https://ops.example.com/")
    assert explicit["allow_origins"] == ["https://console.example.com", "https://ops.example.com"]
    assert explicit["allow_credentials"] is True


def test_key_matches_is_exact():
    assert key_matches(" abc ", {"abc"})
    assert not key_matches("ab", {"abc"})
    assert not key_matches("", {"abc"})
    assert not key_matches(None, {"abc"})


# --- production guard -------------------------------------------------------------------


def test_development_defaults_still_start(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, APP_ENV="development") as client:
        assert client.get("/health").status_code == 200


def test_production_refuses_unsafe_defaults(monkeypatch: pytest.MonkeyPatch):
    env = {
        "APP_ENV": "production",
        "CORE_API_KEYS": "dev-key-change-me",
        "CORS_ALLOW_ORIGINS": "*",
        "OPS_STORE_BACKEND": "postgres",
        "OPS_DATABASE_URL": "postgresql://ai_core:ai_core@postgres:5432/ai_core",
    }
    with pytest.raises(RuntimeError) as caught:
        with mgmt_client(monkeypatch, **env):
            pass
    message = str(caught.value)
    assert "development default key" in message
    assert "CORS_ALLOW_ORIGINS" in message
    assert "PROXY_API_KEY" in message
    assert "default Postgres password" in message
    assert "dev-key-change-me" not in message  # names settings, never values


def test_production_refuses_proxy_key_equal_to_a_client_key(monkeypatch: pytest.MonkeyPatch):
    env = {
        "APP_ENV": "production",
        "CORE_API_KEYS": STRONG_CLIENT_KEY,
        "PROXY_API_KEY": STRONG_CLIENT_KEY,
        "CORS_ALLOW_ORIGINS": "https://console.example.com",
        "PROJECT_API_KEYS": "",
    }
    with pytest.raises(RuntimeError, match="PROXY_API_KEY must differ"):
        with mgmt_client(monkeypatch, **env):
            pass


def test_production_refuses_upstreams_on_host_docker_internal(monkeypatch: pytest.MonkeyPatch):
    env = {
        "APP_ENV": "production",
        "CORE_API_KEYS": STRONG_CLIENT_KEY,
        "PROXY_API_KEY": STRONG_PROXY_KEY,
        "CORS_ALLOW_ORIGINS": "https://console.example.com",
        "PROJECT_API_KEYS": "",
        "GATEWAY_URL": "http://host.docker.internal:8088",
        "VISION_URL": "http://HOST.docker.internal:8090/",
    }
    with pytest.raises(RuntimeError) as caught:
        with mgmt_client(monkeypatch, **env):
            pass
    message = str(caught.value)
    assert "GATEWAY_URL" in message
    assert "VISION_URL" in message
    assert "FACE_URL" not in message  # a private name passes


def test_development_allows_upstreams_on_host_docker_internal(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, APP_ENV="development", GATEWAY_URL="http://host.docker.internal:8088") as client:
        assert client.get("/health").status_code == 200


def test_production_starts_when_configured(monkeypatch: pytest.MonkeyPatch):
    env = {
        "APP_ENV": "production",
        "CORE_API_KEYS": STRONG_CLIENT_KEY,
        "PROXY_API_KEY": STRONG_PROXY_KEY,
        "CORS_ALLOW_ORIGINS": "https://console.example.com",
        "PROJECT_API_KEYS": "",
        "PROVIDER_KEYS_SECRET": "provider-keys-secret-for-production-0123456789",
    }
    with mgmt_client(monkeypatch, **env) as client:
        assert client.get("/health").status_code == 200


def test_production_refuses_a_missing_provider_keys_secret(monkeypatch: pytest.MonkeyPatch):
    env = {
        "APP_ENV": "production",
        "CORE_API_KEYS": STRONG_CLIENT_KEY,
        "PROXY_API_KEY": STRONG_PROXY_KEY,
        "CORS_ALLOW_ORIGINS": "https://console.example.com",
        "PROJECT_API_KEYS": "",
        "PROVIDER_KEYS_SECRET": "",
    }
    with pytest.raises(RuntimeError, match="PROVIDER_KEYS_SECRET"):
        with mgmt_client(monkeypatch, **env):
            pass


def test_base_problems_are_empty_outside_production():
    assert production_problems(app_env="dev", api_keys=["x"], cors_allow_origins="*") == []
