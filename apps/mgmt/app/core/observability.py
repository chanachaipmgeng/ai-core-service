"""Request id, structured logs, and Prometheus metrics shared by every core process.

Each app keeps an identical copy (all packages are named ``app``);
``scripts/test_all.sh`` fails when the copies drift. No extra dependency: the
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


def metrics_response(service: str) -> str:
    return metrics_for(service).render()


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
