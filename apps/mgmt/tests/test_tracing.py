"""Traces: a span per BFF request, traceparent to the upstream, an incoming trace continued."""

from __future__ import annotations

import json
import logging
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

pytest.importorskip("opentelemetry.sdk")

from fastapi.testclient import TestClient  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter  # noqa: E402

from ai_core_common.observability import JsonFormatter  # noqa: E402
from ai_core_common.tracing import setup_tracing  # noqa: E402
from app.core.http_client import close_http_client  # noqa: E402
from app.core.settings import get_settings  # noqa: E402
from app.main import app  # noqa: E402

SERVICE = {"X-API-Key": "test-mgmt-key"}
EXPORTER = InMemorySpanExporter()


@pytest.fixture(scope="module")
def upstream():
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            seen.append({k.lower(): v for k, v in self.headers.items()})
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", seen
    server.shutdown()


@pytest.fixture()
def traced(monkeypatch, upstream):
    url, seen = upstream
    for key, value in {"CORE_API_KEYS": "test-mgmt-key", "GATEWAY_URL": url, "PROJECT_API_KEYS": ""}.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    assert setup_tracing(app, "mgmt", span_exporter=EXPORTER)
    EXPORTER.clear()
    seen.clear()
    with TestClient(app) as client:
        yield client, seen
    get_settings.cache_clear()


def _server_spans():
    from opentelemetry.trace import SpanKind

    return [span for span in EXPORTER.get_finished_spans() if span.kind == SpanKind.SERVER]


def test_proxy_call_is_one_trace_into_the_upstream(traced):
    client, seen = traced
    response = client.get("/v1/core/gateway/health", headers=SERVICE)
    assert response.status_code == 200, response.text
    servers = _server_spans()
    assert servers, [span.name for span in EXPORTER.get_finished_spans()]
    trace_id = format(servers[-1].context.trace_id, "032x")
    assert seen and "traceparent" in seen[-1], seen
    assert seen[-1]["traceparent"].split("-")[1] == trace_id
    assert servers[-1].resource.attributes["service.name"] == "ai-core-mgmt"


def test_an_incoming_trace_is_continued(traced):
    client, seen = traced
    caller_trace = "4bf92f3577b34da6a3ce929d0e0e4736"
    client.get(
        "/v1/core/gateway/health",
        headers={**SERVICE, "traceparent": f"00-{caller_trace}-00f067aa0ba902b7-01"},
    )
    assert format(_server_spans()[-1].context.trace_id, "032x") == caller_trace
    assert seen[-1]["traceparent"].split("-")[1] == caller_trace


def test_probes_and_scrapes_are_not_traced(traced):
    client, _seen = traced
    for path in ("/health", "/ready", "/metrics"):
        client.get(path)
    assert _server_spans() == []


def test_json_logs_carry_the_trace_id():
    from opentelemetry import trace

    tracer = trace.get_tracer("test")
    record = logging.LogRecord("x", logging.INFO, __file__, 1, "inside", None, None)
    with tracer.start_as_current_span("unit") as span:
        line = json.loads(JsonFormatter("mgmt").format(record))
    assert line["trace_id"] == format(span.get_span_context().trace_id, "032x")


@pytest.fixture(autouse=True)
async def _fresh_http_client():
    # The BFF's shared httpx client must be created after tracing is set up.
    await close_http_client()
    yield
    await close_http_client()
