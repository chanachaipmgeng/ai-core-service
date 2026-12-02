"""Request id, structured logs, and Prometheus metrics shared by every core process.

Lives in ``libs/ai_core_common`` and is imported by every process (one copy). No extra dependency: the
metrics endpoint writes the Prometheus text format itself.

- ``RequestContextMiddleware`` (pure ASGI, outermost): takes a safe ``X-Request-Id`` or makes
  one, puts it on ``request.state.request_id`` and in every log line, echoes it on the
  response, and records request count / latency / in-flight by route template.
- ``configure_logging``: ``LOG_FORMAT=json`` writes one JSON object per line.
- ``metrics_response``: body for ``GET /metrics``.

Route labels are the matched template (``/v1/models/{key}``), never the raw path, so a
scanner cannot create unbounded series. Unrouted requests are ``unmatched``.
"""

from __future__ import annotations

import contextvars
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Awaitable, Callable, MutableMapping
from datetime import datetime, timezone
from typing import Any

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]
ASGIApp = Callable[[Scope, Receive, Send], Awaitable[None]]

REQUEST_ID_HEADER = "x-request-id"
_SAFE_ID = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")
_request_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("request_id", default=None)

# Seconds. Covers a fast health call through a slow CPU OCR page.
LATENCY_BUCKETS: tuple[float, ...] = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30)
_SKIP_METRICS = frozenset({"/metrics"})


def current_request_id() -> str | None:
    return _request_id.get()


def accept_request_id(raw: str | None) -> str:
    """Keep a caller's id only when it is short and plain; otherwise make a new one."""
    value = (raw or "").strip()
    return value if _SAFE_ID.match(value) else uuid.uuid4().hex


# --- metrics ----------------------------------------------------------------------------


class Sample:
    """One extra series line, computed at scrape time (queue depth, GPU) or kept as a counter."""

    __slots__ = ("name", "kind", "help", "labels", "value")

    def __init__(self, name: str, kind: str, help: str, labels: dict[str, str], value: float) -> None:
        self.name, self.kind, self.help, self.labels, self.value = name, kind, help, labels, value


def render_samples(samples: list[Sample]) -> str:
    """Prometheus text for samples, one HELP/TYPE header per metric name."""
    lines: list[str] = []
    seen: set[str] = set()
    for sample in sorted(samples, key=lambda s: (s.name, sorted(s.labels.items()))):
        if sample.name not in seen:
            seen.add(sample.name)
            lines.append(f"# HELP {sample.name} {sample.help}")
            lines.append(f"# TYPE {sample.name} {sample.kind}")
        labels = ",".join(f'{key}="{_label(str(value))}"' for key, value in sorted(sample.labels.items()))
        value = sample.value
        text = str(int(value)) if float(value).is_integer() else f"{value:.6f}"
        lines.append(f"{sample.name}{{{labels}}} {text}" if labels else f"{sample.name} {text}")
    return "\n".join(lines) + ("\n" if lines else "")


class Metrics:
    def __init__(self, service: str) -> None:
        self.service = service
        self._lock = threading.Lock()
        self._requests: dict[tuple[str, str, str], int] = {}
        self._buckets: dict[tuple[str, str], list[int]] = {}
        self._sums: dict[tuple[str, str], float] = {}
        self._counts: dict[tuple[str, str], int] = {}
        self._inflight = 0
        self._started = time.time()
        # name -> (help, {labels tuple: value}) for counters the app increments (jobs, retries...).
        self._counters: dict[str, tuple[str, dict[tuple[tuple[str, str], ...], float]]] = {}

    def inc(self, name: str, help: str, labels: dict[str, str] | None = None, amount: float = 1.0) -> None:
        """Add to an app counter. Keep label values to a small fixed set (no ids, no paths)."""
        key = tuple(sorted((labels or {}).items()))
        with self._lock:
            _help, series = self._counters.setdefault(name, (help, {}))
            series[key] = series.get(key, 0.0) + amount

    def counter_samples(self) -> list[Sample]:
        with self._lock:
            return [
                Sample(name, "counter", help, dict(key), value)
                for name, (help, series) in self._counters.items()
                for key, value in series.items()
            ]

    def begin(self) -> None:
        with self._lock:
            self._inflight += 1

    def cancel(self) -> None:
        """Release the in-flight slot without recording (the scrape itself)."""
        with self._lock:
            self._inflight -= 1

    def end(self, method: str, route: str, status: int, seconds: float) -> None:
        key = (method, route)
        with self._lock:
            self._inflight -= 1
            counter = (method, route, str(status))
            self._requests[counter] = self._requests.get(counter, 0) + 1
            buckets = self._buckets.setdefault(key, [0] * len(LATENCY_BUCKETS))
            for index, bound in enumerate(LATENCY_BUCKETS):
                if seconds <= bound:
                    buckets[index] += 1
            self._sums[key] = self._sums.get(key, 0.0) + seconds
            self._counts[key] = self._counts.get(key, 0) + 1

    def render(self) -> str:
        svc = _label(self.service)
        lines = [
            "# HELP ai_core_http_requests_total HTTP requests by route template and status.",
            "# TYPE ai_core_http_requests_total counter",
        ]
        with self._lock:
            for (method, route, status), value in sorted(self._requests.items()):
                lines.append(
                    f'ai_core_http_requests_total{{service="{svc}",method="{_label(method)}",'
                    f'route="{_label(route)}",status="{status}"}} {value}'
                )
            lines += [
                "# HELP ai_core_http_request_duration_seconds HTTP latency by route template.",
                "# TYPE ai_core_http_request_duration_seconds histogram",
            ]
            for (method, route), buckets in sorted(self._buckets.items()):
                base = f'service="{svc}",method="{_label(method)}",route="{_label(route)}"'
                for bound, value in zip(LATENCY_BUCKETS, buckets, strict=True):
                    lines.append(f'ai_core_http_request_duration_seconds_bucket{{{base},le="{bound:g}"}} {value}')
                count = self._counts[(method, route)]
                lines.append(f'ai_core_http_request_duration_seconds_bucket{{{base},le="+Inf"}} {count}')
                lines.append(f"ai_core_http_request_duration_seconds_sum{{{base}}} {self._sums[(method, route)]:.6f}")
                lines.append(f"ai_core_http_request_duration_seconds_count{{{base}}} {count}")
            lines += [
                "# HELP ai_core_http_requests_in_flight Requests being handled now.",
                "# TYPE ai_core_http_requests_in_flight gauge",
                f'ai_core_http_requests_in_flight{{service="{svc}"}} {self._inflight}',
                "# HELP ai_core_process_start_time_seconds Unix time the process started.",
                "# TYPE ai_core_process_start_time_seconds gauge",
                f'ai_core_process_start_time_seconds{{service="{svc}"}} {self._started:.0f}',
            ]
        return "\n".join(lines) + "\n"


def _label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


_registry: dict[str, Metrics] = {}


def metrics_for(service: str) -> Metrics:
    if service not in _registry:
        _registry[service] = Metrics(service)
    return _registry[service]


METRICS_CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def metrics_response(service: str, extra: list[Sample] | None = None) -> str:
    """HTTP series, the app's counters, and ``extra`` samples computed for this scrape."""
    metrics = metrics_for(service)
    samples = metrics.counter_samples() + list(extra or [])
    for sample in samples:
        sample.labels = {"service": service, **sample.labels}
    return metrics.render() + render_samples(samples)


def serve_metrics(service: str, port: int, host: str = "0.0.0.0") -> object:
    """Serve GET /metrics from a background thread, for a process with no HTTP app (the job worker)."""
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 - http.server API
            if self.path.split("?", 1)[0] != "/metrics":
                self.send_error(404)
                return
            body = metrics_response(service).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", METRICS_CONTENT_TYPE)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: Any) -> None:
            return

    server = ThreadingHTTPServer((host, port), Handler)
    threading.Thread(target=server.serve_forever, name=f"{service}-metrics", daemon=True).start()
    return server


# --- middleware -------------------------------------------------------------------------


class RequestContextMiddleware:
    """Outermost ASGI middleware. Add it last so it wraps CORS and every other layer."""

    def __init__(self, app: ASGIApp, service: str) -> None:
        self.app = app
        self.metrics = metrics_for(service)
        self.access = logging.getLogger("ai_core.access")

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = None
        for name, value in scope.get("headers") or []:
            if name == b"x-request-id":
                incoming = value.decode("latin-1")
                break
        request_id = accept_request_id(incoming)
        scope.setdefault("state", {})["request_id"] = request_id
        # Downstream code (auth, proxy) reads the header; make it the accepted id.
        scope["headers"] = [(n, v) for n, v in scope.get("headers") or [] if n != b"x-request-id"] + [
            (b"x-request-id", request_id.encode("latin-1"))
        ]
        token = _request_id.set(request_id)
        status_holder = {"status": 500}
        started = time.perf_counter()
        self.metrics.begin()

        async def send_wrapper(message: Message) -> None:
            if message["type"] == "http.response.start":
                status_holder["status"] = int(message["status"])
                headers = [(n, v) for n, v in message.get("headers") or [] if n.lower() != b"x-request-id"]
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            elapsed = time.perf_counter() - started
            route = scope.get("route")
            template = getattr(route, "path", None) or "unmatched"
            method = str(scope.get("method", "GET"))
            if template in _SKIP_METRICS:
                self.metrics.cancel()
            else:
                self.metrics.end(method, template, status_holder["status"], elapsed)
            self.access.info(
                "request",
                extra={
                    "method": method,
                    "route": template,
                    "status": status_holder["status"],
                    "duration_ms": round(elapsed * 1000, 2),
                },
            )
            _request_id.reset(token)


# --- logging ----------------------------------------------------------------------------

_EXTRA_FIELDS = ("method", "route", "status", "duration_ms", "project_id", "job_id")


class JsonFormatter(logging.Formatter):
    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=timezone.utc).isoformat(timespec="milliseconds"),
            "level": record.levelname.lower(),
            "service": self.service,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        request_id = current_request_id()
        if request_id:
            payload["request_id"] = request_id
        from ai_core_common.tracing import current_trace_ids

        ids = current_trace_ids()
        if ids:
            payload["trace_id"], payload["span_id"] = ids
        for field in _EXTRA_FIELDS:
            value = getattr(record, field, None)
            if value is not None:
                payload[field] = value
        if record.exc_info:
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class _RequestIdFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.request_id = current_request_id() or "-"
        return True


def configure_logging(service: str, log_format: str = "text", level: str = "INFO") -> None:
    """Root logger to stdout. ``json`` for collectors, ``text`` for a terminal."""
    handler = logging.StreamHandler()
    if (log_format or "").strip().lower() == "json":
        handler.setFormatter(JsonFormatter(service))
    else:
        handler.addFilter(_RequestIdFilter())
        handler.setFormatter(
            logging.Formatter("%(asctime)s %(levelname)s %(name)s [%(request_id)s] %(message)s")
        )
    root = logging.getLogger()
    for existing in list(root.handlers):
        if getattr(existing, "_ai_core", False):
            root.removeHandler(existing)
    handler._ai_core = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel((level or "INFO").upper())
    # The middleware writes one access line with the route template and request id.
    logging.getLogger("uvicorn.access").disabled = True
