"""Request id, /metrics, and JSON logs on the BFF (same module in every process)."""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from typing import Iterator
from unittest.mock import patch

import httpx
import pytest
from fastapi.testclient import TestClient

from ai_core_common.observability import JsonFormatter, accept_request_id
from app.core.settings import get_settings
from app.main import app

SERVICE = {"X-API-Key": "test-mgmt-key"}


@contextmanager
def mgmt_client(monkeypatch: pytest.MonkeyPatch, **env: str) -> Iterator[TestClient]:
    values = {
        "CORE_API_KEYS": "test-mgmt-key",
        "GATEWAY_URL": "http://gw.test",
        "FACE_URL": "http://face.test",
        "VISION_URL": "http://vision.test",
        "REGISTRY_URL": "http://reg.test",
        "JOB_TRAIN_EXECUTOR": "stub",
        "OPS_STORE_BACKEND": "memory",
        "PROJECT_API_KEYS": "",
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


def test_request_id_is_echoed_and_matches_the_error_body(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch) as client:
        response = client.get("/v1/core/jobs/nope", headers={"X-Request-Id": "trace-abc.123"})
        assert response.headers["X-Request-Id"] == "trace-abc.123"
        assert response.json()["detail"]["error"]["requestId"] == "trace-abc.123"

        fresh = client.get("/v1/core/jobs/nope")
        generated = fresh.headers["X-Request-Id"]
        assert generated and fresh.json()["detail"]["error"]["requestId"] == generated


def test_unsafe_request_id_is_replaced():
    assert accept_request_id("ok-id_1:2.3") == "ok-id_1:2.3"
    for bad in ["", "a" * 129, "has space", "new\nline", "<script>"]:
        replaced = accept_request_id(bad)
        assert replaced != bad and len(replaced) == 32


def test_proxy_forwards_the_request_id_upstream(monkeypatch: pytest.MonkeyPatch):
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["id"] = request.headers.get("x-request-id", "")
        seen["traceparent"] = request.headers.get("traceparent", "")
        return httpx.Response(200, json={"ok": True}, headers={"X-Request-Id": "upstream-other"})

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    with patch("app.api.v1.proxy.get_http_client", return_value=upstream):
        with mgmt_client(monkeypatch) as client:
            tp = "00-4bf92f3577b34da6a3ce929d0e0e4736-00f067aa0ba902b7-01"
            response = client.get(
                "/v1/core/gateway/health", headers={**SERVICE, "X-Request-Id": "rid-1", "traceparent": tp}
            )
    assert response.status_code == 200, response.text
    assert seen == {"id": "rid-1", "traceparent": tp}
    assert response.headers["X-Request-Id"] == "rid-1"


def _count(text: str, series: str) -> int:
    for line in text.splitlines():
        if line.startswith(series + " "):
            return int(line.rsplit(" ", 1)[1])
    return 0


def test_metrics_use_route_templates(monkeypatch: pytest.MonkeyPatch):
    series = (
        'ai_core_http_requests_total{service="mgmt",method="GET",'
        'route="/v1/core/jobs/{job_id}",status="404"}'
    )
    with mgmt_client(monkeypatch) as client:
        before = _count(client.get("/metrics").text, series)
        client.get("/v1/core/jobs/abc", headers=SERVICE)
        client.get("/v1/core/jobs/def", headers=SERVICE)
        client.get("/definitely/not/a/route")
        body = client.get("/metrics")
    assert body.status_code == 200
    assert body.headers["content-type"].startswith("text/plain; version=0.0.4")
    text = body.text
    assert _count(text, series) == before + 2
    assert "/v1/core/jobs/abc" not in text  # raw paths never become labels
    assert 'route="unmatched"' in text
    assert 'route="/metrics"' not in text
    assert "ai_core_http_request_duration_seconds_bucket" in text
    assert 'ai_core_http_requests_in_flight{service="mgmt"}' in text


def test_metrics_can_be_turned_off(monkeypatch: pytest.MonkeyPatch):
    with mgmt_client(monkeypatch, METRICS_ENABLED="false") as client:
        assert client.get("/metrics").status_code == 404


def test_json_log_line_carries_service_and_fields():
    record = logging.LogRecord("ai_core.access", logging.INFO, __file__, 1, "request", None, None)
    record.route = "/v1/core/jobs"
    record.status = 202
    line = json.loads(JsonFormatter("mgmt").format(record))
    assert line["service"] == "mgmt"
    assert line["level"] == "info"
    assert line["route"] == "/v1/core/jobs"
    assert line["status"] == 202
    assert line["ts"].endswith("+00:00")
