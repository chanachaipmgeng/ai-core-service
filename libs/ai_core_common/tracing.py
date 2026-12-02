"""OpenTelemetry traces for every process, off unless an OTLP endpoint is configured.

- ``OTEL_EXPORTER_OTLP_ENDPOINT`` (or ``OTEL_EXPORTER_OTLP_TRACES_ENDPOINT``) set: spans go to that
  collector over OTLP/HTTP, named ``ai-core-<service>``. Unset: nothing is set up and nothing is sent.
- Request spans come from FastAPI's built-in telemetry (FastAPI >= 0.16x) or, on an older FastAPI,
  from opentelemetry-instrumentation-fastapi when it is installed. Incoming ``traceparent`` is kept.
- Outbound httpx calls (BFF -> gateway/face/vision/registry, webhooks) carry ``traceparent``, so one
  trace follows a call through the BFF into the process that served it.
- ``/health``, ``/ready`` and ``/metrics`` are not traced.
"""

from __future__ import annotations

import inspect
import logging
import os
from collections.abc import MutableMapping
from typing import Any

logger = logging.getLogger(__name__)
_UNTRACED = frozenset({"/health", "/ready", "/metrics"})
_configured = False


def _excluded(scope: MutableMapping[str, Any]) -> bool:
    return scope.get("path") in _UNTRACED


def fastapi_kwargs() -> dict[str, Any]:
    """Extra ``FastAPI(...)`` arguments: skip probe and scrape routes in built-in telemetry."""
    from fastapi import FastAPI

    if "telemetry" not in inspect.signature(FastAPI.__init__).parameters:
        return {}
    return {"telemetry": {"exclude": _excluded, "logs": False}}


def tracing_endpoint() -> str:
    return (
        os.environ.get("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT") or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT") or ""
    ).strip()


def setup_tracing(app: Any, service: str, *, span_exporter: Any = None) -> bool:
    """Configure the process tracer once. ``span_exporter`` replaces OTLP (tests). Returns True when on."""
    global _configured
    if span_exporter is None and not tracing_endpoint():
        return False
    try:
        from opentelemetry import trace
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor, SimpleSpanProcessor
    except ImportError:
        logger.warning("OTEL endpoint is set but the OpenTelemetry SDK is not installed; tracing is off")
        return False
    if not _configured:
        provider = TracerProvider(
            resource=Resource.create(
                {
                    "service.name": f"ai-core-{service}",
                    "service.namespace": "ai-core",
                    "deployment.environment": os.environ.get("APP_ENV", "development"),
                }
            )
        )
        if span_exporter is not None:
            provider.add_span_processor(SimpleSpanProcessor(span_exporter))
        else:
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter

            provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
        trace.set_tracer_provider(provider)
        HTTPXClientInstrumentor().instrument()
        _configured = True
        logger.info("tracing on service=ai-core-%s", service)
    if not hasattr(app, "_native_telemetry"):
        try:
            from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor

            FastAPIInstrumentor.instrument_app(app, excluded_urls="health,ready,metrics")
        except ImportError:
            logger.warning("this FastAPI has no built-in telemetry; install opentelemetry-instrumentation-fastapi")
    return True


def current_trace_ids() -> tuple[str, str] | None:
    """(trace_id, span_id) of the active span, for log lines. None without tracing."""
    try:
        from opentelemetry import trace
    except ImportError:
        return None
    context = trace.get_current_span().get_span_context()
    if not context.is_valid:
        return None
    return format(context.trace_id, "032x"), format(context.span_id, "016x")
